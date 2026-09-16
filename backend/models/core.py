from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from enum import Enum
from datetime import datetime, timezone
import uuid

class RequirementStatus(str, Enum):
    DRAFT = "draft"
    REVIEW = "review"
    APPROVED = "approved"
    OBSOLETE = "obsolete"

class Requirement(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str
    source_doc_id: Optional[str] = None
    text: str
    rationale: Optional[str] = None
    status: RequirementStatus = RequirementStatus.DRAFT
    version: int = 1
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    tags: List[str] = Field(default_factory=list)

    class Config:
        from_attributes = True

class TestCase(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    requirement_ids: List[str]
    title: str
    description: str
    preconditions: Optional[str] = None
    steps: List[str]
    expected_result: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class TraceLinkType(str, Enum):
    DERIVED_FROM = "derived_from"
    VERIFIED_BY = "verified_by"
    IMPLEMENTED_IN = "implemented_in"

class TraceLink(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    source_id: str
    target_id: str
    link_type: TraceLinkType
    metadata: Dict[str, Any] = Field(default_factory=dict)
