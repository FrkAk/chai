"""Read a supplied robots.txt once for the chai user agent (RFC 9309)."""

import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from ...errors import DomainError
from ..collectors.policy import ProviderDeferred, epoch
from .network import HTTP_BUDGET, PRODUCT_TOKEN, PublicResponse, fetch_public_get

LISTINGS = {"dvinci": "jobPublication/list.json", "successfactors": "googlefeed.xml"}
MAX_ROBOTS_BYTES = 512 * 1024
_ESCAPED_DELIMITERS = {ord(c): 256 + ord(c) for c in ":/?#[]@!&'()+,;="}
_DIRECTIVES = {
    "useragent": "user-agent",
    "allow": "allow",
    "disallow": "disallow",
    "crawldelay": "crawl-delay",
    "requestrate": "request-rate",
    "sitemap": "sitemap",
    "dissallow": "disallow",
    "dissalow": "disallow",
    "disalow": "disallow",
    "diasllow": "disallow",
    "disallaw": "disallow",
}


def _invalid() -> DomainError:
    """Keep response text and URLs out of preview errors."""
    return DomainError(422, "robots_invalid", "The site did not provide a readable robots.txt.")


def _literal(text: str) -> str:
    """Represent each UTF-8 octet by one character for matching and specificity.

    Escaped delimiters get a distinct character above the byte range. Thus
    %2F cannot match / or be split by a wildcard. RFC 9309 figure 6 expressly
    permits %2A and %24 to match literal * and $ after parsing the operators.
    """
    octets = text.encode().decode("latin-1")
    if "%" not in octets:
        return octets

    def unescape(match: re.Match[str]) -> str:
        """Keep malformed or partial UTF-8 from matching inside a character."""
        if match[0] == "%":
            raise _invalid()
        data = bytes.fromhex(match[0].replace("%", ""))
        try:
            decoded = data.decode()
        except UnicodeDecodeError:
            raise _invalid() from None
        if re.search(r"[\x00-\x1f\x7f-\x9f]", decoded):
            raise _invalid()
        return data.decode("latin-1").translate(_ESCAPED_DELIMITERS)

    return re.sub(r"(?:%[0-9A-Fa-f]{2})+|%", unescape, octets)


@dataclass(frozen=True)
class _Rule:
    """Literal parts separated by one or more wildcards."""

    parts: tuple[str, ...]
    anchored: bool

    def matches(self, path: str) -> bool:
        """Find successive parts once, reserving any required suffix first."""
        first = self.parts[0]
        if len(self.parts) == 1:
            return path == first if self.anchored else path.startswith(first)
        if not path.startswith(first):
            return False
        start, end = len(first), len(path)
        if self.anchored:
            suffix = self.parts[-1]
            if not path.endswith(suffix, start):
                return False
            end -= len(suffix)
            parts = self.parts[1:-1]
        else:
            parts = self.parts[1:]
        for part in parts:
            position = path.find(part, start, end)
            if position < 0:
                return False
            start = position + len(part)
        return True

    def specificity(self) -> int:
        """Count each wildcard run and the optional end anchor once."""
        return sum(map(len, self.parts)) + len(self.parts) - 1 + self.anchored


@dataclass(frozen=True)
class RobotsPolicy:
    """Rules for the product token selected from a present policy."""

    _rules: tuple[dict[_Rule, bool], ...]

    def allows(self, path: str) -> bool:
        """Check a validated same-origin absolute path, without fetching it."""
        path = _literal(path)
        if path == "/robots.txt":
            return True
        # Both readings share the same limit on wildcard searches.
        remaining = 128 * 1024 * 1024
        for rules in self._rules:
            best, allowed = 0, True
            for rule, allow in rules.items():
                if len(rule.parts) > 1:
                    remaining -= len(path)
                    if remaining < 0:
                        raise _invalid()
                if rule.matches(path):
                    size = rule.specificity()
                    # Equivalent rules were combined at parse time. A different
                    # denial of the same specificity still takes precedence.
                    if size > best or (size == best and not allow):
                        best, allowed = size, allow
            if not allowed:
                return False
        return True


@dataclass
class _Group:
    """Merge matching groups without keeping unrelated agents' rules."""

    rules: dict[_Rule, bool] = field(default_factory=dict)
    delay: bool | None = None
    rate: bool = False


def _directives(text: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Ignore extensions without confusing an unrelated response with a policy."""
    directives = []
    literal = []
    nonempty = False
    for raw in text.splitlines():
        line = raw.partition("#")[0].strip(" \t")
        if not line:
            continue
        nonempty = True
        key, colon, value = line.partition(":")
        key = key.rstrip(" \t").lower()
        value = value.lstrip(" \t")
        if not colon or "<" in value or ">" in value:
            raise _invalid()
        name = _DIRECTIVES.get(re.sub(r"[ \t_-]+", "", key))
        if name is None:
            if not re.fullmatch(r"[a-z0-9_-]+", key):
                raise _invalid()
            continue
        if name == "sitemap":
            # A link can establish a Sitemap-only file, but cannot invalidate other rules.
            try:
                url = urlsplit(value)
                if url.scheme not in ("http", "https") or not url.hostname or url.port == 0:
                    continue
            except ValueError:
                continue
            if re.search(r"\s|%(?![0-9A-Fa-f]{2})", value):
                continue
        directive = (name, value)
        directives.append(directive)
        if name == key:
            literal.append(directive)
    if nonempty and not directives:
        raise _invalid()
    return directives, literal


def _groups(directives: list[tuple[str, str]]) -> dict[_Rule, bool]:
    """Collect exact and wildcard rules, with independent pacing restrictions."""
    product = PRODUCT_TOKEN.lower()
    groups = {product: _Group(), "*": _Group()}
    paths: dict[str, _Group] = {}
    pacing: dict[str, _Group] | None = None
    has_paths = False
    has_directive = False
    named = False
    unusual_agent = has_rule = False
    for key, value in directives:
        if key == "sitemap":
            has_rule = True
            continue
        if key == "user-agent":
            token = value.lower()
            if not re.fullmatch(r"\*|[A-Za-z_-]+", value):
                unusual_agent = True
                # A versioned name or a list might still address this program.
                if product in token or not re.fullmatch(r"[a-z0-9_-][a-z0-9._,/ \t-]*", token):
                    raise _invalid()
            # Pacing records can end a pacing group but must not split
            # agents sharing Allow and Disallow rules (RFC 9309 §2.2.4).
            if has_paths:
                paths.clear()
                has_paths = False
            if pacing is None or has_directive:
                pacing = {}
                has_directive = False
            if token in groups:
                paths[token] = pacing[token] = groups[token]
                named |= token == product
            continue
        if pacing is None:
            raise _invalid()
        has_directive = True
        if key in ("allow", "disallow"):
            has_paths = True
            if not value:
                has_rule = True
                continue
            try:
                # RFC 9309 §5.1 lets '*' cover the initial slash. Only extend denials.
                starts = "/" if key == "allow" else ("/", "*")
                if not value.startswith(starts) or " " in value or "\t" in value:
                    raise _invalid()
                parts = re.split(r"\*+", value.removesuffix("$"))
                rule = _Rule(tuple(map(_literal, parts)), value.endswith("$"))
            except DomainError:
                if paths or key == "allow":
                    raise
                continue
            has_rule = True
            for group in paths.values():
                group.rules[rule] = key == "allow" or group.rules.get(rule, False)
        elif key == "crawl-delay":
            has_rule |= bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value))
            restricted = not re.fullmatch(r"0+(?:\.0+)?", value)
            for group in pacing.values():
                group.delay = group.delay or restricted
        else:
            has_rule |= bool(re.fullmatch(r"[0-9]+/[0-9]+", value))
            for group in pacing.values():
                group.rate = True

    if unusual_agent and not has_rule:
        raise _invalid()
    own, wildcard = groups[product], groups["*"]
    delay = own.delay if own.delay is not None else wildcard.delay
    if delay or own.rate or wildcard.rate:
        raise DomainError(422, "robots_pacing", "The site's request limits prevent this preview.")
    return own.rules if named else wildcard.rules


def parse_robots(response: PublicResponse) -> RobotsPolicy | None:
    """Return None only for an absent file and refuse untrustworthy policies."""
    if response.status in (404, 410):
        return None
    if response.status != 200:
        raise DomainError(502, "robots_unavailable", "The site's robots.txt is unavailable.")
    media_type = re.fullmatch(
        r'text/plain(?:[ \t]*;[ \t]*charset[ \t]*=[ \t]*("?)'
        r"(?P<charset>utf-8|iso-8859-1)\1)?",
        response.content_type.strip(" \t"),
        re.IGNORECASE | re.ASCII,
    )
    if len(response.content) > MAX_ROBOTS_BYTES or media_type is None:
        raise _invalid()
    # ASCII bytes are identical in Latin-1 and UTF-8.
    if (media_type["charset"] or "").lower() == "iso-8859-1" and not response.content.isascii():
        raise _invalid()
    try:
        text = response.content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _invalid() from None
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029\ufeff\ufffd]", text):
        raise _invalid()
    directives, literal = _directives(text)
    rules = _groups(directives)
    if len(literal) != len(directives):
        # Correcting a heading can move a denial or delay into another group.
        # Where both readings make sense, require permission from both.
        try:
            original = _groups(literal)
        except DomainError as error:
            if error.code != "robots_invalid":
                raise
        else:
            if original != rules:
                return RobotsPolicy((rules, original))
    return RobotsPolicy((rules,))


def cached_policy(base, cache, save, budget):
    """Keep parsed policy input across the batches of one collection check."""
    if time.time() >= cache.get("robots_until", 0):
        reply = fetch_public_get(base + "/robots.txt", budget=budget, maximum=MAX_ROBOTS_BYTES)
        rules = parse_robots(reply)
        cache["robots"] = reply.content.decode("utf-8") if rules else None
        cache["robots_until"] = time.time() + 3600
        if save:
            save()
        return rules
    raw = cache["robots"]
    return (
        parse_robots(PublicResponse(200, "text/plain", raw.encode())) if raw is not None else None
    )


def download_listing(source, maximum, consume):
    """Reuse a rules decision only for the same task or preview waiting at the gate."""
    filename = LISTINGS[source["kind"]]
    get = source.get("listing_get", fetch_public_get)
    budget = HTTP_BUDGET.get()
    board = source["config"]["board"]
    base = "https://" + board
    origin, _, portal = board.partition("/")
    path = "/" + portal + filename
    checkpoint = source.get("checkpoint", source.get("preview_responses", {}))
    allowed = checkpoint.pop("robots_allowed", {})
    checked = allowed.get("at", 0)
    if allowed.get("base") != base or not checked <= time.time() <= allowed["until"]:
        response = get(f"https://{origin}/robots.txt", budget=budget, maximum=MAX_ROBOTS_BYTES)
        rules = parse_robots(response)
        if rules is not None and not rules.allows(path):
            raise DomainError(
                422, "robots_denied", "This site does not allow programs to read its list of jobs."
            )
        checked = time.time()
        allowed = {}
    try:
        response = get(base + filename, budget=budget, maximum=maximum, consume=consume)
    except ProviderDeferred as error:
        if error.code == "provider_interval":
            # Give the worker a minute after the reserved pause. A second wait never renews it.
            checkpoint["robots_allowed"] = allowed or {
                "base": base,
                "at": checked,
                "until": epoch(error.next_run_at) + 60,
            }
            if source.get("on_checkpoint"):
                source["on_checkpoint"](checkpoint)
        raise
    except DomainError as error:
        if error.code == "source_redirect":
            raise DomainError(
                422, "source_redirect", "This company sends chai away from its list of jobs."
            ) from None
        raise
    if response.status != 200:
        raise DomainError(
            502 if response.status >= 500 else 422,
            "source_http",
            "Chai could not read this company's full list of jobs.",
            {"http_status": response.status},
        )
