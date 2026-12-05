"""项目提案的入参 / 出参模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.models.project import ProposalKind


class ProposalModel(BaseModel):
    """模型返回的一条「拟写入」。字段宽松，非法值统一降级为 unresolved。"""

    kind: str = ProposalKind.FACT
    project: str | None = None
    category: str = "其他"
    label: str = ""
    value: str = ""
    old_value: str | None = None
    evidence_quote: str = ""
    source_item_id: str = ""
    note: str = ""

    @field_validator("kind")
    @classmethod
    def _kind(cls, value: str) -> str:
        value = (value or "").strip()
        allowed = {
            ProposalKind.FACT,
            ProposalKind.TASK,
            ProposalKind.NEW_PROJECT,
            ProposalKind.CONFLICT,
            ProposalKind.UNRESOLVED,
        }
        return value if value in allowed else ProposalKind.UNRESOLVED

    @field_validator("project", "label", "value", "old_value", "evidence_quote", "source_item_id", "note", mode="before")
    @classmethod
    def _clean(cls, value):
        if value is None:
            return None
        return str(value).strip()


class ProposalAnalysis(BaseModel):
    proposals: list[ProposalModel] = Field(default_factory=list)


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    goal: str = Field("", max_length=2000)
    scope: str = Field("", max_length=2000)


class ProposalDecision(BaseModel):
    """接受提案：允许人工改归属、改内容；归属不明时由人指定项目或就地新建。"""

    project_id: str | None = Field(None, max_length=16)
    new_project_name: str | None = Field(None, max_length=100)
    value: str | None = Field(None, max_length=2000)

    @field_validator("project_id", "new_project_name", "value", mode="before")
    @classmethod
    def _clean(cls, value):
        if value is None:
            return None
        value = str(value).strip()
        return value or None
