"""Fetch a bounded public document using a validated, pinned network address."""

from dataclasses import dataclass
import ipaddress
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

import certifi
import urllib3


@dataclass(frozen=True)
class Document:
    url: str
    media_type: str
    body: bytes


def destination(url):
    if (
        not isinstance(url, str)
        or len(url) > 4096
        or any(ord(c) < 32 or c == "\\" for c in url)
    ):
        raise ValueError("Invalid web address")
    parts = urlsplit(url)
    if (
        parts.scheme not in ("https", "http")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("A public HTTP or HTTPS address is required")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in (80, 443) or "%" in parts.hostname:
        raise ValueError("Unsupported web destination")
    host = parts.hostname.encode("idna").decode("ascii")
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(answer[4][0]) for answer in answers]
    for address in addresses:
        if (
            not address.is_global
            or address.is_multicast
            or address.is_reserved
            or (
                address.version == 6
                and (
                    address.ipv4_mapped
                    or address.sixtofour
                    or address.teredo
                    or address in ipaddress.ip_network("64:ff9b::/96")
                )
            )
        ):
            raise ValueError("Destination is not a public web address")
    if not addresses:
        raise ValueError("No public address found")
    return parts, host, port, str(addresses[0])


def fetch_public(url, max_bytes=2 * 1024 * 1024):
    deadline = time.monotonic() + 20
    for _ in range(5):
        parts, host, port, address = destination(url)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Web fetch timed out")
        options = dict(
            port=port,
            retries=False,
            timeout=urllib3.Timeout(connect=min(5, remaining), read=min(5, remaining)),
        )
        if parts.scheme == "https":
            # Some Windows installations lack public roots in the local store.
            # Retain system trust and verify the original hostname on the pinned connection.
            context = ssl.create_default_context()
            context.load_verify_locations(cafile=certifi.where())
            pool = urllib3.HTTPSConnectionPool(
                address,
                ssl_context=context,
                server_hostname=host,
                assert_hostname=host,
                cert_reqs="CERT_REQUIRED",
                **options,
            )
        else:
            pool = urllib3.HTTPConnectionPool(address, **options)
        try:
            path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
            response = pool.urlopen(
                "GET",
                path,
                headers={
                    "Host": parts.netloc,
                    "User-Agent": "OpenChat/1.0",
                    "Accept-Encoding": "identity",
                },
                redirect=False,
                preload_content=False,
                decode_content=False,
            )
            try:
                if response.status in (
                    301,
                    302,
                    303,
                    307,
                    308,
                ) and response.headers.get("Location"):
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status != 200:
                    raise ValueError(f"Web server returned HTTP {response.status}")
                if (
                    response.headers.get("Content-Encoding", "identity").lower()
                    != "identity"
                ):
                    raise ValueError("Unsupported web content encoding")
                data = bytearray()
                while len(data) <= max_bytes:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Web fetch timed out")
                    chunk = response.read1(
                        min(65536, max_bytes + 1 - len(data)), decode_content=False
                    )
                    if not chunk:
                        mime = (
                            response.headers.get("Content-Type", "")
                            .split(";")[0]
                            .lower()
                        )
                        return Document(url, mime, bytes(data))
                    data.extend(chunk)
                raise ValueError("Web document exceeds size limit")
            finally:
                response.close()
        finally:
            pool.close()
    raise ValueError("Too many web redirects")
