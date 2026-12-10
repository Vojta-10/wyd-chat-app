from datetime import datetime
from ipaddress import IPv4Address, IPv6Address
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import USER_AGENT_MAX_LENGTH
from app.db.base import Base


class TokenSession(Base):
    __tablename__: str = "sessions"
    family_id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=func.uuidv7()
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    revoked_at: Mapped[datetime | None] = mapped_column()
    slide_timeout_deadline: Mapped[datetime] = mapped_column()
    absolute_expiry: Mapped[datetime] = mapped_column()
    user_agent: Mapped[str | None] = mapped_column(String(USER_AGENT_MAX_LENGTH))
    ip: Mapped[IPv4Address | IPv6Address | None] = mapped_column(INET)
    last_used_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index(None, user_id, created_at),)
