from http.cookies import SimpleCookie

from app.core.constants import ACCESS_COOKIE_NAME
from tests.helpers import LoginUser


async def test_auth_logout_happy_path(login: LoginUser) -> None:
    user = await login(username="ahojda123", email="vojta@example.com")
    client = user.client
    logout = await client.post("/v1/auth/logout")
    assert logout.status_code == 200
    me = await client.get("/v1/users/me")
    assert me.status_code == 401


async def test_auth_logout_cookie_cleared_with_same_flags(login: LoginUser) -> None:
    user = await login(username="vojta123", email="vojta123@example.com")

    response = await user.client.post("/v1/auth/logout")
    assert response.status_code == 200

    cookie = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookie.load(header)

    assert ACCESS_COOKIE_NAME in cookie
    access_cookie = cookie[ACCESS_COOKIE_NAME]
    assert access_cookie.value == ""
    assert access_cookie["max-age"] == "0"
    # a browser only replaces the cookie if the deleting Set-Cookie is itself a
    # valid __Host- cookie (Secure, Path=/, no Domain); otherwise it is ignored
    # and the old token stays
    assert access_cookie["secure"] is True
    assert access_cookie["httponly"] is True
    assert access_cookie["samesite"] == "strict"
    assert access_cookie["path"] == "/"
    assert access_cookie["domain"] == ""
