import pytest

from app.schemas.post import PostPublic
from tests.helpers import LoginUser, PostFactory, PostType, UserResponse


@pytest.fixture(name="post")
async def create_post_fixture(login: LoginUser) -> PostType:
    user = await login(username="Vojta", email="vojta@example.com")

    created_post = await user.client.post(
        "/v1/posts/", json={"description": "Example post"}
    )
    assert created_post.status_code == 201
    post = created_post.json()
    return PostPublic.model_validate(post), user


@pytest.fixture(name="create_post")
async def create_post_factory() -> PostFactory:
    post_count = 0

    async def _create_post(user: UserResponse) -> PostPublic:
        nonlocal post_count
        created_post = await user.client.post(
            "/v1/posts/", json={"description": f"Example post {post_count}"}
        )
        post_count += 1
        assert created_post.status_code == 201
        post = created_post.json()
        return PostPublic.model_validate(post)

    return _create_post
