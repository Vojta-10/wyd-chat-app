from tests.helpers import LoginUser


async def test_auth_logout_happy_path(login: LoginUser) -> None:
    user = await login(username="ahojda123", email="vojta@example.com")
    client = user.client
    logout = await client.post("/v1/auth/logout")
    assert logout.status_code == 200
    me = await client.get("/v1/users/me")
    assert me.status_code == 401
