from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
)

from app.schemas.user_profile import UserProfilePublicBase, UserProfileSelfBase
from app.utils.validations import reject_cs_category_chars, username_not_reserved

reserved_usernames = [
    "search",
    "settings",
    "blocked",
    "admin",
    "me",
    "support",
    "wyd",
    "wyd-support",
    "block",
]
username_constraint = Field(min_length=5, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
type Email = Annotated[EmailStr, AfterValidator(lambda em: em.lower())]
type PwdType = Annotated[SecretStr, reject_cs_category_chars()]


class UserBase(BaseModel):
    username: Annotated[
        str,
        username_constraint,
        username_not_reserved(reserved_usernames),
    ]


class UserAuthBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: PwdType = Field(max_length=128)
    email: Email = Field(max_length=254)


class UserCreate(UserBase, UserAuthBase):
    password: PwdType = Field(min_length=12, max_length=128)


class UserLogin(UserAuthBase):
    pass


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    username: str
    created_at: datetime


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    username: str
    user_profile: UserProfilePublicBase | None


class UserSelf(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: EmailStr
    created_at: datetime
    updated_at: datetime
    username: str
    user_profile: UserProfileSelfBase | None


class UserPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: Annotated[
        str | None,
        username_constraint,
        username_not_reserved(reserved_usernames),
    ] = None

    @field_validator("username", mode="before")
    @classmethod
    def reject_explicit_null(cls, v: Any) -> Any:
        if v is None:
            raise ValueError("Username must not be null")
        return v
