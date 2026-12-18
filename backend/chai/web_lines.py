"""What can stand beside a line from a web search."""

from collections import Counter
from datetime import date
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from .addresses import is_web_address
from .common import visible_text


def source_url(url):
    """Ignore local names, IP addresses, hidden characters and ambiguous hosts."""
    if (
        isinstance(url, str)
        and len(url) <= 2048
        and url == visible_text(url)
        and url.isprintable()
        and is_web_address(url)
    ):
        host = urlsplit(url).hostname
        if "." in host and host[-1].isalpha() and not host.endswith((".local", ".localhost")):
            return True
    return False


class WebLine(BaseModel, extra="forbid"):
    """A sentence and the separate source that the model gives for it."""

    text: str = Field(
        description="One plain fact with the year it is from, if given. No link, site name or "
        "person's name."
    )
    url: str = Field(description="The address of a result you were given.")
    date: str | None = Field(description="When it was published, YYYY-MM-DD, or null.")

    def checked(self, urls):
        """Keep a plain sentence with an exact reported URL and a real date or none."""
        text = " ".join(visible_text(self.text).split())
        if (
            self.url not in urls
            or not source_url(self.url)
            or not 1 <= len(text) <= 240
            or not text.isprintable()
        ):
            return None
        published = self.date or None
        if published:
            try:
                day = date.fromisoformat(published)
            except ValueError:
                published = None
            else:
                if day.isoformat() != published or day > date.today():
                    published = None
        return {
            "text": text,
            "site": urlsplit(self.url).hostname.removeprefix("www."),
            "url": self.url,
            "date": published,
        }


def checked_line(line, urls):
    """Restore omitted parameters only from a single result for this host and path."""
    if line.url not in urls and source_url(line.url):
        short = urlsplit(line.url)
        matches = [
            url
            for url in urls
            if source_url(url)
            and (page := urlsplit(url)).hostname == short.hostname
            and page.path == short.path
        ]
        if len(matches) != 1:
            return None
        full = urlsplit(matches[0])
        if short._replace(query=full.query) != full or not full.query:
            return None
        if short.query and not Counter(short.query.split("&")) < Counter(full.query.split("&")):
            return None
        line = line.model_copy(update={"url": matches[0]})
    return line.checked(urls)
