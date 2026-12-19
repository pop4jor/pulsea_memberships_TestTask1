import re
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

PHONE_RE = re.compile(r"^\+?[0-9\s\-()]+$")

# проверяет формат и приводит номер телефона к нормальному виду
def normalize_phone(value: str) -> str:
    raw = value.strip()
    if not raw or not PHONE_RE.fullmatch(raw):
        raise ValueError("Некорректный формат номера телефона")

    digits = re.sub(r"\D", "", raw)
    if not (10 <= len(digits) <= 15):
        raise ValueError("Номер телефона должен содержать от 10 до 15 цифр")

    # Приводим российские номера (8..., 7..., +7...) к единому виду +7XXXXXXXXXX
    if len(digits) == 11 and digits[0] in ("7", "8"):
        return f"+7{digits[1:]}"
    return f"+{digits}" if raw.startswith("+") else digits


class PlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    visits_limit: int | None
    duration_days: int
    price: int


class ClientCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=1, max_length=32)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        return normalize_phone(value)


class MembershipCreate(BaseModel):
    plan_id: int = Field(..., gt=0)


class MembershipRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    plan_id: int
    plan_name: str
    start_date: date
    end_date: date
    remaining_visits: int | None
    created_at: datetime


class ClientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    phone: str
    created_at: datetime


class ClientDetailRead(ClientRead):
    active_membership: MembershipRead | None = None


class VisitCreateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    membership_id: int
    visited_at: datetime
    remaining_visits: int | None


class VisitRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    membership_id: int
    visited_at: datetime