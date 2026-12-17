from ipaddress import IPv6Address, ip_address, ip_network


def email_identifier(email: str) -> str:
    return email.strip().lower()


def ip_identifier(ip: str | None) -> str:
    if ip is None:
        return "unknown-ip"
    address = ip_address(ip)
    if isinstance(address, IPv6Address):
        # An IPv4 client written as IPv6: its /64 would be "::", shared by all of them.
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        # One connection gets a whole /64, so the client can't rotate within it.
        return str(ip_network(f"{address}/64", strict=False).network_address)
    return str(address)


# The order is part of the key: the login limit and the clear after a successful
# login must build it here, or they work on two different counters.
def email_ip_identifiers(email: str, ip: str | None) -> tuple[str, str]:
    return email_identifier(email), ip_identifier(ip)
