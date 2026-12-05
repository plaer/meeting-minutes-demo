"""T2 验收：录音 → 校对 → 确认 → 项目提案 → 人工写入。

覆盖三类最容易「看起来能跑、其实会出事」的点：
1. 录音格式与确认门禁：不是 16k 单声道 WAV 直接拒；没确认文字不许分析；
2. 归属与冲突：归属不明不许硬塞，必须人选或新建；冲突双方来源都留下；
3. 幂等：同一场会重复分析不多提案，同一条任务重复接受不重复写。
"""

from __future__ import annotations

import io
import json
import wave

from cases import by_key  # noqa: F401  （保持与其他测试相同的导入路径）

from app.services.asr_service import _dashscope_result_text, _dashscope_transcription_url


# ---------------------------------------------------------------- 工具

def _wav_bytes(*, rate: int = 16000, channels: int = 1, seconds: float = 1.0) -> bytes:
    frames = int(rate * seconds)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * frames * channels)
    return buffer.getvalue()


def test_dashscope_result_parser_keeps_sentences():
    """百炼返回 transcripts[].sentences[]，不能只取整段 text 丢掉分句。"""
    data = {
        "transcripts": [
            {
                "text": "场地改到教二楼301。人数上限六十。",
                "sentences": [
                    {"text": "场地改到教二楼301。", "confidence": 0.91},
                    {"text": "人数上限六十。", "confidence": 0.68},
                ],
            }
        ]
    }
    text, segments = _dashscope_result_text(data)
    assert text == "场地改到教二楼301。人数上限六十。"
    assert [item["text"] for item in segments] == ["场地改到教二楼301。", "人数上限六十。"]
    assert segments[0]["confidence"] == 0.91


def test_dashscope_task_result_shapes():
    """qwen3 用 output.result，qwen-audio 用 output.results[]，都要取到下载地址。"""
    qwen3 = {"output": {"task_status": "SUCCEEDED", "result": {"transcription_url": "https://x/qwen3.json"}}}
    qwen_audio = {
        "output": {
            "task_status": "SUCCEEDED",
            "results": [
                {
                    "subtask_status": "SUCCEEDED",
                    "transcription_url": "https://x/qwen-audio.json",
                }
            ],
        }
    }
    assert _dashscope_transcription_url(qwen3) == "https://x/qwen3.json"
    assert _dashscope_transcription_url(qwen_audio) == "https://x/qwen-audio.json"


def test_dashscope_parser_uses_word_confidence():
    """qwen-audio 的句子本身没有 confidence，要取 words[] 的均值。"""
    data = {
        "transcripts": [
            {
                "text": "人数上限六十。",
                "sentences": [
                    {
                        "text": "人数上限六十。",
                        "words": [
                            {"text": "人数", "confidence": 0.8},
                            {"text": "上限", "confidence": 0.4},
                        ],
                    }
                ],
            }
        ]
    }
    _, segments = _dashscope_result_text(data)
    assert segments[0]["confidence"] == 0.6


def _upload(client, *, title: str, data: bytes, filename: str = "meeting.wav"):
    return client.post(
        "/api/v1/meetings/audio",
        files={"file": (filename, data, "audio/wav")},
        data={
            "title": title,
            "held_at": "2026-12-05T10:00:00",
            "participants": "周老师,林舟",
        },
    )


def _prepare_m04(client) -> None:
    """把种子里的 m-04 生成纪要（离线夹具已录好），供提案/任务用例使用。"""
    response = client.post("/api/v1/meetings/m-04/extract", json={"force": True})
    assert response.status_code == 200, response.text


def _add_proposal(**fields) -> int:
    from app.db.session import SessionLocal
    from app.models.project import ProjectProposal

    db = SessionLocal()
    try:
        proposal = ProjectProposal(**fields)
        db.add(proposal)
        db.commit()
        db.refresh(proposal)
        return proposal.id
    finally:
        db.close()


def _project(client, project_id: str = "p-01") -> dict:
    return client.get(f"/api/v1/projects/{project_id}").json()["data"]


# ---------------------------------------------------------------- 录音与确认

def test_audio_rejects_non_wav_and_wrong_sample_rate(client):
    """扩展名不对、采样率不是 16k：都在建会之前被拦下，不留半个会议。"""
    bad_suffix = _upload(client, title="格式不对的录音", data=b"not a wav", filename="meeting.mp3")
    assert bad_suffix.status_code == 400
    assert bad_suffix.json()["code"] == 40005

    bad_rate = _upload(client, title="采样率不对的录音", data=_wav_bytes(rate=8000))
    assert bad_rate.status_code == 400
    assert bad_rate.json()["code"] == 40005

    listing = client.get("/api/v1/meetings", params={"keyword": "格式不对的录音"}).json()["data"]
    assert listing["total"] == 0


def test_audio_requires_confirmation_before_extract(client):
    """上传得到 draft；未确认时抽取 40902；改稿回到 corrected；确认后放行。"""
    title = "T2 录音确认流程会"
    uploaded = _upload(client, title=title, data=_wav_bytes())
    assert uploaded.status_code == 201, uploaded.text
    payload = uploaded.json()["data"]
    meeting_id = payload["meeting"]["id"]
    audio = payload["audio"]

    assert audio["transcript_status"] == "draft"
    assert audio["initial_transcript"].strip()
    assert len(audio["segments"]) >= 3
    assert audio["provider"] == "mock"  # 测试环境固定 mock，不依赖本机识别器

    gate = client.post(f"/api/v1/meetings/{meeting_id}/extract", json={"force": True})
    assert gate.status_code == 409
    assert gate.json()["code"] == 40902

    # 不写文字的「确认」；先跑一次短的，确认会被字数门禁挡住
    short = client.patch(f"/api/v1/meetings/{meeting_id}/transcript", json={"text": "太短"})
    assert short.status_code == 200, short.text
    too_short = client.post(f"/api/v1/meetings/{meeting_id}/transcript/confirm")
    assert too_short.status_code == 400
    assert too_short.json()["code"] == 40003  # TEXT_TOO_SHORT：确认前至少补到 50 字

    corrected_text = (
        "周老师：场地定在教二楼301，十二月十一日下午两点到四点。\n"
        "林舟：人数上限由八十人调整为六十人，正式报名五十六人。\n"
        "李思远：报名表和海报终稿已经完成，嘉宾也都确认了。"
    )
    patched = client.patch(f"/api/v1/meetings/{meeting_id}/transcript", json={"text": corrected_text})
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["audio"]["transcript_status"] == "corrected"
    # 校对只改工作副本，初始转写要能回看
    assert patched.json()["data"]["audio"]["initial_transcript"] != corrected_text

    confirmed = client.post(f"/api/v1/meetings/{meeting_id}/transcript/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert client.get(f"/api/v1/meetings/{meeting_id}").json()["data"]["transcript_status"] == "confirmed"

    # 已确认后仍可修正：保存即退回 corrected，旧确认不能继续当通行证
    corrected_again = client.patch(
        f"/api/v1/meetings/{meeting_id}/transcript",
        json={"text": corrected_text + "\n周老师：补充一条，现场准备离线演示材料。"},
    )
    assert corrected_again.status_code == 200, corrected_again.text
    assert corrected_again.json()["data"]["audio"]["transcript_status"] == "corrected"
    gate_again = client.post(f"/api/v1/meetings/{meeting_id}/extract", json={"force": True})
    assert gate_again.status_code == 409
    assert gate_again.json()["code"] == 40902
    re_confirmed = client.post(f"/api/v1/meetings/{meeting_id}/transcript/confirm")
    assert re_confirmed.status_code == 200, re_confirmed.text

    audit = client.get(f"/api/v1/meetings/{meeting_id}/audit").json()["data"]
    actions = [row["action"] for row in audit]
    assert "upload_audio" in actions
    assert actions.count("edit_transcript") == 3  # 短稿 → 正式校对 → 确认后再次修正
    assert actions.count("confirm_transcript") == 2


# ---------------------------------------------------------------- 项目提案

def test_m04_analyze_is_idempotent_and_capacity_update_is_traced(client):
    """同一场会分析两次不重复出提案；接受人数提案后旧值 superseded、变化记录留 80→60。"""
    _prepare_m04(client)

    first = client.post("/api/v1/meetings/m-04/project-proposals")
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["created"] >= 8
    proposals = data["proposals"]
    kinds = {row["kind"] for row in proposals}
    assert {"fact", "task", "new_project"} <= kinds

    capacity = next(row for row in proposals if row["label"] == "人数上限")
    assert "60" in capacity["value"]
    assert "80" in (capacity["old_value"] or "")
    assert "六十" in capacity["evidence_quote"] and "八十" in capacity["evidence_quote"]

    second = client.post("/api/v1/meetings/m-04/project-proposals")
    assert second.status_code == 200, second.text
    assert second.json()["data"]["created"] == 0
    assert second.json()["data"]["skipped"] == len(proposals)

    accepted = client.post(f"/api/v1/project-proposals/{capacity['id']}/accept")
    assert accepted.status_code == 200, accepted.text
    project = accepted.json()["data"]["project"]
    facts = [row for row in project["facts"] if row["label"] == "人数上限"]
    active = [row for row in facts if row["status"] == "active"]
    superseded = [row for row in facts if row["status"] == "superseded"]
    assert len(active) == 1 and "60" in active[0]["value"]
    assert len(superseded) == 1 and "80" in superseded[0]["value"]
    change = next(row for row in project["changes"] if row["label"] == "人数上限")
    assert "80" in change["old_value"] and "60" in change["new_value"]
    assert change["meeting_id"] == "m-04"

    # 已经处理过的提案不能重复接受
    again = client.post(f"/api/v1/project-proposals/{capacity['id']}/accept")
    assert again.status_code == 409
    assert again.json()["code"] == 40901


def test_unresolved_proposal_must_be_given_an_owner(client):
    """归属不明的提案：不选项目就 400；指定新建后才落成项目与变化记录。"""
    _prepare_m04(client)
    proposal_id = _add_proposal(
        meeting_id="m-04",
        project_name="待定工作",
        kind="unresolved",
        category="其他",
        label="待归属事项",
        value="物料清单还没定负责人",
        evidence_quote="归属不清楚的事项留待确认",
        dedupe_key="test-unresolved-001",
    )
    blocked = client.post(f"/api/v1/project-proposals/{proposal_id}/accept")
    assert blocked.status_code == 400
    assert blocked.json()["code"] == 40001

    created = client.post(
        f"/api/v1/project-proposals/{proposal_id}/accept",
        json={"new_project_name": "分享会物料专项"},
    )
    assert created.status_code == 200, created.text
    project = created.json()["data"]["project"]
    assert project["name"] == "分享会物料专项"
    assert any(row["kind"] == "project_create" for row in project["changes"])


def test_conflict_keeps_both_sides(client):
    """两条材料说法不一致：不覆盖，新增 conflict 事实，变化记录双方都留。"""
    _prepare_m04(client)
    from app.db.session import SessionLocal
    from app.models.project import FactStatus, ProjectFact

    db = SessionLocal()
    try:
        db.add(
            ProjectFact(
                project_id="p-01",
                category="风险",
                label="现场网络",
                value="会场网络可用",
                source_meeting_id="m-05",
                evidence_quote="会场网络没问题",
                status=FactStatus.ACTIVE,
            )
        )
        db.commit()
    finally:
        db.close()

    proposal_id = _add_proposal(
        meeting_id="m-04",
        project_id="p-01",
        project_name="AI 应用实践分享会",
        kind="conflict",
        category="风险",
        label="现场网络",
        value="网络还是不稳定",
        evidence_quote="网络还是不稳定，设备检查虽然做了，但不能算全部准备完成",
        note="与既有信息不一致，双方来源都保留",
        dedupe_key="test-conflict-001",
    )
    accepted = client.post(f"/api/v1/project-proposals/{proposal_id}/accept")
    assert accepted.status_code == 200, accepted.text

    project = _project(client)
    network = [row for row in project["facts"] if row["label"] == "现场网络"]
    assert {row["status"] for row in network} == {"active", "conflict"}
    change = next(row for row in project["changes"] if row["label"] == "现场网络")
    assert change["kind"] == "conflict"
    assert "可用" in change["old_value"] and "不稳定" in change["new_value"]


def test_rejected_proposal_is_kept_but_not_written(client):
    """拒绝不是删除：提案留 rejected，项目当前情况不变。"""
    _prepare_m04(client)
    before = _project(client)
    before_values = {row["label"]: row["value"] for row in before["facts"]}

    proposal_id = _add_proposal(
        meeting_id="m-04",
        project_id="p-01",
        project_name="AI 应用实践分享会",
        kind="fact",
        category="时间与场地",
        label="备用场地",
        value="教二楼102",
        evidence_quote="备用场地还没定",
        dedupe_key="test-reject-001",
    )
    rejected = client.post(f"/api/v1/project-proposals/{proposal_id}/reject")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["data"]["proposal"]["status"] == "rejected"
    assert rejected.json()["data"]["written"] is False

    after = _project(client)
    assert "备用场地" not in {row["label"] for row in after["facts"]}
    assert before_values["人数上限"] == next(
        row["value"] for row in after["facts"] if row["label"] == "人数上限" and row["status"] == "active"
    )
    # 历史仍可查
    rows = client.get("/api/v1/meetings/m-04/project-proposals").json()["data"]
    assert any(row["id"] == proposal_id and row["status"] == "rejected" for row in rows)


def test_accept_can_override_content_and_owner(client):
    """写入前允许人工改内容和归属；来源会议与原文依据不变。"""
    _prepare_m04(client)

    content_id = _add_proposal(
        meeting_id="m-04",
        project_id="p-01",
        project_name="AI 应用实践分享会",
        kind="fact",
        category="继续推进",
        label="签到台位置",
        value="教二楼门口",
        evidence_quote="签到台放在教二楼门口",
        dedupe_key="test-adjust-value-001",
    )
    changed = client.post(
        f"/api/v1/project-proposals/{content_id}/accept",
        json={"value": "教二楼301门口，靠楼梯一侧"},
    )
    assert changed.status_code == 200, changed.text
    fact = next(
        row
        for row in changed.json()["data"]["project"]["facts"]
        if row["label"] == "签到台位置" and row["status"] == "active"
    )
    assert fact["value"] == "教二楼301门口，靠楼梯一侧"
    assert fact["evidence_quote"] == "签到台放在教二楼门口"
    assert fact["source_meeting_id"] == "m-04"

    relocated_id = _add_proposal(
        meeting_id="m-04",
        project_id="p-01",
        project_name="AI 应用实践分享会",
        kind="fact",
        category="其他",
        label="物资登记方式",
        value="先用纸质表登记",
        evidence_quote="物资登记先用纸质表",
        dedupe_key="test-adjust-owner-001",
    )
    relocated = client.post(
        f"/api/v1/project-proposals/{relocated_id}/accept",
        json={"project_id": "p-camp"},
    )
    assert relocated.status_code == 200, relocated.text
    assert relocated.json()["data"]["project"]["id"] == "p-camp"
    camp = _project(client, "p-camp")
    assert any(
        row["label"] == "物资登记方式"
        and row["value"] == "先用纸质表登记"
        and row["source_meeting_id"] == "m-04"
        for row in camp["facts"]
    )


def test_task_accept_does_not_duplicate(client):
    """任务按「会议 + 条目」幂等：同一提案只能接受一次，任务只落一条。"""
    _prepare_m04(client)
    proposal_id = _add_proposal(
        meeting_id="m-04",
        project_id="p-02",
        project_name="物资借还工具",
        kind="task",
        category="继续推进",
        label="登记表",
        value="赵沐整理现有登记表和借还流程",
        evidence_quote="整理现有登记表和借还流程",
        source_item_id="m-04-a01",
        dedupe_key="test-task-001",
    )
    # p-02 还不存在：先建项目再接受，避免用例依赖上一个用例的执行顺序
    created_project = client.get("/api/v1/projects").json()["data"]
    if not any(row["id"] == "p-02" for row in created_project):
        _add_proposal(
            meeting_id="m-04",
            project_name="物资借还工具",
            kind="new_project",
            category="其他",
            label="新项目",
            value="物资借还工具：先做简单版，找三个社团试用",
            evidence_quote="物资借还工具是另外一项工作，先做简单版，找三个社团试用",
            dedupe_key="test-task-project-001",
        )
        rows = client.get(
            "/api/v1/meetings/m-04/project-proposals", params={"pending_only": True}
        ).json()["data"]
        starter = next(row for row in rows if row["kind"] == "new_project")
        created = client.post(f"/api/v1/project-proposals/{starter['id']}/accept").json()["data"]
        change = next(row for row in created["project"]["changes"] if row["kind"] == "project_create")
        assert change["new_value"].count("物资借还工具") == 1
        assert created["project"]["goal"] == "先做简单版，找三个社团试用"

    accepted = client.post(
        f"/api/v1/project-proposals/{proposal_id}/accept",
        json={"value": "赵沐整理现有登记表和借还流程，先出纸质版"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["written"] == "task"
    project_id = accepted.json()["data"]["project"]["id"]
    tasks = _project(client, project_id)["tasks"]
    assert len([row for row in tasks if row["meeting_id"] == "m-04" and "整理现有" in row["text"]]) == 1
    assert any(row["text"] == "赵沐整理现有登记表和借还流程，先出纸质版" for row in tasks)

    again = client.post(f"/api/v1/project-proposals/{proposal_id}/accept")
    assert again.status_code == 409
