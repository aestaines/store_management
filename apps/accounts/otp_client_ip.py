"""Conservative transport-peer resolution for OTP throttling.

Forwarded headers are intentionally ignored. Behind a reverse proxy this
uses the proxy's address, sharing its IP quota until trusted proxy support
is explicitly configured and reviewed.
"""
import ipaddress


def resolve_client_ip(request):
    raw = request.META.get("REMOTE_ADDR")
    if not isinstance(raw, str) or "%" in raw:
        return None
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return str(address)
