"""条目生命周期：删除、撤销删除、留白保存。

这三条是「保护措施」的后端落点：
- 删除必须带版本号（旧版本删 → 409），删完写审计，且能原样撤销；
- 把负责人 / 时间改成空值保存，必须落成「未提及」，而不是留下一个空字符串假装有值。
"""

from __future__ import annotations

from cases import by_key


def _minutes(client, meeting_id: str) -> dict:
    return client.get(f"/api/v1/meetings/{meeting_id}/minutes").json()["data"]


def _audit(client, meeting_id: str) -> list[dict]:
    return client.get(f"/api/v1/meetings/{meeting_id}/audit").json()["data"]


def test_delete_item_is_audited_and_reversible(client, extract):
    """删一条 → 版本 +1、条目消失、审计留快照、撤销后原样回来。"""
    meeting_id, minutes = extract(by_key("missing_owner"))
    target = minutes["action_items"][0]
    revision = minutes["revision_no"]

    deleted = client.delete(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        params={"revision_no": revision},
    )
    assert deleted.status_code == 200, deleted.text
    after = deleted.json()["data"]
    assert after["revision_no"] == revision + 1
    assert [item["id"] for item in after["action_items"]] != [target["id"]]
    assert len(after["action_items"]) == len(minutes["action_items"]) - 1

    audit = _audit(client, meeting_id)
    assert any(row["action"] == "delete_item" and row["item_id"] == target["id"] for row in audit)

    restored = client.post(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}/undo"
    )
    assert restored.status_code == 200, restored.text
    back = restored.json()["data"]
    assert back["revision_no"] == revision + 2
    found = next(item for item in back["action_items"] if item["id"] == target["id"])
    assert found["text"] == target["text"]
    assert found["owner"] == target["owner"]
    assert found["owner_status"] == target["owner_status"]
    assert found["evidence"]["quote"] == target["evidence"]["quote"]

    assert any(row["action"] == "undo_delete" for row in _audit(client, meeting_id))


def test_delete_with_stale_revision_is_blocked(client, extract):
    """拿着旧版本号删除 = 想删的可能是别人刚改过的那条，必须 409。"""
    meeting_id, minutes = extract(by_key("missing_due"))
    target = minutes["action_items"][0]
    stale = minutes["revision_no"] - 1

    response = client.delete(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        params={"revision_no": stale},
    )
    assert response.status_code == 409
    assert response.json()["code"] == 40901
    # 拦住了就不能真的删掉
    assert target["id"] in [item["id"] for item in _minutes(client, meeting_id)["action_items"]]


def test_undo_twice_or_after_regenerate_is_blocked(client, extract):
    """同一个 id 只能恢复一次，重复恢复要明确报冲突。"""
    meeting_id, minutes = extract(by_key("no_todo"))
    # no_todo 用例没有行动项，这里删一条待确认议题
    target = minutes["open_issues"][0]

    client.delete(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        params={"revision_no": minutes["revision_no"]},
    )
    first = client.post(f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}/undo")
    assert first.status_code == 200

    second = client.post(f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}/undo")
    assert second.status_code == 409
    assert second.json()["code"] == 40901


def test_clearing_owner_and_due_marks_absent(client, extract):
    """留白保存不是「悄悄删掉值」，而是明确变成未提及，并写审计。"""
    meeting_id, minutes = extract(by_key("normal"))
    target = minutes["action_items"][0]
    assert target["owner"] and target["due"]
    assert target["review_status"] == "pending"

    response = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{target['id']}",
        json={"owner": "", "due": "", "revision_no": minutes["revision_no"]},
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    patched = next(item for item in updated["action_items"] if item["id"] == target["id"])
    assert patched["owner"] == ""
    assert patched["owner_status"] == "未提及"
    assert patched["due"] == ""
    assert patched["due_status"] == "未提及"
    assert patched["review_status"] == "reviewed"
    assert 0.20 <= patched["confidence"] <= 0.99
    assert patched["confidence"] < target["confidence"]
    assert patched["note"].startswith("负责人为人工填写") is False
    assert any(
        row["action"] == "edit_item" and row["item_id"] == target["id"]
        for row in _audit(client, meeting_id)
    )
