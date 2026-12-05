"""演示数据：会议与纪要。

仅用于原型联调，全部存放在内存里，进程重启即恢复原样；不落库、不接模型。
业务层（`minutes_service` 等）恢复后，这里整体替换即可。

注意：会议、人名、议题全部为虚构示例，与任何真实人员无关，不要往这里写真实姓名。
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime

MEETINGS: list[dict] = [
    {
        "id": "m-01",
        "title": "训练营开营与技术栈选型评审",
        "topic": "技术选型",
        "date": "2026-11-18",
        "start_time": "09:30",
        "duration_min": 95,
        "status": "completed",
        "location": "行政楼 302",
        "doc_name": "开营-技术选型-转写.txt",
        "participants": [
            {"name": "周老师", "role": "指导教师"},
            {"name": "林舟", "role": "项目负责人"},
            {"name": "王文浩", "role": "前端"},
            {"name": "李思远", "role": "后端"},
            {"name": "陈然", "role": "算法"},
            {"name": "赵沐", "role": "会议记录"},
        ],
    },
    {
        "id": "m-02",
        "title": "SRT 多模态数据标注周会",
        "topic": "数据与标注",
        "date": "2026-11-20",
        "start_time": "14:00",
        "duration_min": 50,
        "status": "completed",
        "location": "线上 · 飞书会议",
        "doc_name": "SRT-标注周会-转写.txt",
        "participants": [
            {"name": "林舟", "role": "项目负责人"},
            {"name": "陈然", "role": "算法"},
            {"name": "孙可", "role": "标注"},
            {"name": "李思远", "role": "后端"},
        ],
    },
    {
        "id": "m-03",
        "title": "前端页面走查与交互评审",
        "topic": "前端",
        "date": "2026-11-24",
        "start_time": "16:10",
        "duration_min": 70,
        "status": "processing",
        "location": "教学楼 B206",
        "doc_name": "前端走查-转写.txt",
        "participants": [
            {"name": "王文浩", "role": "前端"},
            {"name": "林舟", "role": "项目负责人"},
            {"name": "赵沐", "role": "会议记录"},
        ],
    },
    {
        "id": "m-04",
        "title": "答辩材料与演示脚本对齐",
        "topic": "答辩",
        "date": "2026-11-27",
        "start_time": "20:00",
        "duration_min": 45,
        "status": "draft",
        "location": "线上 · 腾讯会议",
        "doc_name": "答辩脚本-草稿.txt",
        "participants": [
            {"name": "林舟", "role": "项目负责人"},
            {"name": "周老师", "role": "指导教师"},
            {"name": "孙可", "role": "标注"},
        ],
    },
]

MINUTES: dict[str, dict] = {
    "m-01": {
        "meeting_id": "m-01",
        "summary": "会议确定以 FastAPI 分层骨架作为后端起点，本周先跑通时间接口，再依次补会议导入、纪要抽取与溯源。模型接入排在骨架之后，避免返工。",
        "decisions": [
            "后端采用 FastAPI + SQLAlchemy 分层，路由层只做参数校验与响应包装",
            "模型输出先过 Pydantic 硬约束，再做溯源匹配与兜底",
            "演示环境固定 8000 / 5173 两个端口，局域网可直连",
        ],
        "todos": [
            {"id": "t-0101", "owner": "李思远", "task": "搭好后端分层骨架并跑通 /api/v1/time", "due": "11-20", "done": True},
            {"id": "t-0102", "owner": "王文浩", "task": "完成首页与时间面板联调", "due": "11-22", "done": True},
            {"id": "t-0103", "owner": "陈然", "task": "评估说话人分离方案，给出混说场景的准确率基线", "due": "11-25", "done": False},
            {"id": "t-0104", "owner": "赵沐", "task": "把本次决议整理进项目说明文档", "due": "11-21", "done": True},
        ],
        "items": [
            {
                "id": "i-0101",
                "kind": "topic",
                "speaker": "周老师",
                "time": "00:12",
                "text": "先把后端骨架定下来，不要一上来就堆模型调用。",
                "source_text": "我们先不用急着接模型，后端骨架定下来再说，不然到时候全得返工。",
            },
            {
                "id": "i-0102",
                "kind": "decision",
                "speaker": "林舟",
                "time": "00:26",
                "text": "后端采用 FastAPI + SQLAlchemy 分层，api → services → models 单向依赖。",
                "source_text": "后端就按分层来，路由层不要写业务，services 里也不要出现 Request 这种东西。",
            },
            {
                "id": "i-0103",
                "kind": "decision",
                "speaker": "李思远",
                "time": "00:34",
                "text": "统一响应包体为 {code, message, data, trace_id}，时间接口先跑通。",
                "source_text": "我先写个最小接口，返回统一包体，带上 trace_id，前端先按这个调。",
            },
            {
                "id": "i-0104",
                "kind": "todo",
                "speaker": "赵沐",
                "time": "00:41",
                "text": "王文浩本周内完成首页与时间接口联调。",
                "source_text": "文浩你这边这周把首页搭出来，先跟时间接口连一下，别等到下周。",
            },
            {
                "id": "i-0105",
                "kind": "risk",
                "speaker": "陈然",
                "time": "01:02",
                "text": "ASR 在多人混说时准确率明显下降，说话人分离需要单独评估。",
                "source_text": "现在这个转写，几个人同时说话的时候基本就糊了，说话人分离得单独测一下。",
            },
            {
                "id": "i-0106",
                "kind": "decision",
                "speaker": "林舟",
                "time": "01:18",
                "text": "模型输出必须先过 Pydantic 硬约束，再进入溯源与后处理。",
                "source_text": "模型返回的东西不能直接用，先过一遍 schema，不合法就重试或者兜底。",
            },
            {
                "id": "i-0107",
                "kind": "topic",
                "speaker": "周老师",
                "time": "01:30",
                "text": "演示环境统一 8000 / 5173，答辩现场用局域网直连。",
                "source_text": "答辩那天就用你们本机跑，端口固定好，手机连同一个网也能打开。",
            },
        ],
        "updated_at": "2026-11-18 11:12",
    },
    "m-02": {
        "meeting_id": "m-02",
        "summary": "本周标注进度约 62%，共 1,840 条样本通过质检。主要问题是跨模态对齐口径不一致，决定先冻结标注规范 V2.1，再补 200 条争议样本复核。",
        "decisions": [
            "冻结标注规范 V2.1，本周起新样本一律按此版本执行",
            "争议样本单独建集合，由两人交叉复核后再入库",
            "训练集与验证集按来源视频切分，避免同一场景泄漏",
        ],
        "todos": [
            {"id": "t-0201", "owner": "孙可", "task": "按 V2.1 规范补标 200 条争议样本", "due": "11-24", "done": False},
            {"id": "t-0202", "owner": "陈然", "task": "重切训练/验证集并给出泄漏检查报告", "due": "11-26", "done": False},
            {"id": "t-0203", "owner": "李思远", "task": "标注平台加一个规范版本字段", "due": "11-27", "done": True},
        ],
        "items": [
            {
                "id": "i-0201",
                "kind": "topic",
                "speaker": "孙可",
                "time": "00:08",
                "text": "本周完成 1,840 条，质检通过率 62%。",
                "source_text": "这周一共过了一千八百四十条，质检通过率大概六成二。",
            },
            {
                "id": "i-0202",
                "kind": "risk",
                "speaker": "陈然",
                "time": "00:19",
                "text": "跨模态对齐口径不统一，同一段视频两人标出的时间窗相差近 1 秒。",
                "source_text": "同样的片段，两个人标的时间窗差挺多的，有的差了快一秒。",
            },
            {
                "id": "i-0203",
                "kind": "decision",
                "speaker": "林舟",
                "time": "00:27",
                "text": "冻结标注规范 V2.1，新样本统一按此版本执行。",
                "source_text": "规范先冻结，V2.1 就定死，后面别再改口径了。",
            },
            {
                "id": "i-0204",
                "kind": "decision",
                "speaker": "陈然",
                "time": "00:35",
                "text": "训练集与验证集按来源视频切分，防止同一场景泄漏。",
                "source_text": "切分别按样本随机切，按视频切，不然同一个场景训练验证都有。",
            },
            {
                "id": "i-0205",
                "kind": "todo",
                "speaker": "孙可",
                "time": "00:43",
                "text": "补标 200 条争议样本，两人交叉复核后入库。",
                "source_text": "有争议的那两百条我重新过一遍，两个人交叉看，确认了再入库。",
            },
        ],
        "updated_at": "2026-11-20 15:02",
    },
    "m-03": {
        "meeting_id": "m-03",
        "summary": "走查首页与纪要页的交互，确认导航、状态标签与空态三处需要重做；时间面板保留，但错误提示要从技术报错改成可操作的排查建议。",
        "decisions": [
            "导航固定为「首页 / 会议库」，移动端折叠为图标",
            "会议状态统一三种：已完成、生成中、草稿，配色跟主题走",
            "接口失败时展示排查建议，不直接暴露异常堆栈",
        ],
        "todos": [
            {"id": "t-0301", "owner": "王文浩", "task": "重做导航与状态标签样式", "due": "11-26", "done": False},
            {"id": "t-0302", "owner": "王文浩", "task": "补会议库空态与加载骨架", "due": "11-27", "done": False},
            {"id": "t-0303", "owner": "赵沐", "task": "整理走查问题清单并同步到项目文档", "due": "11-25", "done": True},
        ],
        "items": [
            {
                "id": "i-0301",
                "kind": "topic",
                "speaker": "王文浩",
                "time": "00:05",
                "text": "首页顶栏信息密度偏高，标签抢了标题的注意力。",
                "source_text": "顶栏那块太挤了，标签比标题还显眼，得收一收。",
            },
            {
                "id": "i-0302",
                "kind": "decision",
                "speaker": "林舟",
                "time": "00:14",
                "text": "导航只保留「首页 / 会议库」两项，移动端折叠成图标。",
                "source_text": "导航别搞多，就两个入口，手机上收起来就行。",
            },
            {
                "id": "i-0303",
                "kind": "risk",
                "speaker": "赵沐",
                "time": "00:22",
                "text": "接口报错直接把异常文本抛给用户，演示时很容易被追问。",
                "source_text": "现在报错直接把异常贴出来了，答辩的时候老师一问就露馅。",
            },
            {
                "id": "i-0304",
                "kind": "decision",
                "speaker": "王文浩",
                "time": "00:31",
                "text": "失败态改成排查建议：确认 8000 端口、检查代理、重试。",
                "source_text": "报错就写清楚先查 8000 端口，再看代理，给个重试按钮。",
            },
            {
                "id": "i-0305",
                "kind": "todo",
                "speaker": "王文浩",
                "time": "00:39",
                "text": "补齐会议库的空态与加载骨架。",
                "source_text": "列表没数据的时候得有个空态，别就一片白，加载也给个骨架。",
            },
        ],
        "updated_at": "2026-11-24 17:20",
    },
    "m-04": {
        "meeting_id": "m-04",
        "summary": "草稿阶段。确定答辩主线为「录音 → 纪要 → 溯源」三步演示，控制在 8 分钟内；演示数据改用真实周会录音，脚本待补。",
        "decisions": [
            "答辩主线：录音导入、纪要生成、逐条溯源，三步串讲",
            "总时长压到 8 分钟以内，留 2 分钟问答",
        ],
        "todos": [
            {"id": "t-0401", "owner": "林舟", "task": "写答辩逐页脚本与讲稿", "due": "11-29", "done": False},
            {"id": "t-0402", "owner": "孙可", "task": "挑一段 3 分钟真实周会录音做演示素材", "due": "11-29", "done": False},
        ],
        "items": [
            {
                "id": "i-0401",
                "kind": "decision",
                "speaker": "周老师",
                "time": "00:06",
                "text": "答辩主线按「录音 → 纪要 → 溯源」三步走，别铺功能清单。",
                "source_text": "你们别一页一页讲功能，就按录音、出纪要、点一条看原文，三步讲完。",
            },
            {
                "id": "i-0402",
                "kind": "risk",
                "speaker": "林舟",
                "time": "00:15",
                "text": "演示素材目前是构造文本，现场被要求放真实录音会接不住。",
                "source_text": "现在用的都是编好的文本，万一老师让放个真录音，我们就没法演了。",
            },
            {
                "id": "i-0403",
                "kind": "todo",
                "speaker": "林舟",
                "time": "00:23",
                "text": "11-29 前交答辩逐页脚本，控制在 8 分钟。",
                "source_text": "脚本我周五之前出，八分钟以内，别超时。",
            },
        ],
        "updated_at": "2026-11-27 20:41",
    },
}


def _public(meeting: dict) -> dict:
    """列表项：去掉参与人明细，只留人数。"""
    return {
        "id": meeting["id"],
        "title": meeting["title"],
        "topic": meeting["topic"],
        "date": meeting["date"],
        "start_time": meeting["start_time"],
        "duration_min": meeting["duration_min"],
        "status": meeting["status"],
        "location": meeting["location"],
        "doc_name": meeting["doc_name"],
        "participants_count": len(meeting["participants"]),
        "items_count": len(MINUTES.get(meeting["id"], {}).get("items", [])),
    }


def list_meetings(keyword: str = "", status: str = "") -> list[dict]:
    items = MEETINGS
    if status:
        items = [m for m in items if m["status"] == status]
    if keyword:
        key = keyword.strip().lower()
        items = [
            m
            for m in items
            if key in m["title"].lower()
            or key in m["topic"].lower()
            or key in m["doc_name"].lower()
            or any(key in p["name"].lower() for p in m["participants"])
        ]
    return [_public(m) for m in items]


def get_meeting(meeting_id: str) -> dict | None:
    for meeting in MEETINGS:
        if meeting["id"] == meeting_id:
            data = _public(meeting)
            data["participants"] = deepcopy(meeting["participants"])
            return data
    return None


def get_minutes(meeting_id: str) -> dict | None:
    minutes = MINUTES.get(meeting_id)
    return deepcopy(minutes) if minutes else None


def toggle_todo(meeting_id: str, todo_id: str, done: bool | None) -> dict | None:
    """切换待办完成态；`done` 为 None 时取反。找不到返回 None。"""
    minutes = MINUTES.get(meeting_id)
    if not minutes:
        return None
    for todo in minutes["todos"]:
        if todo["id"] == todo_id:
            todo["done"] = (not todo["done"]) if done is None else done
            return deepcopy(todo)
    return None


def _next_id() -> str:
    nums = [int(m["id"].split("-")[1]) for m in MEETINGS]
    return f"m-{max(nums) + 1:02d}" if nums else "m-01"


def create_meeting(
    *,
    title: str,
    held_at: datetime,
    participants: list[str],
    transcript: str,
) -> dict:
    """手动录入一场会议：只落会议与原文，纪要条目等模型接入后补。"""
    meeting_id = _next_id()
    date = held_at.strftime("%Y-%m-%d")
    start_time = held_at.strftime("%H:%M")
    text = transcript.strip()
    chars = len(text)

    meeting = {
        "id": meeting_id,
        "title": title.strip(),
        "topic": "手动录入",
        "date": date,
        "start_time": start_time,
        "duration_min": 0,
        "status": "draft",
        "location": "手动录入",
        "doc_name": f"{title.strip()}-原文.txt",
        "participants": [
            {"name": name.strip(), "role": "参会人"}
            for name in participants
            if name.strip()
        ],
    }

    # 新会议插到最前，列表默认按时间倒序展示的观感一致
    MEETINGS.insert(0, meeting)

    MINUTES[meeting_id] = {
        "meeting_id": meeting_id,
        "summary": f"已接收 {chars} 字原文，结构化抽取尚未接入。接入模型后这里会给出摘要与四类条目。",
        "decisions": [],
        "todos": [],
        "items": [],
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    data = _public(meeting)
    data["participants"] = deepcopy(meeting["participants"])
    return data

