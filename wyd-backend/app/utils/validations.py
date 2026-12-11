import ipaddress
import unicodedata

from pydantic import AfterValidator, SecretStr

# U+2028 LINE SEPARATOR (Zl) and U+2029 PARAGRAPH SEPARATOR (Zp) aren't in a
# "C" category, but they break a line just like \n.
LINE_SEPARATOR_CATEGORIES = frozenset({"Zl", "Zp"})


def reject_control_chars(exempt_chars: frozenset[str] = frozenset()) -> AfterValidator:
    def _validator(value: str) -> str:
        categories = [(char, unicodedata.category(char)) for char in value]
        for char, category in categories:
            is_forbidden = (
                category.startswith("C") or category in LINE_SEPARATOR_CATEGORIES
            )
            if is_forbidden and char not in exempt_chars:
                raise ValueError("Contains invalid characters")
        return value

    return AfterValidator(_validator)


def normalize_line_breaks(value: str) -> str:
    """Turn CRLF and U+2028/U+2029 (line/paragraph separator) into LF."""
    return value.replace("\r\n", "\n").replace("\u2028", "\n").replace("\u2029", "\n")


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
