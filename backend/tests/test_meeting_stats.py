"""首页统计接口：口径必须和「列表逐页累加」完全一致。

首页原来靠循环翻页累加，改成一次聚合查询后，最容易出的错是
把软删除的会、转写失败的占位会也算了进去。这个用例就是防这个。
"""

from __future__ import annotations


def test_meeting_stats_matches_paged_list(client):
    first = client.get("/api/v1/meetings", params={"page_size": 1}).json()["data"]
    total = first["total"]

    items: list[dict] = []
    page = 1
    while len(items) < total:
        body = client.get(
            "/api/v1/meetings", params={"page": page, "page_size": 50}
        ).json()["data"]
        if not body["items"]:
            break
        items.extend(body["items"])
        page += 1

    assert len(items) == total

    stats = client.get("/api/v1/meetings/stats").json()["data"]
    assert stats["meetings"] == len(items)
    assert stats["items"] == sum(item["items_count"] for item in items)
    assert stats["minutes"] == sum(item["duration_min"] for item in items)
    assert stats["people"] == sum(item["participants_count"] for item in items)
