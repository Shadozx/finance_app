from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import CategoryType
from app.schemas.validators import name_validator


class CategoryCreate(BaseModel):
    name: str
    type: CategoryType
    # An int with no upper bound, like every other id in a body: a value above int4 reaches the
    # database (TECH-47)
    parent_id: int | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return name_validator(v, "Category")


class CategoryUpdate(CategoryCreate):
    pass


class CategoryStatus(str, Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    ALL = "all"


class CategoryResponse(BaseModel):
    id: int
    name: str
    type: CategoryType
    parent_id: int | None
    user_id: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None

    model_config = ConfigDict(from_attributes=True)
