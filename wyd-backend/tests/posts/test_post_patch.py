from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid7

from pytest import MonkeyPatch, mark
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.post import Post
from app.models.user import User
from app.repositories.post import patch_post
from app.schemas.post import PostPublic
from tests.helpers import LoginUser, PostType


async def test_patch_post_unknown_id(login: LoginUser) -> None:
    user = await login(username="Vojta123", email="vojta@example.com")

    patch_unknown = await user.client.patch(
        f"/v1/posts/{uuid7()}", json={"description": "ahoj 132"}
    )
    assert patch_unknown.status_code == 404


async def test_patch_description_null(post: PostType) -> None:
    created_post, user = post
    response = await user.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": None}
    )
    assert response.status_code == 422
    refetched_post = await user.client.get(f"/v1/posts/{created_post.id}")
    assert refetched_post.status_code == 200
    assert (
        refetched_post.json()["description"] == created_post.model_dump()["description"]
    )


async def test_patch_empty_body(post: PostType) -> None:
    created_post, user = post
    response = await user.client.patch(f"/v1/posts/{created_post.id}", json={})
    assert response.status_code == 200
    # nothing to write: no UPDATE, so updated_at must not move either
    assert response.json() == created_post.model_dump(mode="json")
    refetched_post = await user.client.get(f"/v1/posts/{created_post.id}")
    assert refetched_post.status_code == 200
    assert (
        refetched_post.json()["description"] == created_post.model_dump()["description"]
    )


async def test_patch_updated_at_moves_like_count_created_at_unchanged(
    post: PostType, session: AsyncSession
) -> None:
    created_post, user = post
    await session.execute(
        update(Post)
        .where(Post.id == created_post.id)
        .values(updated_at=(datetime.now(UTC) - timedelta(days=3)), like_count=1)
    )
    time_updated_post = await user.client.get(f"/v1/posts/{created_post.id}")
    assert time_updated_post.status_code == 200
    response = await user.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": "updated description"}
    )
    assert response.status_code == 200
    validated_post = PostPublic.model_validate(time_updated_post.json())
    validated_response = PostPublic.model_validate(response.json())
    assert validated_response.updated_at > validated_post.updated_at
    assert validated_response.like_count == validated_post.like_count
    assert validated_response.created_at == validated_post.created_at
    assert validated_response.description == "updated description"


@mark.parametrize(
    "attribute, value",
    [("id", str(uuid7())), ("user_id", str(uuid7())), ("like_count", 1000)],
)
async def test_patch_post_mass_assignment(
    post: PostType, attribute: str, value: str | int
) -> None:
    created_post, user = post
    response = await user.client.patch(
        f"/v1/posts/{created_post.id}",
        json={"description": "Updated Example", attribute: value},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"
    assert response.json()["detail"][0]["loc"] == ["body", attribute]


async def test_patch_post_race_post_deleted_between_ownership_check_and_flush(
    post: PostType,
    monkeypatch: MonkeyPatch,
) -> None:
    created_post, user = post
    original_flush = AsyncSession.flush

    async def delete_post_flush(
        self: AsyncSession, objects: Sequence[Any] | None = None
    ) -> None:
        connection = await self.connection()
        await connection.execute(delete(Post).where(Post.id == created_post.id))
        await original_flush(self, objects)

    monkeypatch.setattr(AsyncSession, "flush", delete_post_flush)

    response = await user.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": "Changed description"}
    )
    assert response.status_code == 404


async def test_patch_post_race_author_deactivated_before_reread(
    post: PostType, monkeypatch: MonkeyPatch
) -> None:
    created_post, user = post

    async def patch_then_deactivate_author(
        session: AsyncSession, db_post: Post, payload: dict[str, Any]
    ) -> Post | None:
        updated_post = await patch_post(session, db_post, payload)
        connection = await session.connection()
        await connection.execute(
            update(User).where(User.id == db_post.user_id).values(is_active=False)
        )
        return updated_post

    monkeypatch.setattr("app.services.posts.patch_post", patch_then_deactivate_author)

    response = await user.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": "Changed description"}
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Post not found"

    # The 404 rolled the request back: the author is active again, the edit is gone.
    refetch = await user.client.get(f"/v1/posts/{created_post.id}")
    assert refetch.status_code == 200
    assert refetch.json()["description"] == created_post.description


@mark.parametrize(
    "description_value, error_type",
    [
        ("", "string_too_short"),
        ("      ", "string_too_short"),
        ("a" * 257, "string_too_long"),
        ("ahoj\rhehe", "value_error"),
    ],
)
async def test_patch_post_invalid_description(
    post: PostType, description_value: str, error_type: str
) -> None:
    created_post, user = post
    response = await user.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": description_value}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == error_type
    assert response.json()["detail"][0]["loc"] == ["body", "description"]

    refetch = await user.client.get(f"/v1/posts/{created_post.id}")
    assert refetch.json()["description"] == created_post.description


async def test_patch_post_new_line_normalize(post: PostType) -> None:
    created_post, user = post
    response = await user.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": "ahoj\nahoj\r\nahoj"}
    )
    assert response.status_code == 200
    assert response.json()["description"] == "ahoj\nahoj\nahoj"


async def test_patch_post_unicode_line_separators_normalize(post: PostType) -> None:
    created_post, user = post
    response = await user.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": "ahoj\u2028ahoj\u2029ahoj"}
    )
    assert response.status_code == 200
    assert response.json()["description"] == "ahoj\nahoj\nahoj"


async def test_patch_post_stranger_on_inactive_authors_post_404(
    post: PostType, login: LoginUser, session: AsyncSession
) -> None:
    created_post, author = post
    stranger = await login(username="vojta123", email="vojta123@example.com")
    await session.execute(
        update(User).where(User.id == author.id).values(is_active=False)
    )

    response = await stranger.client.patch(
        f"/v1/posts/{created_post.id}", json={"description": "pwned"}
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Post not found"}
