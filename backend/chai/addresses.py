"""Which web addresses chai keeps and opens: those that every reader takes for the same host.

The person looks at an address before chai opens it. A browser reads a backslash as a slash,
drops tabs and line ends, and completes a number or decodes an escape in a host. Python does
none of this, so such an address could show one host and open another.
"""

import ipaddress
import re
import unicodedata
from urllib.parse import quote, urlsplit

import idna

_LABEL = r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?"
_NAME = re.compile(rf"(?=.{{1,253}}\Z){_LABEL}(?:\.{_LABEL})*")
# A browser reads a host that ends in a number, also a hexadecimal one, as an IPv4 address.
_NUMBER = re.compile(r"(?:.*\.)?(?:[0-9]+|0x[0-9a-f]*)")
# Dots of other scripts can hide a known site's name from a check of its ending.
_OTHER_DOTS = re.compile("[\u3002\uff0e\uff61]")


def clean_address(value: str) -> str:
    """``value`` as a browser reads it: without the white space around it and without tabs
    and line ends, and with other white space escaped.

    ``is_web_address`` refuses an escape in the host.
    """
    joined = re.sub(r"[\t\n\r]", "", value.strip())
    return re.sub(r"\s", lambda found: quote(found[0]), joined)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return "%" not in host


def is_web_address(value: str) -> bool:
    """Whether ``value`` is an HTTP address without credentials whose host is unmistakable:
    a DNS name, also in letters of other alphabets, or an IP literal."""
    if any(char == "\\" or char.isspace() or unicodedata.category(char) == "Cc" for char in value):
        return False
    try:
        parsed = urlsplit(value)
        host, port = parsed.hostname or "", parsed.port
        if not host.isascii():
            if _OTHER_DOTS.search(host):
                return False
            # As HTTPX does it for the request: letters a browser would replace are refused.
            host = idna.encode(host).decode("ascii")
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or parsed.username is not None or port == 0:
        return False
    if "[" in parsed.netloc or _NUMBER.fullmatch(host):
        return _is_ip(host)
    return _NAME.fullmatch(host) is not None
