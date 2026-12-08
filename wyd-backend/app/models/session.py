from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv6Address
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import SESSION_ABSOLUTE_LIFETIME, SESSION_IDLE_TIMEOUT
from app.db.base import Base


class TokenSession(Base):
    __tablename__: str = "sessions"
    family_id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=func.uuidv7()
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    revoked_at: Mapped[datetime | None] = mapped_column()
    slide_timeout_deadline: Mapped[datetime] = mapped_column(
        default=(datetime.now(UTC) + SESSION_IDLE_TIMEOUT)
    )
    absolute_expiry: Mapped[datetime] = mapped_column(
        default=(datetime.now(UTC) + SESSION_ABSOLUTE_LIFETIME)
    )
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip: Mapped[IPv4Address | IPv6Address | None] = mapped_column(INET)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index(None, user_id, created_at),)
