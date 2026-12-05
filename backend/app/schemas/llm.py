"""模型输出的硬约束（`ExtractionResult`）。

原则：**先校验、再落库**。模型吐出来的任何东西都必须先过这里，字段缺失、
类型不对、键名写错都在这一层收敛，业务层只处理「已经合法」的数据。

同时做了两件事：
1. 键名归一：模型可能把 `action_items` 写成 `待办`、`tasks`，统一映射；
2. 证据归一：`evidence` 可能是字符串、对象或数组，统一成 `[{quote}]`。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

_ALIASES = {
    "summary": ("summary", "摘要", "会议摘要", "概述"),
    "decisions": ("decisions", "结论", "已确定结论", "确定结论", "决议"),
    "open_issues": ("open_issues", "openIssues", "待确认", "待确认议题", "待定事项", "未决事项"),
    "action_items": ("action_items", "actionItems", "行动项", "待办", "待办事项", "任务", "tasks"),
}


def _pick(data: dict[str, Any], key: str, default: Any) -> Any:
    for alias in _ALIASES.get(key, (key,)):
        if alias in data and data[alias] is not None:
            return data[alias]
    return default


class Evidence(BaseModel):
    quote: str = ""

    @field_validator("quote", mode="before")
    @classmethod
    def _coerce(cls, value: Any) -> str:
        if isinstance(value, dict):
            return str(value.get("quote") or value.get("text") or value.get("原话") or "")
        return str(value or "")


class _EvidenceMixin(BaseModel):
    evidence: list[Evidence] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalize_evidence(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        raw = data.get("evidence")
        if raw is None:
            raw = data.get("source") or data.get("quote") or data.get("依据") or data.get("原文")
        if raw is None:
            data["evidence"] = []
        elif isinstance(raw, str):
            data["evidence"] = [{"quote": raw}]
        elif isinstance(raw, dict):
            data["evidence"] = [raw]
        return data


class LLMDecision(_EvidenceMixin):
    text: str = ""

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        return str(value or "").strip()


class LLMIssue(_EvidenceMixin):
    text: str = ""

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        return str(value or "").strip()


class LLMAction(_EvidenceMixin):
    task: str = ""
    owner: str | None = None
    due: str | None = None

    @field_validator("task", mode="before")
    @classmethod
    def _task(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("owner", "due", mode="before")
    @classmethod
    def _optional_text(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if text in {"", "null", "None", "未提及", "无", "待确认", "未知", "TBD"}:
            return None
        return text

    @model_validator(mode="before")
    @classmethod
    def _normalize_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        for alias in ("内容", "事项", "任务内容", "action", "content"):
            if not data.get("task") and data.get(alias):
                data["task"] = data[alias]
                break
        for alias in ("负责人", "owner_name", "assignee", "责任人"):
            if data.get("owner") is None and data.get(alias):
                data["owner"] = data[alias]
                break
        for alias in ("截止时间", "截止日期", "deadline", "due_date", "时间"):
            if data.get("due") is None and data.get(alias):
                data["due"] = data[alias]
                break
        return data


class ExtractionResult(BaseModel):
    """一份会议原文的抽取结果。"""

    summary: str = ""
    decisions: list[LLMDecision] = Field(default_factory=list)
    open_issues: list[LLMIssue] = Field(default_factory=list)
    action_items: list[LLMAction] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalize_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = {
            "summary": _pick(data, "summary", ""),
            "decisions": _pick(data, "decisions", []) or [],
            "open_issues": _pick(data, "open_issues", []) or [],
            "action_items": _pick(data, "action_items", []) or [],
        }
        for key in ("decisions", "open_issues", "action_items"):
            value = normalized[key]
            if isinstance(value, dict):
                normalized[key] = [value]
            elif isinstance(value, str):
                normalized[key] = [{"text": value, "task": value}] if value.strip() else []
        return normalized

    def is_empty(self) -> bool:
        return not (self.summary or self.decisions or self.open_issues or self.action_items)
