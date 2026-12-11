import ipaddress
import unicodedata

from pydantic import AfterValidator, SecretStr


def reject_control_chars(exempt_chars: frozenset[str] = frozenset()) -> AfterValidator:
    def _validator(value: str) -> str:
        categories = [(char, unicodedata.category(char)) for char in value]
        for char, category in categories:
            if category.startswith("C") and char not in exempt_chars:
                raise ValueError("Contains invalid characters")
        return value

    return AfterValidator(_validator)


def reject_cs_category_chars() -> AfterValidator:
    def _validator(value: SecretStr) -> SecretStr:
        categories = [(unicodedata.category(char)) for char in value.get_secret_value()]
        for category in categories:
            if category.startswith("Cs"):
                raise ValueError("Contains invalid characters")
        return value

    return AfterValidator(_validator)


def username_not_reserved(reserved_names: list[str]) -> AfterValidator:
    def _validator(username: str) -> str:
        if username.lower() in reserved_names:
            raise ValueError("Reserved username")
        return username

    return AfterValidator(_validator)


def parse_ip_address(host: str) -> str | None:
    try:
        valid_ip = ipaddress.ip_address(host)
        if (
            isinstance(valid_ip, ipaddress.IPv6Address)
            and valid_ip.scope_id is not None
        ):
            raise ValueError
        return str(valid_ip)

    except ValueError:
        return None
