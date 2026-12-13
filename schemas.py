from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


ChecklistStatus = Literal["pending", "client_sent", "received"]


class CALoginRequest(BaseModel):
    email: str = Field(default="", max_length=320)
    password: str = ""

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().casefold()


class ClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=40)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Client name must not be blank.")
        return value.strip()


class NoticeCreate(BaseModel):
    client_id: int
    notice_type: str = Field(min_length=1, max_length=100)
    period: str = Field(min_length=1, max_length=100)
    issue_summary: str = Field(min_length=1, max_length=10000)
    amount: str | None = Field(default=None, max_length=100)
    deadline: date
    client_explanation: str = Field(default="", max_length=10000)
    ca_notes: str = Field(default="", max_length=10000)
    required_documents: list[str] = Field(default_factory=list)

    @field_validator("notice_type", "period", "issue_summary")
    @classmethod
    def validate_nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("This value must not be blank.")
        return value.strip()


class NoticeUpdate(BaseModel):
    client_explanation: str | None = Field(default=None, max_length=10000)
    explanation_approved: bool | None = None
    deadline: date | None = None
    amount: str | None = Field(default=None, max_length=100)
    ca_notes: str | None = Field(default=None, max_length=10000)
    is_closed: bool | None = None


class ChecklistItemCreate(BaseModel):
    description: str = Field(min_length=1, max_length=500)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Document description must not be blank.")
        return value.strip()


class ChecklistItemUpdate(BaseModel):
    status: ChecklistStatus | None = None
    client_note: str | None = Field(default=None, max_length=500)


class PublicChecklistItemUpdate(BaseModel):
    status: Literal["client_sent"]
    client_note: str = Field(default="", max_length=500)


class ChecklistItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    notice_id: int
    description: str
    status: ChecklistStatus
    client_note: str
    updated_by: str
    updated_at: datetime


class ClientOut(BaseModel):
    id: int
    name: str
    phone: str | None
    private_link_token: str
    last_opened_at: datetime | None
    created_at: datetime


class NoticeOut(BaseModel):
    id: int
    client_id: int
    client_name: str
    notice_type: str
    period: str
    issue_summary: str
    amount: str | None
    deadline: date
    client_explanation: str
    explanation_approved: bool
    ca_notes: str
    is_closed: bool
    created_at: datetime
    days_left: int
    pending_docs: int
    total_docs: int
    unsent_docs: int
    status: str
    status_reason: str
