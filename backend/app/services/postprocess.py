"""后处理：三态兜底 + 结论守卫 + 相对时间推算。

这一层是「不许脑补」的工程落点，不依赖模型自觉：

- 负责人：必须能在原文或参会名单里找到，否则降级；
- 截止时间：必须能在原文里找到表述，否则降级；相对时间只做换算并标 `estimated`；
- 结论：证据里找不到任何「拍板」类表述的，降级成待确认议题（可用
  `DECISION_GUARD=false` 关掉）。
"""

from __future__ import annotations

import re
from datetime import date

from app.core.config import settings
from app.models.minutes import FieldStatus
from app.services import text_utils

# 只有出现这些表达，才认为原文真的「拍了板」
_DECISION_PATTERN = re.compile(
    r"(就(?:这么|按|照|用|定)|定了|定下来|就这么|确定|敲定|拍板|通过|同意|"
    r"统一(?:按|用|为|成)|采用|以后(?:都|就)|从(?:这|本|下)(?:周|次|月)?起|"
    r"不再|冻结|锁定|按.{0,10}(?:来|执行|走)|决定|最终|结论是|执行|"
    # 「原来按 X，后来调整成 Y」也是拍板，别因为句式里没有「定」字就降级
    r"(?:调整|改|改定|调)(?:成|为|到)|定为|定于|更新为|移(?:到|至))"
)

# 「建议 / 可能 / 要不」这些语气出现在证据里时，反而说明不该算已定结论
_SUGGESTION_PATTERN = re.compile(r"(要不|可以考虑|考虑一下|是否|是不是|也许|或许|可能|试试|看情况|再说|待定)")

# 明确的指令 / 要求语气：这类句子是会上定下的规矩，不该被当成「随口建议」降级
_DIRECTIVE_PATTERN = re.compile(
    r"(注意|必须|务必|一律|统一|不要|别(?:把|再|写|用|直接)|禁止|要求|需要|记得|切记|只能|不得|"
    r"千万|一定|优先|不能(?:动|改|变|少|晚|超|拖|推)|不许|不准|不可|不变|不改|"
    # 「只做 A、不做 B」这类范围约定，本身就是会上定下来的事，不该被当成随口建议
    r"只(?:讨论|记录|复盘|走查|处理|保留|做)|不(?:设|定(?!说)|安排|新增)|暂不|先不|"
    # 「这两件事分开记、别混在一起」也是会上定下的组织方式
    r"分开(?:记|记录|算|看|存)|不要混|别混|"
    # 「先做简单版、先跑通流程」是范围约定，不是随口试试
    r"先(?:做|跑通|按|用|上))"
)


def has_decision_marker(evidence: str) -> bool:
    """证据片段里是否有明确的拍板表述。"""
    if not evidence:
        return False
    return bool(_DECISION_PATTERN.search(evidence)) and not _SUGGESTION_PATTERN.search(evidence)


def has_directive_marker(evidence: str) -> bool:
    """证据片段里是否有明确的要求 / 约束表述。"""
    return bool(evidence) and bool(_DIRECTIVE_PATTERN.search(evidence))


def resolve_owner(raw: str, content: str, participants: list[str]) -> tuple[str, str, str]:
    """返回 `(owner, status, note)`。

    - 原文里出现 → 明确
    - 只在参会名单里出现 → 保留人名，标待确认
    - 都找不到 → 清空，标未提及（这是防脑补最关键的一步）
    """
    owner = (raw or "").strip()
    if not owner:
        return "", FieldStatus.ABSENT, ""

    norm_content, _ = text_utils.normalize_with_map(content)
    norm_owner = text_utils.normalize(owner)
    if norm_owner and norm_owner in norm_content:
        return owner, FieldStatus.CONFIRMED, ""

    for person in participants:
        norm_person = text_utils.normalize(person)
        if norm_person and norm_person == norm_owner:
            return owner, FieldStatus.PENDING, "仅出现在参会名单，原文未明确指派"

    return "", FieldStatus.PENDING, f"原文未出现「{owner}」，已清空并按待确认处理"


def resolve_due(
    raw: str, content: str, meeting_date: date
) -> tuple[str, str, str, bool, str]:
    """返回 `(due, due_date, status, estimated, note)`。

    `due` 保留原文表述，`due_date` 是推算出的 ISO 日期；两者不同时以原文为准。
    """
    due = (raw or "").strip()
    if not due:
        return "", "", FieldStatus.ABSENT, False, ""

    norm_content, _ = text_utils.normalize_with_map(content)
    norm_due = text_utils.normalize(due)
    matched = bool(norm_due) and norm_due in norm_content

    parsed = text_utils.parse_due(due, meeting_date)

    # 「一会儿」「回头」「尽快」能定位到原文，但没有具体日期，只能算待确认
    if matched and text_utils.is_vague_time(due) and not parsed:
        return (
            due,
            "",
            FieldStatus.PENDING,
            False,
            "原文为模糊时间表述，没有具体日期，需人工确认",
        )

    if matched and parsed:
        return due, parsed.iso_date, FieldStatus.CONFIRMED, parsed.estimated, ""
    if matched:
        return due, "", FieldStatus.CONFIRMED, False, ""

    if parsed:
        return (
            due,
            parsed.iso_date,
            FieldStatus.PENDING,
            True,
            "时间为模型推算，原文未见一致表述，需人工确认",
        )

    return "", "", FieldStatus.ABSENT, False, "原文未给出截止时间"


def should_downgrade_decision(evidence: str) -> bool:
    """结论守卫：返回 True 表示应降级到待确认议题。

    判定顺序（都要求证据本身能在原文里找到，由 trace 层负责）：
    1. 没有证据 → 降级（无依据的结论一律不认）；
    2. 有建议语气、又没有拍板语气 → 降级（「要不要考虑…」不能当结论）；
    3. 有明确的指令 / 约束语气（注意、必须、一律…）→ 保留为结论；
    4. 有拍板语气 → 保留；
    5. 其余（既没拍板也没指令语气）→ 降级，交给人工决定。
    """
    if not settings.decision_guard:
        return False
    if not evidence:
        return True
    if _SUGGESTION_PATTERN.search(evidence) and not _DECISION_PATTERN.search(evidence):
        return True
    if has_decision_marker(evidence) or has_directive_marker(evidence):
        return False
    return True
