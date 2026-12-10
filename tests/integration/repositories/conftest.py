from datetime import UTC, datetime

import pytest

from app.models import Category
from app.repositories import CategoryRepository


@pytest.fixture
async def subcategory(category_repository: CategoryRepository, category: Category):
    return await category_repository.add(
        Category(
            type=category.type,
            name="Subcategory",
            user_id=category.user_id,
            parent_id=category.id,
        )
    )


@pytest.fixture
async def archived_subcategory(category_repository: CategoryRepository, category: Category):
    return await category_repository.add(
        Category(
            type=category.type,
            name="Archived subcategory",
            user_id=category.user_id,
            parent_id=category.id,
            archived_at=datetime(2020, 1, 1, tzinfo=UTC),
        )
    )
