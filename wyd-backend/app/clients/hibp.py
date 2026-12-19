import re
from hashlib import sha1
from logging import getLogger

from httpx import AsyncClient, TimeoutException, TransportError
from pydantic import SecretStr

from app.core.constants import HIBP_RANGE_URL, HIBP_TIMEOUT_SECONDS, HIBP_USER_AGENT
from app.core.exceptions import (
    ClientConnectionError,
    CompromisedPassword,
    RequestTimeout,
)

hibp_logger = getLogger(__name__)


async def hibp_lookup(client: AsyncClient, password: SecretStr) -> None:
    hashed = sha1(password.get_secret_value().encode(), usedforsecurity=False)
    hexdigest = hashed.hexdigest()
    url = f"{HIBP_RANGE_URL}{hexdigest[:5]}"
    try:
        response = await client.get(
            url,
            timeout=HIBP_TIMEOUT_SECONDS,
            headers={
                "Add-Padding": "true",
                "User-Agent": HIBP_USER_AGENT,
            },
        )
        if not response.is_success:
            raise ClientConnectionError({"detail": "Response not succesful"})
        matches: set[str] = set()
        for row in response.text.splitlines():
            splitted = row.split(":")
            if len(splitted) != 2:
                raise ClientConnectionError(
                    {"detail": "Response line didn't have the length of 2 after split"}
                )
            key, hit = splitted
            if not re.fullmatch(r"[0-9a-fA-F]{35}", key) or not re.fullmatch(
                r"\d+", hit
            ):
                raise ClientConnectionError({"detail": "Not a valid body"})
            if hit != "0":
                matches.add(key.upper())

        if len(matches) == 0:
            raise ClientConnectionError({"detail": "Empty body"})
        if hexdigest[5:].upper() in matches:
            raise CompromisedPassword()
    except (TransportError, ClientConnectionError) as e:
        if isinstance(e, TimeoutException):
            hibp_logger.warning(msg="HIBP request timed out", exc_info=e)
            raise RequestTimeout() from e
        else:
            hibp_logger.warning(msg=f"HIBP error, {e.args[0]}", exc_info=e)
            raise ClientConnectionError() from e
