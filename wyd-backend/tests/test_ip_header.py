from collections.abc import Callable

from pytest import LogCaptureFixture, mark
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.constants import IP_HEADER_NAME
from app.models.session import TokenSession
from tests.helpers import TEST_PASSWORD, ClientFactory, LoginUser


async def test_ip_header_no_x_real_ip_header_in_prod_500_no_new_session(
    create_client: ClientFactory,
    override_settings: Callable[..., Settings],
    session: AsyncSession,
    login: LoginUser,
    caplog: LogCaptureFixture,
) -> None:
    await login(username="vojta123", email="vojta123@example.com")
    override_settings(ENVIRONMENT="prod")
    client1 = create_client(client_host="130.5.5.5")

    response = await client1.post(
        "/v1/auth/login",
        json={"password": TEST_PASSWORD, "email": "vojta123@example.com"},
        headers={"X-Forwarded-For": "150.0.0.3"},
    )
    assert response.status_code == 500
    assert response.json()["detail"] == "Something went wrong"
    assert IP_HEADER_NAME not in response.text
    assert f"{IP_HEADER_NAME} in prod came invalid, missing IP" in caplog.text

    no_session = (
        await session.scalars(select(func.count()).select_from(TokenSession))
    ).one()
    assert no_session == 1


async def test_ip_header_x_forwarded_for_alongside_x_real_ip_is_ignored(
    create_client: ClientFactory,
    override_settings: Callable[..., Settings],
    session: AsyncSession,
    login: LoginUser,
) -> None:
    await login(username="vojta123", email="vojta123@example.com")
    override_settings(ENVIRONMENT="prod")
    client1 = create_client(client_host="130.5.5.5")

    response = await client1.post(
        "/v1/auth/login",
        json={"password": TEST_PASSWORD, "email": "vojta123@example.com"},
        headers={IP_HEADER_NAME: "165.7.4.1", "X-Forwarded-For": "120.30.30.30"},
    )
    assert response.status_code == 200

    sessions = await client1.get("/v1/sessions/")
    assert len([sess for sess in sessions.json() if sess["current"] is True]) == 1
    assert sessions.status_code == 200
    assert [sess["ip"] for sess in sessions.json() if sess["current"] is True] == [
        "165.7.4.1"
    ]


# IP3 (Q1, decided 2026-12-15): in prod a present X-Real-IP that isn't a single
# host address fails closed like a missing one. Stored as NULL it would put every
# such request into one shared per-IP bucket.
@mark.parametrize(
    "real_ip",
    [
        "",
        "not-an-ip",
        "unknown",
        # a network, not an address
        "1.2.3.4/24",
        # ipaddress accepts an IPv6 zone id, INET rejects it
        "fe80::1%eth0",
        # a list, as a misbehaving proxy chain would write it
        "165.7.4.1, 120.30.30.30",
    ],
    ids=["empty", "garbage", "unknown", "cidr", "ipv6-zone-id", "list"],
)
async def test_ip_header_invalid_x_real_ip_in_prod_500_no_new_session(
    create_client: ClientFactory,
    override_settings: Callable[..., Settings],
    session: AsyncSession,
    login: LoginUser,
    real_ip: str,
) -> None:
    await login(username="vojta123", email="vojta123@example.com")
    override_settings(ENVIRONMENT="prod")
    client1 = create_client(client_host="130.5.5.5")

    response = await client1.post(
        "/v1/auth/login",
        json={"password": TEST_PASSWORD, "email": "vojta123@example.com"},
        headers={IP_HEADER_NAME: real_ip},
    )
    assert response.status_code == 500
    assert response.json()["detail"] == "Something went wrong"
    assert IP_HEADER_NAME not in response.text

    sessions_count = (
        await session.scalars(select(func.count()).select_from(TokenSession))
    ).one()
    assert sessions_count == 1


# IP5 (Q2, decided 2026-12-15): dev ignores X-Real-IP, the socket peer is the
# only true value when no proxy sits in front.
async def test_ip_header_x_real_ip_in_dev_is_ignored(
    create_client: ClientFactory,
    override_settings: Callable[..., Settings],
    login: LoginUser,
) -> None:
    override_settings(ENVIRONMENT="dev")
    await login(username="vojta123", email="vojta123@example.com")
    client1 = create_client(client_host="130.5.5.5")

    response = await client1.post(
        "/v1/auth/login",
        json={"password": TEST_PASSWORD, "email": "vojta123@example.com"},
        headers={IP_HEADER_NAME: "165.7.4.1"},
    )
    assert response.status_code == 200

    sessions = await client1.get("/v1/sessions/")
    assert sessions.status_code == 200
    current = [sess for sess in sessions.json() if sess["current"] is True]
    assert len(current) == 1
    assert current[0]["ip"] == "130.5.5.5"


# IP6: Railway's healthcheck reaches /health from inside Railway, without
# X-Real-IP, so it must never depend on the client IP.
async def test_ip_header_health_without_x_real_ip_in_prod_200(
    create_client: ClientFactory,
    override_settings: Callable[..., Settings],
) -> None:
    override_settings(ENVIRONMENT="prod")
    client = create_client()

    response = await client.get("/health")
    assert response.status_code == 200
