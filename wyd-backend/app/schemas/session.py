from datetime import datetime
from ipaddress import IPv4Address, IPv6Address
from uuid import UUID

from pydantic import BaseModel, Field, computed_field
from ua_parser import parse


class SessionPublic(BaseModel):
    session_id: UUID
    ip: IPv4Address | IPv6Address | None
    user_agent: str | None = Field(exclude=True)
    last_used: datetime
    current: bool

    @computed_field
    def device(self) -> str:
        if self.user_agent is None:
            return "Unknown device"
        ua_object = parse(self.user_agent)
        # local names so each `is not None` check narrows its own variable
        # (mypy can't narrow attributes through a combined `a and b` check)
        browser, os_info = ua_object.user_agent, ua_object.os
        if browser is not None and os_info is not None:
            return f"{browser.family} on {os_info.family}"
        if browser is not None:
            return browser.family
        if os_info is not None:
            return os_info.family
        return "Unknown device"
