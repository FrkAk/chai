"""Public HTML pages on reviewed, localized company boards."""

from ...errors import DomainError


def page_reader(config, cache, save, name, allowed, incomplete):
    """Check policy, access and language before a reader parses the page."""
    from ..discovery.network import HTTP_BUDGET, MAX_FEED_BYTES, fetch_public_get
    from ..discovery.resolution import _CareersPage
    from ..discovery.robots import cached_policy

    class Page(_CareersPage):
        """Check the document language and closing markup outside embedded scripts."""

        language = ""
        closed = False

        def handle_starttag(self, tag, attrs):
            """Read the language from the HTML root, alongside access checks."""
            if tag == "html":
                self.language = (dict(attrs).get("lang") or "").lower()
            super().handle_starttag(tag, attrs)

        def handle_endtag(self, tag):
            """Detect the end of the document without trusting script text."""
            if tag == "html":
                self.closed = True
            super().handle_endtag(tag)

    language = config["board"].rsplit("/", 1)[-1]
    budget = HTTP_BUDGET.get()
    origin = "https://" + config["board"].partition("/")[0]
    rules = cached_policy(origin, cache, save, budget)

    def read(url):
        """Apply policy before every GET and stop at an access check."""
        if not allowed(config, url):
            raise incomplete()
        if rules and not rules.allows(url.removeprefix(origin)):
            raise DomainError(
                422, "robots_denied", "This site does not allow programs to read this page."
            )
        reply = fetch_public_get(url, budget=budget, maximum=MAX_FEED_BYTES)
        if reply.status in (401, 403, 407, 451) or 300 <= reply.status < 400:
            budget.stop_access(f"{name} refused public access. Chai stopped.")
        if reply.status != 200:
            raise DomainError(
                422,
                "source_http",
                f"{name} could not return this page.",
                {"http_status": reply.status},
            )
        guard = Page()
        guard.feed(reply.content.decode("utf-8", errors="replace"))
        if guard.login_title or guard.access_check:
            budget.stop_access(f"{name} refused public access. Chai stopped.")
        if not guard.closed or guard.language.replace("_", "-").partition("-")[0] != language:
            raise incomplete()
        return reply.content

    return read
