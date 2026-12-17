from logging import Logger

from fastapi import Request

from app.core.config import Settings
from app.core.constants import IP_HEADER_NAME
from app.core.exceptions import GenericServerError
from app.utils.validations import parse_ip_address


def get_valid_client_ip(
    request: Request, settings: Settings, logger: Logger
) -> str | None:
    if settings.ENVIRONMENT == "prod":
        ip = request.headers.get(IP_HEADER_NAME)
        if not ip or parse_ip_address(ip) is None:
            logger.error(msg=f"{IP_HEADER_NAME} in prod came invalid, missing IP")
            raise GenericServerError()
        return parse_ip_address(ip)
    else:
        if request.client is None:
            return None
        else:
            ip = request.client.host
        return parse_ip_address(ip)
