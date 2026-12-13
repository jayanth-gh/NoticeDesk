import secrets
from datetime import date, datetime, timezone
from typing import Iterable

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def compute_notice_status(
    deadline: date,
    checklist_items: Iterable["ChecklistItem"],
    is_closed: bool = False,
    today: date | None = None,
) -> dict[str, int | str]:
    today = today or date.today()
    days_left = (deadline - today).days
    items = list(checklist_items)
    total_items = len(items)
    not_received_count = sum(item.status != "received" for item in items)
    unsent_count = sum(item.status == "pending" for item in items)

    if not_received_count == 0:
        documents = f"all {total_items} documents received" if total_items else "no documents required"
    else:
        documents = f"{not_received_count} of {total_items} documents pending"

    if days_left < 0:
        due_text = f"Overdue by {abs(days_left)} {'day' if abs(days_left) == 1 else 'days'}"
    elif days_left == 0:
        due_text = "Due today"
    else:
        due_text = f"Due in {days_left} {'day' if days_left == 1 else 'days'}"

    if is_closed:
        status_value = "CLOSED"
        reason = f"Closed; {documents}"
    else:
        reason = f"{due_text}, {documents}"
        if days_left < 0 or days_left <= 5 or (
            days_left <= 10 and not_received_count > total_items / 2
        ):
            status_value = "RED"
        elif days_left <= 15 or not_received_count > 0:
            status_value = "AMBER"
        else:
            status_value = "GREEN"

    return {
        "status": status_value,
        "status_reason": reason,
        "days_left": days_left,
        "pending_docs": not_received_count,
        "total_docs": total_items,
        "unsent_docs": unsent_count,
    }


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    private_link_token: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, default=lambda: secrets.token_urlsafe(24)
    )
    last_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    notices: Mapped[list["Notice"]] = relationship(
        back_populates="client", cascade="all, delete-orphan", passive_deletes=True
    )


class Notice(Base):
    __tablename__ = "notices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=False)
    notice_type: Mapped[str] = mapped_column(String(100), nullable=False)
    period: Mapped[str] = mapped_column(String(100), nullable=False)
    issue_summary: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[str | None] = mapped_column(String(100), nullable=True)
    deadline: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    client_explanation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    explanation_approved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ca_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    client: Mapped[Client] = relationship(back_populates="notices")
    checklist_items: Mapped[list["ChecklistItem"]] = relationship(
        back_populates="notice", cascade="all, delete-orphan", passive_deletes=True
    )
    activity_log: Mapped[list["ActivityLog"]] = relationship(
        back_populates="notice", cascade="all, delete-orphan", passive_deletes=True
    )


class ChecklistItem(Base):
    __tablename__ = "checklist_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    notice_id: Mapped[int] = mapped_column(ForeignKey("notices.id", ondelete="CASCADE"), index=True, nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    client_note: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    updated_by: Mapped[str] = mapped_column(String(100), default="CA", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    notice: Mapped[Notice] = relationship(back_populates="checklist_items")


class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    notice_id: Mapped[int] = mapped_column(ForeignKey("notices.id", ondelete="CASCADE"), index=True, nullable=False)
    actor: Mapped[str] = mapped_column(String(100), nullable=False)
    action: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    notice: Mapped[Notice] = relationship(back_populates="activity_log")
