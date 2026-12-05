"""本轮审计补的回归用例：三态、撤销、导出、旧提案、时区、空音频。

这些用例针对的是「看起来能跑，但会把错误数据写进库」的路径，不是新功能。
"""

from __future__ import annotations

import io
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier

import pytest

from cases import by_key

from app.core.errors import AppError, ErrorCode
from app.db import SessionLocal
from app.models.project import Project
from app.services import asr_service, project_service
from app.services.llm import extractor
from app.services.llm.client import LLMClient, LLMReply


def _minutes(client, meeting_id: str) -> dict:
    return client.get(f"/api/v1/meetings/{meeting_id}/minutes").json()["data"]


def _actions(minutes: dict) -> list[dict]:
    return minutes["action_items"]


def _drop_proposal(proposal_id: int) -> None:
    from app.db.session import SessionLocal
    from app.models.project import ProjectProposal

    db = SessionLocal()
    try:
        row = db.get(ProjectProposal, proposal_id)
        if row is not None:
            db.delete(row)
            db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------- T1：三态

def test_manual_vague_due_is_pending_not_confirmed(client, extract):
    """人填「下周」「回头」不能变成「明确」+ 空日期。"""
    meeting_id, minutes = extract(by_key("normal"))
    target = _actions(minutes)[0]

    response = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        json={"due": "回头再定", "revision_no": minutes["revision_no"]},
    )
    assert response.status_code == 200, response.text
    patched = next(
        item for item in response.json()["data"]["action_items"] if item["id"] == target["id"]
    )
    assert patched["due"] == "回头再定"
    assert patched["due_date"] == ""
    assert patched["due_status"] == "待确认"
    assert "截止时间待人工确认" in patched["note"]


def test_clearing_owner_removes_auto_note(client, extract):
    """设置负责人时自动写的备注，清空负责人后必须一起消失。"""
    meeting_id, minutes = extract(by_key("missing_owner"))
    target = _actions(minutes)[0]
    revision = minutes["revision_no"]

    set_owner = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        json={"owner": "李思远", "revision_no": revision},
    )
    assert set_owner.status_code == 200
    set_item = next(
        item for item in set_owner.json()["data"]["action_items"] if item["id"] == target["id"]
    )
    assert "负责人为人工填写" in set_item["note"]

    clear = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        json={"owner": "", "revision_no": set_owner.json()["data"]["revision_no"]},
    )
    assert clear.status_code == 200
    clear_item = next(
        item for item in clear.json()["data"]["action_items"] if item["id"] == target["id"]
    )
    assert clear_item["owner_status"] == "未提及"
    assert "负责人为人工填写" not in clear_item["note"]


def test_empty_item_text_is_rejected(client, extract):
    """正文不能改成空白；否则导出/溯源都会失去对象。"""
    meeting_id, minutes = extract(by_key("no_todo"))
    target = minutes["open_issues"][0]
    response = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        json={"text": "   ", "revision_no": minutes["revision_no"]},
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == 40001


# ---------------------------------------------------------------- T1：版本与撤销

def test_undo_is_blocked_after_subsequent_edit(client, extract):
    """删除后改了别的东西，旧删除快照不能再插回当前纪要。"""
    meeting_id, minutes = extract(by_key("normal"))
    target = _actions(minutes)[0]
    other = _actions(minutes)[1]
    deleted = client.delete(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        params={"revision_no": minutes["revision_no"]},
    )
    assert deleted.status_code == 200
    revision = deleted.json()["data"]["revision_no"]

    edited = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{other['id']}",
        json={"note": "删除后又被人工改过", "revision_no": revision},
    )
    assert edited.status_code == 200

    undo = client.post(f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}/undo")
    assert undo.status_code == 409, undo.text
    assert undo.json()["code"] == 40901


def test_toggle_and_promote_reject_stale_revision(client, extract):
    """勾选 / 议题转结论也要带版本号，旧页面不能作用到新纪要。"""
    meeting_id, minutes = extract(by_key("no_todo"))
    issue = minutes["open_issues"][0]
    stale = minutes["revision_no"] - 1

    promote = client.post(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{issue['id']}/promote",
        params={"revision_no": stale},
    )
    assert promote.status_code == 409
    assert promote.json()["code"] == 40901

    # no_todo 没有行动项；换一个用例测勾选
    meeting_id2, minutes2 = extract(by_key("missing_owner"))
    action = _actions(minutes2)[0]
    toggle = client.patch(
        f"/api/v1/meetings/{meeting_id2}/minutes/actions/{action['id']}",
        json={"done": True, "revision_no": minutes2["revision_no"] - 1},
    )
    assert toggle.status_code == 409
    assert toggle.json()["code"] == 40901


# ---------------------------------------------------------------- T1：导出

def test_markdown_table_escapes_pipe_and_newline(client, extract):
    """任务正文里的 | 和换行不能把 Markdown 表格列拆坏。"""
    meeting_id, minutes = extract(by_key("normal"))
    target = _actions(minutes)[0]
    response = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        json={"text": "甲 | 乙\n丙", "revision_no": minutes["revision_no"]},
    )
    assert response.status_code == 200
    exported = client.get(
        f"/api/v1/meetings/{meeting_id}/export", params={"format": "markdown"}
    ).json()["data"]["content"]
    assert "甲 ｜ 乙<br>丙" in exported
    assert "| 甲 | 乙\n丙 |" not in exported


# ---------------------------------------------------------------- T1：抽取失败不能覆盖旧纪要

def test_all_chunks_failed_raises_and_keeps_old(monkeypatch):
    """多分块全部失败时不能返回空结果把旧纪要冲掉。"""
    class _BadClient:
        def chat_json(self, **kwargs):
            raise RuntimeError("模拟上游全挂")

    monkeypatch.setattr(extractor, "LLMClient", _BadClient)
    monkeypatch.setattr(extractor, "_plan_chunks", lambda content: [("a" * 60, (1, 2)), ("b" * 60, (2, 2))])
    with pytest.raises(AppError) as exc:
        extractor.run(
            meeting_id="m-test",
            title="坏上游",
            meeting_date="2026-11-29",
            participants=[],
            content="甲" * 200,
            meeting_day=datetime(2026, 11, 29).date(),
        )
    assert exc.value.code == ErrorCode.LLM_UNAVAILABLE


# ---------------------------------------------------------------- T2：时区 / 空音频

def _wav_bytes(*, seconds: float = 1.0, rate: int = 16000) -> bytes:
    frames = int(rate * seconds)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


def test_held_at_with_timezone_uses_local_date_and_time(client):
    """带 +08:00 的 ISO 不能按 UTC 落成 02:00 / 前一天。"""
    held = datetime.fromisoformat("2026-12-05T10:00:00+08:00")
    response = client.post(
        "/api/v1/meetings",
        json={
            "title": "时区会议",
            "held_at": held.isoformat(),
            "participants": [],
            "transcript": "周老师：这是一段用于验证时区占位文字的会议记录。",
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    expected = held.astimezone()
    assert data["date"] == expected.date().isoformat()
    assert data["start_time"] == expected.strftime("%H:%M")


def test_empty_wav_is_rejected_before_creating_meeting(client):
    """0 帧 WAV 不是会议，不能建会也不能送去转写。"""
    response = client.post(
        "/api/v1/meetings/audio",
        files={"file": ("empty.wav", _wav_bytes(seconds=0), "audio/wav")},
        data={"title": "空音频", "held_at": "2026-12-05T10:00:00", "participants": ""},
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == 40005


def test_project_id_collision_retries_without_poisoning_session(client, monkeypatch):
    """两个请求算出同一个 p-xx 时，只回滚冲突插入并换号，不拖垮外层事务。"""
    db1 = SessionLocal()
    db2 = SessionLocal()
    try:
        existing = db1.get(Project, "p-998")
        if existing is not None:
            db1.delete(existing)
            db1.commit()
        db1.add(Project(id="p-998", name="并发占位项目", goal="", scope=""))
        db1.commit()

        ids = iter(["p-998", "p-999"])
        monkeypatch.setattr(project_service, "_next_project_id", lambda _db: next(ids))
        project = project_service._create_project(
            db2, name="并发新建项目", goal="检查重试", scope=""
        )
        assert project.id == "p-999"
        db2.commit()
        assert db2.get(Project, "p-999") is not None
    finally:
        db2.close()
        for project_id in ("p-998", "p-999"):
            existing = db1.get(Project, project_id)
            if existing is not None:
                db1.delete(existing)
        db1.commit()
        db1.close()


def test_generic_evidence_quote_is_rejected(client):
    """「可以」这种泛化短语在原文里必然出现，不能当作提案的原文依据。"""
    payload = {"items": [{"text": "这个方案可以"}], "transcript": "这个方案可以做，先试一周"}
    assert not project_service._quote_supported("可以", payload)
    numeric = {"items": [], "transcript": "预计有 80 人参加，场地够用"}
    assert project_service._quote_supported("80人", numeric)


def test_different_meetings_analyze_concurrently(client, extract, monkeypatch):
    """两个不同会议的项目的整理不能互相排斥；模型返回前两边都必须能进入。"""
    first_id, _ = extract(by_key("normal"))
    second_id, _ = extract(by_key("normal"))
    barrier = Barrier(2)

    def fake_chat(self, messages, *, fixture_content):
        barrier.wait(timeout=10)
        return LLMReply(
            data={
                "proposals": [
                    {
                        "kind": "unresolved",
                        "label": "联调范围",
                        "value": "登录和纪要生成两条链路先联调",
                        "evidence_quote": "登录和纪要生成两条链路先联调",
                    }
                ]
            },
            duration_ms=0,
            meta={"model": "mock"},
        )

    monkeypatch.setattr(LLMClient, "chat_messages", fake_chat)

    def run(meeting_id: str):
        db = SessionLocal()
        try:
            return project_service.analyze(db, meeting_id)
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, meeting_id) for meeting_id in (first_id, second_id)]
        results = [future.result(timeout=30) for future in futures]

    assert all(result["created"] == 1 for result in results)
    assert {result["meeting_id"] for result in results} == {first_id, second_id}


def test_empty_fact_proposal_is_dropped_before_queue(client, extract, monkeypatch):
    """空事实写不进「当前情况」，应在分析阶段丢掉，而不是变成点不动的待确认。"""
    meeting_id, _ = extract(by_key("normal"))

    def fake_chat(self, messages, *, fixture_content):
        return LLMReply(
            data={
                "proposals": [
                    {
                        "kind": "fact",
                        "project": "p-01",
                        "label": "人数",
                        "value": "",
                        "evidence_quote": "登录和纪要生成两条链路先联调",
                    }
                ]
            },
            duration_ms=0,
            meta={"model": "mock"},
        )

    monkeypatch.setattr(LLMClient, "chat_messages", fake_chat)
    db = SessionLocal()
    try:
        result = project_service.analyze(db, meeting_id)
    finally:
        db.close()

    assert result["created"] == 0
    assert result["dropped"] == 1


def test_failed_audio_placeholder_hidden_by_default_but_recoverable(client, monkeypatch):
    """转写失败的占位会议默认不占主列表，但 include_failed 能查回来重试。"""
    def _always_fail(*_args, **_kwargs):
        raise AppError(ErrorCode.ASR_FAILED, "模拟转写失败")

    monkeypatch.setattr(asr_service, "transcribe", _always_fail)
    title = "转写失败占位会"
    uploaded = client.post(
        "/api/v1/meetings/audio",
        files={"file": ("failed.wav", _wav_bytes(), "audio/wav")},
        data={"title": title, "held_at": "2026-12-06T10:00:00", "participants": "周老师"},
    )
    assert uploaded.status_code == 201, uploaded.text
    meeting_id = uploaded.json()["data"]["meeting"]["id"]

    default = client.get("/api/v1/meetings?page_size=50").json()["data"]
    assert all(item["id"] != meeting_id for item in default["items"])
    assert default["failed_count"] >= 1

    shown = client.get("/api/v1/meetings?page_size=50&include_failed=true").json()["data"]
    row = next(item for item in shown["items"] if item["id"] == meeting_id)
    assert row["audio_status"] == "failed"

    client.delete(f"/api/v1/meetings/{meeting_id}", params={"title": title})


def test_asr_failure_keeps_audio_and_retry_uses_new_text(client, monkeypatch):
    """首次转写失败也要保留会议与录音；重试后工作副本必须换成新稿。"""
    real = asr_service.transcribe
    calls = {"n": 0}

    def _flaky(path, *, original_name=""):
        calls["n"] += 1
        if calls["n"] == 1:
            raise AppError(ErrorCode.ASR_FAILED, "模拟云端 ASR 首次失败")
        return real(path, original_name=original_name)

    monkeypatch.setattr(asr_service, "transcribe", _flaky)
    uploaded = client.post(
        "/api/v1/meetings/audio",
        files={"file": ("flaky.wav", _wav_bytes(), "audio/wav")},
        data={"title": "首次转写失败会", "held_at": "2026-12-05T10:00:00", "participants": "周老师,林舟"},
    )
    assert uploaded.status_code == 201, uploaded.text
    payload = uploaded.json()["data"]
    meeting_id = payload["meeting"]["id"]
    assert payload["audio"]["transcript_status"] == "failed"
    assert "模拟云端" in payload["audio"]["asr_error"]

    retried = client.post(f"/api/v1/meetings/{meeting_id}/audio/retry")
    assert retried.status_code == 200, retried.text
    audio = retried.json()["data"]
    assert audio["transcript_status"] == "draft"
    assert audio["initial_transcript"].strip()
    detail = client.get(f"/api/v1/meetings/{meeting_id}").json()["data"]
    assert detail["transcript"] == audio["initial_transcript"]


# ---------------------------------------------------------------- T2：确认门禁 / 旧提案

def _prepare_m04(client) -> dict:
    # 前一条用例可能把 m-04 改回 corrected；先确认再重新抽取，保证用例独立
    client.post("/api/v1/meetings/m-04/transcript/confirm")
    response = client.post("/api/v1/meetings/m-04/extract", json={"force": True})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_analyze_requires_confirmed_transcript(client):
    """转写改回「已校对未确认」后，项目分析必须被 40902 拦下。"""
    _prepare_m04(client)
    original = client.get("/api/v1/meetings/m-04").json()["data"]["transcript"]
    changed = client.patch(
        "/api/v1/meetings/m-04/transcript",
        json={"text": "周老师：这是修改后的转写，先不确认，用来验证项目分析门禁是否生效。"
                     "林舟：这段文字需要超过五十字，否则连确认接口都不会放行，测试就测不到门禁。"},
    )
    assert changed.status_code == 200
    response = client.post("/api/v1/meetings/m-04/project-proposals")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == 40902

    # 还原原始转写，避免影响后面的用例
    restored = client.patch("/api/v1/meetings/m-04/transcript", json={"text": original})
    assert restored.status_code == 200
    assert client.post("/api/v1/meetings/m-04/transcript/confirm").status_code == 200


def test_old_proposal_becomes_stale_after_transcript_reconfirm(client):
    """提案生成后改转写再确认：旧提案不能写入，状态变 stale。"""
    import uuid

    from app.db.session import SessionLocal
    from app.models.project import ProjectProposal

    # 直接插入一条 pending 提案，避免依赖模型夹具，也不污染其他 T2 用例。
    db = SessionLocal()
    try:
        proposal = ProjectProposal(
            meeting_id="m-04",
            project_id="p-01",
            project_name="AI 训练营",
            kind="fact",
            category="其他",
            label="旧提案新鲜度测试",
            value="旧转写对应的内容",
            evidence_quote="",
            source_item_id="",
            note="",
            dedupe_key=f"stale-{uuid.uuid4().hex[:8]}",
        )
        db.add(proposal)
        db.commit()
        db.refresh(proposal)
        proposal_id = proposal.id
    finally:
        db.close()

    original = client.get("/api/v1/meetings/m-04").json()["data"]["transcript"]

    changed = client.patch(
        "/api/v1/meetings/m-04/transcript",
        json={"text": "周老师：这是改过的转写稿，用来验证旧项目提案会不会被错误写入。"
                     "林舟：这段文字需要超过五十字，否则确认接口会直接拒绝，旧提案测试就进行不下去。"},
    )
    assert changed.status_code == 200
    confirmed = client.post("/api/v1/meetings/m-04/transcript/confirm")
    assert confirmed.status_code == 200

    accept = client.post(
        f"/api/v1/project-proposals/{proposal_id}/accept",
        json={"project_id": "p-01"},
    )
    assert accept.status_code == 409, accept.text
    assert accept.json()["code"] == 40901
    listed = client.get("/api/v1/meetings/m-04/project-proposals").json()["data"]
    assert next(row for row in listed if row["id"] == proposal_id)["status"] == "stale"

    # 还原原始转写并确认，避免污染其他 T2 用例
    restored = client.patch("/api/v1/meetings/m-04/transcript", json={"text": original})
    assert restored.status_code == 200
    assert client.post("/api/v1/meetings/m-04/transcript/confirm").status_code == 200
    _drop_proposal(proposal_id)


def test_invalid_project_id_is_not_silently_ignored(client):
    """人选了一个不存在的项目：必须 40404，不能回退写入模型猜的项目。"""
    import uuid

    from app.db.session import SessionLocal
    from app.models.project import ProjectProposal

    db = SessionLocal()
    try:
        proposal = ProjectProposal(
            meeting_id="m-04",
            project_id="p-01",
            project_name="AI 训练营",
            kind="fact",
            category="其他",
            label="测试归属校验",
            value="这条提案只用于验证非法 project_id",
            evidence_quote="",
            source_item_id="",
            note="",
            dedupe_key=f"test-{uuid.uuid4().hex[:8]}",
        )
        db.add(proposal)
        db.commit()
        db.refresh(proposal)
        proposal_id = proposal.id
    finally:
        db.close()

    response = client.post(
        f"/api/v1/project-proposals/{proposal_id}/accept",
        json={"project_id": "p-not-exist"},
    )
    assert response.status_code == 404, response.text
    assert response.json()["code"] == 40404
    # 清理这条手工提案，避免影响后面的项目计数
    client.post(f"/api/v1/project-proposals/{proposal_id}/reject")
    _drop_proposal(proposal_id)
