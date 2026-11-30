from tests.helpers import ClientFactory, PostType


async def test_post_feed_logged_out_every_is_liked_false(
    create_client: ClientFactory, post: PostType
) -> None:
    client = create_client()
    created_post, owner = post
    _, _ = post
    like = await owner.client.put(f"/v1/posts/{created_post.id}/like")
    assert like.status_code == 200
    assert like.json()["is_liked"] is True
    response = await client.get("/v1/posts/")
    assert response.status_code == 200

    for post_ in response.json()["posts"]:
        assert post_["is_liked"] is False
