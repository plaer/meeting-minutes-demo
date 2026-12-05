"""会议级删除、摘要改写、议题转结论。

三条都围绕「保护」：
- 删会议必须提交与标题完全一致的确认串，删的是软删除，列表隐藏、详情 404，但能恢复；
- 摘要可以人工改写，但不能改空，也不能拿着旧版本号覆盖别人刚改过的内容；
- 待确认议题必须人工确认才能升级成结论，编号重排，原编号写进审计。
"""

from __future__ import annotations

from cases import by_key


def _audit(client, meeting_id: str) -> list[dict]:
    return client.get(f"/api/v1/meetings/{meeting_id}/audit").json()["data"]


def test_delete_meeting_needs_exact_title_and_is_reversible(client, create_meeting):
    """标题不对 → 400 且会议还在；对了 → 列表消失、详情 404；恢复后原样回来。"""
    case = by_key("normal")
    meeting_id = create_meeting(case)
    title = case["title"]

    wrong = client.delete(
        f"/api/v1/meetings/{meeting_id}", params={"title": "随手写个标题"}
    )
    assert wrong.status_code == 400
    assert wrong.json()["code"] == 40001
    assert client.get(f"/api/v1/meetings/{meeting_id}").status_code == 200

    removed = client.delete(f"/api/v1/meetings/{meeting_id}", params={"title": title})
    assert removed.status_code == 200, removed.text
    assert removed.json()["data"]["deleted"] is True

    listing = client.get("/api/v1/meetings", params={"page_size": 50}).json()["data"]
    assert meeting_id not in [row["id"] for row in listing["items"]]
    assert client.get(f"/api/v1/meetings/{meeting_id}").status_code == 404

    audit = _audit(client, meeting_id)
    assert any(row["action"] == "delete_meeting" for row in audit)

    restored = client.post(f"/api/v1/meetings/{meeting_id}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["data"]["id"] == meeting_id
    assert client.get(f"/api/v1/meetings/{meeting_id}").status_code == 200
    listing = client.get("/api/v1/meetings", params={"page_size": 50}).json()["data"]
    assert meeting_id in [row["id"] for row in listing["items"]]
    assert any(row["action"] == "restore_meeting" for row in _audit(client, meeting_id))


def test_restore_active_meeting_is_conflict(client, create_meeting):
    """没被删的会议去恢复：不是 500，而是明确的 409，前端好提示。"""
    meeting_id = create_meeting(by_key("no_todo"))
    response = client.post(f"/api/v1/meetings/{meeting_id}/restore")
    assert response.status_code == 409
    assert response.json()["code"] == 40901


def test_summary_edit_is_audited_and_version_guarded(client, extract):
    """摘要能改、版本 +1、写审计；空摘要被拒；旧版本号覆盖被 409 拦住。"""
    meeting_id, minutes = extract(by_key("normal"))
    revision = minutes["revision_no"]

    response = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/summary",
        json={"summary": "（人工改写）本次会议确认了三项排期，并留了一个待补负责人的事项。", "revision_no": revision},
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["revision_no"] == revision + 1
    assert updated["summary"].startswith("（人工改写）")
    assert any(row["action"] == "edit_summary" for row in _audit(client, meeting_id))

    empty = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/summary",
        json={"summary": "   ", "revision_no": updated["revision_no"]},
    )
    assert empty.status_code == 400
    assert empty.json()["code"] == 40001

    stale = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/summary",
        json={"summary": "拿着旧版本号硬改", "revision_no": revision},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == 40901


def test_promote_issue_becomes_decision(client, extract):
    """待确认议题人工确认后进入结论、编号改成 d 系列、原编号写进审计。"""
    meeting_id, minutes = extract(by_key("suggestion"))
    issue = minutes["open_issues"][0]
    assert issue["id"].split("-")[-1].startswith("q")

    response = client.post(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{issue['id']}/promote"
    )
    assert response.status_code == 200, response.text
    after = response.json()["data"]
    assert after["revision_no"] == minutes["revision_no"] + 1
    assert len(after["decisions"]) == len(minutes["decisions"]) + 1
    assert len(after["open_issues"]) == len(minutes["open_issues"]) - 1
    promoted = next(item for item in after["decisions"] if item["text"] == issue["text"])
    assert promoted["id"].split("-")[-1].startswith("d")
    assert "人工确认" in promoted["note"]
    # 原文出处不能因为换编号丢掉
    assert promoted["evidence"]["quote"] == issue["evidence"]["quote"]

    audit = _audit(client, meeting_id)
    row = next(item for item in audit if item["action"] == "promote_issue")
    assert issue["id"] in row["before"]
    assert promoted["id"] in row["after"]

    # 已经是结论的条目不能再转一次
    again = client.post(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{promoted['id']}/promote"
    )
    assert again.status_code == 400
    assert again.json()["code"] == 40001

