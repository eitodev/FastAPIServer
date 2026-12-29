"""Resolve the real client IP without trusting spoofed forwarding headers.

``X-Forwarded-For`` is only honoured when the immediate peer is listed in
``TRUSTED_PROXY_IPS`` (comma-separated IPs or CIDR ranges, e.g. the reverse
proxy container's address/subnet in the public deployment). Direct clients
cannot spoof their IP for rate limiting or audit logs by sending the header.
"""

import ipaddress

from fastapi import Request

from app.config import settings


def _trusted_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    networks = []
    for entry in settings.trusted_proxy_ips.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    return networks


def _is_trusted(address: str, networks) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(parsed in network for network in networks)


def get_client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    networks = _trusted_networks()
    if not networks or not _is_trusted(peer, networks):
        return peer
    forwarded = request.headers.get("x-forwarded-for", "")
    chain = [part.strip() for part in forwarded.split(",") if part.strip()]
    # Walk from the closest hop outwards, skipping trusted proxies; the
    # first untrusted address is the client the outermost trusted proxy saw.
    for address in reversed(chain):
        try:
            ipaddress.ip_address(address)
        except ValueError:
            return peer
        if not _is_trusted(address, networks):
            return address
    return chain[0] if chain else peer
