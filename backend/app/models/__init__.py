"""ORM 汇总导出。

`create_all()` 依赖这里的 import：漏一个模型就会漏一张表，所以统一在此登记。
"""

from app.models.audio import AudioAsset, TranscriptStatus
from app.models.logs import AuditLog, LLMCallLog
from app.models.meeting import Meeting, MeetingDocument, MeetingSegment
from app.models.minutes import FieldStatus, ItemType, Minutes, MinutesItem, TraceStatus
from app.models.project import (
    FactStatus,
    Project,
    ProjectChange,
    ProjectFact,
    ProjectMeeting,
    ProjectProposal,
    ProjectTask,
    ProposalKind,
    ProposalStatus,
)

__all__ = [
    "Meeting",
    "MeetingDocument",
    "MeetingSegment",
    "Minutes",
    "MinutesItem",
    "ItemType",
    "FieldStatus",
    "TraceStatus",
    "LLMCallLog",
    "AuditLog",
    "AudioAsset",
    "TranscriptStatus",
    "Project",
    "ProjectFact",
    "ProjectTask",
    "ProjectChange",
    "ProjectMeeting",
    "ProjectProposal",
    "ProposalKind",
    "ProposalStatus",
    "FactStatus",
]
