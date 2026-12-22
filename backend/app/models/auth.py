from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import normalize_allergens, normalize_city, normalize_diet


def _validate_positive_budget(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("Budget must be an integer")
    if value <= 0 or value > 100_000:
        raise ValueError("Budget must be between 1 and 100000")
    return value


def _validate_email(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Email must be a string")
    cleaned = value.strip().lower()
    if not cleaned or "@" not in cleaned or "." not in cleaned.split("@", 1)[-1]:
        raise ValueError("Invalid email format")
    return cleaned


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    email: str
    password: str = Field(min_length=8, max_length=128)
    city: str
    address: str | None = Field(default=None, max_length=300)
    diet: str
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=500)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = " ".join(v.strip().split())
        if not cleaned:
            raise ValueError("Name cannot be blank")
        return cleaned

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: str) -> str:
        return _validate_email(v)

    @field_validator("city")
    @classmethod
    def _clean_city(cls, v: str) -> str:
        return normalize_city(v)

    @field_validator("address")
    @classmethod
    def _clean_address(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = " ".join(v.strip().split())
        return cleaned or None

    @field_validator("diet")
    @classmethod
    def _clean_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v: Any) -> list[str]:
        return normalize_allergens(v)

    @field_validator("budget", mode="before")
    @classmethod
    def _clean_budget(cls, v: Any) -> int:
        return _validate_positive_budget(v)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: str) -> str:
        return _validate_email(v)


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    city: str | None = None
    address: str | None = Field(default=None, min_length=1, max_length=300)
    diet: str | None = None
    allergens: list[str] | None = None
    budget: int | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = " ".join(v.strip().split())
        if not cleaned:
            raise ValueError("Name cannot be blank")
        return cleaned

    @field_validator("city")
    @classmethod
    def _clean_city(cls, v: str | None) -> str | None:
        return None if v is None else normalize_city(v)

    @field_validator("address")
    @classmethod
    def _clean_address(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = " ".join(v.strip().split())
        if not cleaned:
            raise ValueError("Address cannot be blank")
        return cleaned

    @field_validator("diet")
    @classmethod
    def _clean_diet(cls, v: str | None) -> str | None:
        return None if v is None else normalize_diet(v)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v: Any) -> list[str] | None:
        return None if v is None else normalize_allergens(v)

    @field_validator("budget", mode="before")
    @classmethod
    def _clean_budget(cls, v: Any) -> int | None:
        return None if v is None else _validate_positive_budget(v)


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: str
    allergens: list[str] = Field(default_factory=list)
    city: str
    budget: int = Field(default=500)

    @field_validator("diet")
    @classmethod
    def _clean_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v: Any) -> list[str]:
        return normalize_allergens(v)

    @field_validator("city")
    @classmethod
    def _clean_city(cls, v: str) -> str:
        return normalize_city(v)

    @field_validator("budget", mode="before")
    @classmethod
    def _clean_budget(cls, v: Any) -> int:
        return _validate_positive_budget(v)


class EvalTokenResponse(BaseModel):
    token: str


class CreateTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=60)

    @field_validator("label")
    @classmethod
    def _clean_label(cls, v: str) -> str:
        cleaned = " ".join(v.strip().split())
        if not cleaned:
            raise ValueError("Label cannot be blank")
        return cleaned


class TokenInfo(BaseModel):
    id: str
    label: str
    kind: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None


class CreateTokenResponse(BaseModel):
    token: str
    token_info: TokenInfo


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    city: str
    address: str
    lat: float
    lng: float
    diet: str
    allergens: list[str]
    budget: int
    is_eval: bool
    created_at: datetime
    updated_at: datetime


class AuthUserResponse(BaseModel):
    user: UserResponse


class TokenListResponse(BaseModel):
    tokens: list[TokenInfo]


class OkResponse(BaseModel):
    ok: bool = True
