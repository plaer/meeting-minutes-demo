"""纪要与条目出参、编辑入参。"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class EvidenceOut(BaseModel):
    quote: str = ""
    start: int | None = None
    end: int | None = None
    status: str = "unresolved"


class ItemOut(BaseModel):
    id: str
    type: str                       # decision / open_issue / action
    text: str
    owner: str = ""
    owner_status: str = "未提及"
    due: str = ""
    due_date: str = ""
    due_status: str = "未提及"
    due_estimated: bool = False
    done: bool = False
    note: str = ""
    evidence: EvidenceOut = Field(default_factory=EvidenceOut)


class MinutesOut(BaseModel):
    meeting_id: str
    summary: str = ""
    revision_no: int = 0
    extract_status: str = "none"
    prompt_version: str = ""
    model_name: str = ""
    warnings: list[str] = Field(default_factory=list)
    decisions: list[ItemOut] = Field(default_factory=list)
    open_issues: list[ItemOut] = Field(default_factory=list)
    action_items: list[ItemOut] = Field(default_factory=list)
    updated_at: str = ""


class ItemPatch(BaseModel):
    """人工修正。只传要改的字段；带上 `revision_no` 做乐观锁。"""

    text: str | None = Field(default=None, max_length=500)
    owner: str | None = Field(default=None, max_length=50)
    due: str | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=500)
    done: bool | None = None
    revision_no: int | None = None

    @field_validator("text", "owner", "due", "note")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return None if value is None else value.strip()


class ExtractRequest(BaseModel):
    """重新抽取的入参。`force=true` 时覆盖上一次结果并保留审计。"""

    force: bool = True


class SummaryPatch(BaseModel):
    """人工改写摘要。摘要也是模型产出，写坏了要能改，但不能改空。"""

    summary: str = Field(..., min_length=1, max_length=2000)
    revision_no: int | None = None

    @field_validator("summary")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("摘要不能为空")
        return value


class TodoPatch(BaseModel):
    """兼容旧接口：不传 done 表示取反。"""

    done: bool | None = None
    revision_no: int | None = None
