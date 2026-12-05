"""内置演示数据：首次启动且库为空时灌入。

会议、人名、议题全部虚构，与真实人员无关（用户偏好也要求演示数据不用真名）。
三场会议各自埋了一个验收点：
- m-01：正常会议 + 一句"要不要考虑…"的建议（不能算结论）
- m-02：结论明确，但有一条任务没有截止时间
- m-03：任务缺负责人，另外存在需要现场确认的问题
"""

from __future__ import annotations

import json
import shutil
import wave
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.audio import AudioAsset, TranscriptStatus
from app.models.meeting import Meeting
from app.models.minutes import Minutes
from app.models.project import Project, ProjectFact, ProjectMeeting, ProjectTask
from app.services import document_service

DEMO_MEETINGS: list[dict] = [
    {
        "id": "m-01",
        "title": "训练营开营与技术栈选型评审",
        "topic": "技术选型",
        "meeting_date": date(2026, 11, 18),
        "start_time": "09:30",
        "duration_min": 95,
        "location": "行政楼 302",
        "doc_name": "开营-技术选型-转写.txt",
        "participants": ["周老师", "林舟", "王文浩", "李思远", "陈然", "赵沐"],
        "transcript": """周老师：今天主要是把后端骨架和模型接入的顺序定下来，别一上来就堆功能。
林舟：现在有两种做法，一种是先把接口全铺开，另一种是先跑通一条最小链路。我个人倾向于先跑通最小链路。
李思远：同意，先把会议导入到纪要生成这条链路打通，其他页面后面再补。
周老师：那就按最小链路来，这周先把会议导入和纪要生成跑通，别再开新分支了。
王文浩：前端这边我可以配合，首页和详情页的框架我先搭出来。
林舟：文浩你这周五之前把详情页框架搭好，接口字段我一会儿先给你一版。
陈然：模型那边要注意，输出格式必须约束住，不然解析起来很麻烦。要不要考虑直接上 JSON Schema？
周老师：JSON Schema 这个先不急，得看网关支不支持，回头再定。
孙可：另外标注平台的规范版本字段，是不是也该加一下？
林舟：那个排在纪要功能之后，先记着。
李思远：我这边下周三之前把抽取接口调通，需要一份真实一点的会议转写做测试。
周老师：测试数据注意脱敏，别把真实姓名放进去。
林舟：明白，统一用化名，人名一律虚构。
""",
    },
    {
        "id": "m-02",
        "title": "SRT 多模态数据标注周会",
        "topic": "数据与标注",
        "meeting_date": date(2026, 11, 20),
        "start_time": "14:00",
        "duration_min": 50,
        "location": "线上 · 飞书会议",
        "doc_name": "SRT-标注周会-转写.txt",
        "participants": ["林舟", "陈然", "孙可", "李思远"],
        "transcript": """孙可：这一周一共过审两千一百条，质检通过率大概七成。
陈然：时间窗对齐还是有问题，同一段视频两个人标的能差快一秒。
林舟：规范这块今天得定下来。V2.1 就冻结，后面新样本一律按这个版本走，不再改口径。
孙可：有争议的样本我挑出来单独放一个集合，两个人交叉复核之后再入库。
陈然：切分也得改，按视频切，不要按样本随机切，不然同一个场景训练集验证集都有。
林舟：对，按视频切，这个也定了。
孙可：那批争议样本大概三百条，我下周过一遍。
陈然：我这边要重跑一次泄漏检查，具体时间还没定下来。
周老师：标注质量要盯住，不然模型训练出来全是噪声。
孙可：要不要再加一道抽检？比如每天抽百分之五。
林舟：抽检这个先记下来，下次周会再定比例。
""",
    },
    {
        "id": "m-03",
        "title": "答辩材料与演示脚本对齐",
        "topic": "答辩",
        "meeting_date": date(2026, 11, 27),
        "start_time": "20:00",
        "duration_min": 45,
        "location": "线上 · 腾讯会议",
        "doc_name": "答辩脚本-转写.txt",
        "participants": ["林舟", "周老师", "赵沐", "王文浩", "孙可"],
        "transcript": """周老师：答辩就八分钟，别铺功能清单，按录音、出纪要、点一条看原文，三步讲完。
林舟：明白。那演示数据用哪份？
周老师：就用你们上周那次周会录音，三分钟左右够了。
赵沐：录屏我这边可以录，但得先把脚本定下来。
林舟：脚本我来写，周五之前给第一版。
王文浩：投屏要不要提前试一下？上次会议室那个转接头不太稳。
周老师：提前一天去试，别到现场才发现不行。
林舟：好，答辩前一天下午去试设备。
孙可：现场如果老师要求换一份没见过的会议记录，我们能不能当场跑？
林舟：可以，把原文粘贴进去就行，模型那边大概十几秒出结果。
""",
    },
]


def seed_if_empty(db: Session) -> int:
    """库里没有会议时灌入演示数据；已存在则原样跳过。"""
    existing = db.scalar(select(func.count()).select_from(Meeting)) or 0
    if existing > 0:
        return 0

    for demo in DEMO_MEETINGS:
        meeting = Meeting(
            id=demo["id"],
            title=demo["title"],
            topic=demo["topic"],
            meeting_date=demo["meeting_date"],
            start_time=demo["start_time"],
            duration_min=demo["duration_min"],
            status="draft",
            location=demo["location"],
            doc_name=demo["doc_name"],
            participants=json.dumps(
                [{"name": name, "role": "参会人"} for name in demo["participants"]],
                ensure_ascii=False,
            ),
            created_at=datetime.now().astimezone(),
            updated_at=datetime.now().astimezone(),
        )
        db.add(meeting)
        db.flush()
        document_service.attach(db, meeting.id, demo["transcript"])
        db.add(Minutes(meeting_id=meeting.id, revision_no=0, extract_status="none"))

    db.commit()
    return len(DEMO_MEETINGS)


# ---------------------------------------------------------------- T2 演示数据（可增量补）

M04_TITLE = "分享会检查与物资工具启动"
M04_TRANSCRIPT = """周老师：第三场会主要看分享会准备到哪一步，另外把物资借还工具这件事立起来。
林舟：分享会时间已经定了，十二月十一日下午两点到四点，地点教二楼301。
李思远：人数上限原来按八十人计划，教室容量不够，后来调整成六十人，正式报名五十六人。
林舟：报名表和海报终稿已经完成，嘉宾也都确认了。
王文浩：离线演示材料我这边收集，签到流程还没排。
周老师：网络还是不稳定，设备检查虽然做了，但不能算全部准备完成，摄影的人还没定。
赵沐：物资借还工具是另外一项工作，先做简单版，找三个社团试用。
周老师：这个工具暂不做审批、自动提醒、采购和报废，先把借还流程跑通。
赵沐：我先整理现有登记表和借还流程，十二月十五日之前给出来。
王悦：借出、归还的页面草图，我十二月十七日之前交。
李航：可试用版本十二月二十二日之前完成。
周老师：这两件事分开记，别混到分享会里，归属不清楚的先留着待确认。
"""

# 系统语音识别器的原始输出（真实录制，错字与断句都保留）：
# 「脚二楼」应为「教二楼」、「林周」应为「林舟」……正是 T2 要人工校对的地方
M04_INITIAL_TRANSCRIPT = """周老师第三场会主要看分享会准备到哪一步另外大雾字节还工具这件事立起来林周分享会时间已经定了12月 11日 2:00PM到四点地点脚二楼301
力资源别墅上限原来按80人计划教室容量不够后来调整成60人正式报名56人
林周报名表和海报中搞已经完成嘉宾也都确认了
？澧县也是材料我这边收集见到流程还没他一周老师网络还是不稳定设备检查虽然作了但不能算全部准备完成摄影的人还没定
帐目不自己还工具是另外一项工作先做简单搬着三个社团使用
老师这个工具暂不做审批自动提醒采购和报废先把家还流程泡桐帐目我先整理现有登记表和解还流程12月 15日之前给出来
王月戒除归还的页面草图我12月 17日至建交
行可试用版本12月 22日之前完成
老师这两件事分开记别混到分享会理归属不清楚得先留着带确认"""

M04_SEGMENTS = [
    {"text": "周老师第三场会主要看分享会准备到哪一步另外大雾字节还工具这件事立起来林周分享会时间已经定了12月 11日 2:00PM到四点地点脚二楼301", "confidence": 0.505},
    {"text": "力资源别墅上限原来按80人计划教室容量不够后来调整成60人正式报名56人", "confidence": 0.372},
    {"text": "林周报名表和海报中搞已经完成嘉宾也都确认了", "confidence": 0.551},
    {"text": "？澧县也是材料我这边收集见到流程还没他一周老师网络还是不稳定设备检查虽然作了但不能算全部准备完成摄影的人还没定", "confidence": 0.488},
    {"text": "帐目不自己还工具是另外一项工作先做简单搬着三个社团使用", "confidence": 0.379},
    {"text": "老师这个工具暂不做审批自动提醒采购和报废先把家还流程泡桐帐目我先整理现有登记表和解还流程12月 15日之前给出来", "confidence": 0.461},
    {"text": "王月戒除归还的页面草图我12月 17日至建交", "confidence": 0.549},
    {"text": "行可试用版本12月 22日之前完成", "confidence": 0.301},
    {"text": "老师这两件事分开记别混到分享会理归属不清楚得先留着带确认", "confidence": 0.409},
]

M05_TRANSCRIPT = """周老师：分享会先按十二月十一日下午两点到四点准备，场地还没定，先在教二楼找。
林舟：人数先按八十人计划，报名下周开始。
李航：嘉宾我来联系，两个老师加一个学长，回复时间还没定。
王文浩：海报初稿这周出，报名表跟海报一起放。
李思远：设备测试先不定人，等场地确认以后再说。
周老师：这次不全程录像，先只录开场和演示部分，后面再定。
"""

P01_FACTS = [
    ("时间与场地", "活动时间", "12 月 11 日 14:00—16:00", "m-05", "分享会先按十二月十一日下午两点到四点准备", "早期安排，已确认"),
    ("时间与场地", "场地", "待定（教二楼待确认）", "m-05", "场地还没定，先在教二楼找", "场地尚未确认"),
    ("名额与报名", "人数上限", "80 人（早期计划）", "m-05", "人数先按八十人计划", "教室容量后来有调整"),
    ("名额与报名", "正式报名", "尚未开始", "m-05", "报名下周开始", ""),
    ("已完成", "嘉宾邀请", "李航联系中（2 位老师 + 1 位学长）", "m-05", "嘉宾我来联系，两个老师加一个学长", "回复时间待定"),
    ("继续推进", "海报", "初稿本周出，报名表随海报一起", "m-05", "海报初稿这周出，报名表跟海报一起放", ""),
]

# 结营培训会按真实会议内容改写，人名统一替换为虚构；只保留与 T2 项目跟进相关的信息。
M06_TRANSCRIPT = """周老师：今天把大模型接口、工具调用和语音交互这三块过一遍，重点是把调用链路跑通。
林舟：先在百炼平台创建 API Key，学生认证可以领三百元代金券，新用户和实时模型还有免费额度，够这两周用。
周老师：调用时 system 放角色和指令，user 放这次的问题；thinking 可以关，也可以按低中高开。
李思远：流式和非流式差别很明显，非流式等了十几秒，流式像打字机一样逐字出。
周老师：前端要按 Markdown 渲染；usage 里的缓存命中要关注，能省不少 token。
林舟：工具调用要分两次，第一次模型说要查什么，系统执行完把结果放回 user，再调一次模型出答案。
周老师：复杂任务不是一问一答，工具结果不够它会继续调，直到能回答为止。
李思远：语音这边原来 ASR、LLM、TTS 串行，延迟太长还打断不了；可以把首字符先送 TTS。
周老师：VAD 的静音阈值别一刀切，八百毫秒容易把人思考的停顿当成说完；实时模型能音频进音频出，还支持打断和续接。
林舟：播放端还要加队列，用户插话就清空，不然旧音频堵着新回复。
李思远：刚才有同学提到，让 AI 读取历史会议信息、回答项目现在做到哪一步，这个方向我觉得可以做成结营作品。
周老师：这个想法可以，但别做成一个大而全的问答，先把项目当前情况、变化和任务沉淀好。
周老师：课程到这里结束，接下来是为期两周的项目实战，两周后每人提交一个 AI 项目作品。
周老师：线上集中答疑安排一次，大约一小时，具体时间我发到训练营群里。
"""

CAMP_FACTS = [
    ("继续推进", "项目周期", "两周（2026-11-29 起）", "m-06", "接下来是为期两周的项目实战", "结营实战"),
    ("继续推进", "交付物", "一个 AI 项目作品", "m-06", "两周后每人提交一个 AI 项目作品", "课程结营要求"),
    ("时间与场地", "线上答疑", "约 1 小时，具体时间待群内通知", "m-06", "线上集中答疑安排一次，大约一小时，具体时间我发到训练营群里", "时间待定"),
    ("其他", "模型预算", "学生认证 300 元代金券；新用户与实时模型有免费额度", "m-06", "学生认证可以领三百元代金券，新用户和实时模型还有免费额度", "覆盖两周开发"),
    ("其他", "项目设想", "让 AI 读取历史会议信息，回答项目现在做到哪一步", "m-06", "让 AI 读取历史会议信息、回答项目现在做到哪一步", "项目跟进能力"),
    ("风险", "范围", "先沉淀项目当前情况、变化和任务，不做大而全问答", "m-06", "别做成一个大而全的问答，先把项目当前情况、变化和任务沉淀好", "按课程要求二选一，本项目聚焦项目跟进"),
]

CAMP_TASKS = [
    ("通知线上集中答疑的具体时间", "周老师", "明确", "待定", "待确认", "m-06-a01", "具体时间我发到训练营群里"),
    ("提交一个 AI 项目作品", "全体同学", "明确", "两周后", "待确认", "m-06-a02", "两周后每人提交一个 AI 项目作品"),
]


def ensure_t2_demo(db: Session) -> int:
    """补齐 T2 的两场会议、一场录音与分享会项目（幂等，重启不会重复插）。"""
    added = 0

    if db.get(Meeting, "m-05") is None:
        db.add(
            Meeting(
                id="m-05",
                title="AI 分享会筹备会",
                topic="活动筹备",
                meeting_date=date(2026, 12, 1),
                start_time="15:00",
                duration_min=40,
                status="draft",
                location="教二楼 301",
                doc_name="分享会-筹备-转写.txt",
                participants=json.dumps(
                    [{"name": name, "role": "参会人"} for name in ("周老师", "林舟", "李航", "王文浩", "李思远")],
                    ensure_ascii=False,
                ),
            )
        )
        db.flush()
        document_service.attach(db, "m-05", M05_TRANSCRIPT)
        db.add(Minutes(meeting_id="m-05", revision_no=0, extract_status="none"))
        added += 1

    if db.get(Meeting, "m-04") is None:
        db.add(
            Meeting(
                id="m-04",
                title=M04_TITLE,
                topic="项目检查",
                meeting_date=date(2026, 12, 8),
                start_time="15:00",
                duration_min=50,
                status="draft",
                location="教二楼 301",
                doc_name="分享会-检查-录音.wav",
                participants=json.dumps(
                    [{"name": name, "role": "参会人"} for name in ("周老师", "林舟", "李思远", "王文浩", "赵沐", "王悦", "李航")],
                    ensure_ascii=False,
                ),
            )
        )
        db.flush()
        document_service.attach(db, "m-04", M04_TRANSCRIPT)
        db.add(Minutes(meeting_id="m-04", revision_no=0, extract_status="none"))
        _seed_audio(db, "m-04")
        added += 1

    if db.get(Meeting, "m-06") is None:
        db.add(
            Meeting(
                id="m-06",
                title="AI 大模型应用培训（结营）",
                topic="培训与结营",
                meeting_date=date(2026, 11, 29),
                start_time="13:30",
                duration_min=165,
                status="draft",
                location="线上会议",
                doc_name="AI大模型应用培训-转写.txt",
                participants=json.dumps(
                    [{"name": name, "role": "参会人"} for name in ("周老师", "林舟", "李思远")],
                    ensure_ascii=False,
                ),
            )
        )
        db.flush()
        document_service.attach(db, "m-06", M06_TRANSCRIPT)
        db.add(Minutes(meeting_id="m-06", revision_no=0, extract_status="none"))
        added += 1

    if db.get(Project, "p-camp") is None:
        db.add(
            Project(
                id="p-camp",
                name="AI 训练营结营项目",
                goal="两周内完成一个项目跟进作品：把会议信息按项目持续积累，能验收、能答辩。",
                scope="聚焦项目跟进；多材料问答与语音交互不纳入。",
            )
        )
        db.flush()
        for category, label, value, meeting_id, quote, note in CAMP_FACTS:
            db.add(
                ProjectFact(
                    project_id="p-camp",
                    category=category,
                    label=label,
                    value=value,
                    source_meeting_id=meeting_id,
                    evidence_quote=quote,
                    note=note,
                )
            )
        for text, owner, owner_status, due, due_status, item_id, quote in CAMP_TASKS:
            db.add(
                ProjectTask(
                    project_id="p-camp",
                    meeting_id="m-06",
                    item_id=item_id,
                    text=text,
                    owner=owner,
                    owner_status=owner_status,
                    due=due,
                    due_status=due_status,
                    evidence_quote=quote,
                )
            )
        db.add(ProjectMeeting(project_id="p-camp", meeting_id="m-06"))
        added += 1

    if db.get(Project, "p-01") is None:
        db.add(
            Project(
                id="p-01",
                name="AI 应用实践分享会",
                goal="12 月 11 日做一场面向同学的 AI 应用实践分享，现场演示不出岔子。",
                scope="只做一场；不含跨校宣传与收费报名。",
            )
        )
        db.flush()
        for category, label, value, meeting_id, quote, note in P01_FACTS:
            db.add(
                ProjectFact(
                    project_id="p-01",
                    category=category,
                    label=label,
                    value=value,
                    source_meeting_id=meeting_id,
                    evidence_quote=quote,
                    note=note,
                )
            )
        db.add(ProjectMeeting(project_id="p-01", meeting_id="m-05"))
        added += 1

    db.commit()
    return added


def _seed_audio(db: Session, meeting_id: str) -> None:
    source = Path(__file__).resolve().parents[2] / "demo_media" / "sharing-check.wav"
    settings.audio_path.mkdir(parents=True, exist_ok=True)
    target = settings.audio_path / "m-04-demo.wav"
    if source.exists() and not target.exists():
        shutil.copyfile(source, target)
    duration = 0.0
    try:
        with wave.open(str(target), "rb") as handle:
            duration = round(handle.getnframes() / (handle.getframerate() or 16000), 1)
    except Exception:  # noqa: BLE001  文件缺失也不阻塞建会
        duration = 0.0

    db.add(
        AudioAsset(
            meeting_id=meeting_id,
            filename="sharing-check.wav",
            stored_name=target.name,
            mime="audio/wav",
            size_bytes=target.stat().st_size if target.exists() else 0,
            sha256="",
            duration_sec=duration,
            provider="windows",
            model="System.Speech zh-CN",
            initial_transcript=M04_INITIAL_TRANSCRIPT,
            segments=json.dumps(M04_SEGMENTS, ensure_ascii=False),
            transcript_status=TranscriptStatus.CONFIRMED,
            asr_error="",
        )
    )
