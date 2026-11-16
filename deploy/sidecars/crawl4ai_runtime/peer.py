"""Verify the actual origin socket after the upstream public IP pinning check."""
from ipaddress import ip_address


def _address(value):
    address = ip_address(value)
    return getattr(address, "ipv4_mapped", None) or address


def verify_peer(writer, expected):
    try:
        pinned = _address(expected)
        peer = _address(writer.get_extra_info("peername")[0])
        if not pinned.is_global or not peer.is_global or peer != pinned:
            raise ValueError("unexpected peer")
    except Exception:
        writer.close()
        raise ConnectionError("public origin peer verification failed") from None


def reject_upstream_proxy(environ):
    if any(environ.get(name) for name in (
        "CRAWL4AI_UPSTREAM_PROXY", "HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy",
    )):
        raise RuntimeError("upstream proxy is incompatible with origin peer verification")
