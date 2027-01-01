"""Offline robots decisions on supplied responses and absolute paths."""

import pytest

from chai.errors import DomainError
from chai.jobs.discovery.network import PublicResponse
from chai.jobs.discovery.robots import MAX_ROBOTS_BYTES, parse_robots


def policy(text, media_type="text/plain"):
    """Read one synthetic policy for reuse across several paths."""
    result = parse_robots(PublicResponse(200, media_type, text.encode()))
    assert result is not None
    return result


@pytest.mark.parametrize("status", [404, 410])
def test_absent(status):
    """Only these statuses establish that the policy is absent."""
    assert parse_robots(PublicResponse(status, "text/html", b"missing")) is None


@pytest.mark.parametrize("status", [201, 204, 206, 301, 304, 401, 403, 429, 500, 503])
def test_unavailable(status):
    """An incomplete or failed response cannot authorize a preview."""
    with pytest.raises(DomainError) as error:
        parse_robots(PublicResponse(status, "text/plain", b"User-agent: *"))
    assert error.value.code == "robots_unavailable"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\r\n \t",
        "# comment",
        "\ufeff# policy\n\n",
        "Sitemap: https://example.org/map.xml",
        "Sitemap: https://example.org/map%20one.xml",
        "User-agent: Example2\nSitemap: https://example.org/map.xml",
        "User-agent: Example2\nCrawl_delay: 30",
        "User-agent: Example2\nDisalow: /private",
    ],
)
def test_no_rules(text):
    """Files without applicable rules remain distinguishable from absence."""
    assert policy(text, 'TEXT/PLAIN; Charset="UTF-8"').allows("/pflege")


@pytest.mark.parametrize("escape", ["%", "%2", "%zz"])
def test_sitemap_escapes(escape):
    """A truncated or malformed link cannot establish a Sitemap-only policy."""
    with pytest.raises(DomainError) as error:
        policy(f"Sitemap: https://example.org/map{escape}")
    assert error.value.code == "robots_invalid"


@pytest.mark.parametrize(
    "media_type",
    [
        "",
        "text/html",
        "text/plainer",
        "text/plain;charset=latin1",
        "text/plain;charset=utf-8;charset=utf-8",
        'text/plain; charset="utf-8',
    ],
)
def test_media_type(media_type):
    """Require the declared plain-text format and an unambiguous encoding."""
    with pytest.raises(DomainError) as error:
        policy("User-agent: *", media_type)
    assert error.value.code == "robots_invalid"


@pytest.mark.parametrize(
    "media_type", ["text/plain;charset=ISO-8859-1", 'TEXT/PLAIN; Charset="iso-8859-1"']
)
def test_ascii_policy_labeled_latin_1(media_type):
    """ASCII paths mean the same thing in UTF-8 and Latin-1."""
    rules = policy(
        "User-agent: *\nDisallow: /\nAllow: /openings/",
        media_type,
    )
    assert rules.allows("/openings/engineering")
    assert not rules.allows("/applications/")


@pytest.mark.parametrize("body", [b"User-agent: *\nDisallow: /caf\xe9", b"<html>Sign in</html>"])
def test_latin_1_label_does_not_authorize_unreadable_policy(body):
    """Reject ambiguous bytes and malformed policies under the alternate label."""
    with pytest.raises(DomainError) as error:
        parse_robots(PublicResponse(200, "text/plain;charset=iso-8859-1", body))
    assert error.value.code == "robots_invalid"


@pytest.mark.parametrize(
    "body",
    [
        b"Access denied",
        b"Challenge: verify your browser",
        b"Sitemap: invalid",
        b"Sitemap: https://?",
        b"Sitemap: https://:foo",
        b"Sitemap: https://[invalid",
        b"User-agent: *\nDisallow: /%C3",
        b"User-agent: *\nDisallow: /%00",
        b"<html>\nUser-agent: *\n</html>",
        b"Disallow: /",
        b"User-agent: ",
        b"User-agent: chai extra",
        b"Error: Authentication required\nUser-Agent: Mozilla/5.0",
        b"User-agent: Example12bot",
        b"User-agent: Example Bot\nSitemap: invalid",
        b"User-agent: Example.com\nUser-agent: Other",
        b"User-agent: Example2\nDisallow: /bad%",
        b"User-agent: Example2\nCrawl-delay: unknown",
        b"User-agent: *\nDisallow",
        b"User-agent: *\nDisallow: relative",
        b"User-agent: *\nDisallow: /two words",
        b"User-agent: *\nAllow: /two words",
        b"User-agent: *\nDisallow: /bad%",
        b"User-agent: *\nDisallow: /%xy",
        b"User-agent: *\nDisallow: /\xc3",
        b"User-agent: *\nDisallow: /\x00",
        b"User-agent: *\nDisallow: /\x7f",
        b"User-agent: *\nDisallow: /\x0b",
        b"User-agent: *\nDisallow: /\xef\xbf\xbd",
    ],
)
def test_invalid_policy_is_private(body):
    """Never include untrusted policy text in errors."""
    with pytest.raises(DomainError) as error:
        parse_robots(PublicResponse(200, "text/plain", b"# private\n" + body))
    assert error.value.code == "robots_invalid"
    assert "private" not in str(vars(error.value))


@pytest.mark.parametrize("wildcard_first", [False, True])
def test_group_selection(wildcard_first):
    """Combine exact groups, even with multiple agents, blank lines and extensions."""
    wildcard = "User-agent: *\rDisallow: /\r"
    named = (
        "User-agent: Other\r\nUser-agent: ChAi\n\n# note\n"
        "Sitemap: https://example.org/map.xml\nExtension: ignored\n"
        "\tDISALLOW\t: /pflege\t # note\n"
        "User-agent: Another\nDisallow: /lager\n"
        "User-agent: chai\nDisallow: /büro\n"
    )
    rules = policy(
        "\ufeff" + (wildcard + named if wildcard_first else named + wildcard),
        "text/plain; charset=UTF-8",
    )
    assert not rules.allows("/pflege")
    assert not rules.allows("/büro")
    assert rules.allows("/lager")


def test_wildcard_groups_merge_without_exact_product():
    """Neither a substring nor a longer token names the client."""
    rules = policy(
        "User-agent: Cha\nAllow: /\nUser-agent: chaiBot\nAllow: /\n"
        "User-agent: *\nDisallow: /care\nUser-agent: *\nDisallow: /sales"
    )
    assert not rules.allows("/care")
    assert not rules.allows("/sales")
    assert rules.allows("/work")


@pytest.mark.parametrize("agent", ["*", "chai"])
@pytest.mark.parametrize(
    ("line", "denied", "allowed"),
    [
        ("Disallow: */private/", "/private/a", "/public"),
        ("Disallow: */private/", "/a/private/b", "/private"),
        ("Disallow: *.zip$", "/a.zip", "/a.zip/b"),
        ("Disallow: *", "/public", "/robots.txt"),
        ("Sitemap: map.xml", "/hidden/a", "/public"),
        ("Sitemap: https://[invalid", "/hidden/a", "/public"),
    ],
)
def test_unusual_rules(agent, line, denied, allowed):
    """Keep readable denials even beside a broken sitemap link."""
    for first, second in [(line, "Disallow: /hidden"), ("Disallow: /hidden", line)]:
        rules = policy(f"User-agent: {agent}\n{first}\n{second}")
        assert not rules.allows("/hidden")
        assert not rules.allows(denied)
        assert rules.allows(allowed)


@pytest.mark.parametrize("agent", ["*", "chai"])
@pytest.mark.parametrize("other", ["Example12bot", "Example.com", "Example Bot", "Other"])
def test_unrelated_rules(agent, other):
    """Keep groups separate even if an unrelated path is unreadable."""
    group = f"User-agent: {agent}\nDisallow: /private\n"
    unrelated = (
        f"User-agent: {other}\nDisallow: /bad%\nAllow: /private/a\n"
        "Disallow: /public\nCrawl-delay: 2\n"
    )
    for text in (unrelated + group, group + unrelated):
        rules = policy(text)
        assert not rules.allows("/private/a")
        assert rules.allows("/public")


def test_unusual_rules_keep_exact_groups_and_wildcard_limits():
    """A broken link cannot change which groups apply."""
    wildcard = "User-agent: *\nDisallow: /public\n"
    named = "User-agent: chai\nDisallow: */private\n"
    for text in (wildcard + named, named + wildcard):
        rules = policy("Sitemap: map.xml\n" + text)
        assert not rules.allows("/private")
        assert rules.allows("/public")
        with pytest.raises(DomainError) as error:
            policy(text.replace(wildcard, wildcard + "Request-rate: 2/10\n"))
        assert error.value.code == "robots_pacing"


@pytest.mark.parametrize("agent", ["*", "ChAi"])
@pytest.mark.parametrize("path", ["index.html", "*/hidden", "/bad%", "/two words"])
def test_broken_allow_cannot_end_a_group(agent, path):
    """A broken permission cannot separate an agent from a denial or delay."""
    with pytest.raises(DomainError) as error:
        policy(
            f"User-agent: {agent}\nAllow: {path}\nUser-agent: Other\n"
            "Disallow: /googlefeed.xml\nCrawl-delay: 30"
        )
    assert error.value.code == "robots_invalid"


@pytest.mark.parametrize("agent", ["*", "ChAi"])
def test_underscored_header_starts_a_restricted_group(agent):
    """The first program's permission cannot hide a denial or a pause for the next one."""
    text = f"Useragent: ExampleBot\nAllow: /\nUser_agent: {agent}\nDisallow: /googlefeed.xml"
    rules = policy(text)
    assert not rules.allows("/googlefeed.xml")
    assert rules.allows("/jobs")
    with pytest.raises(DomainError) as error:
        policy(text + "\nCrawl_delay: 30")
    assert error.value.code == "robots_pacing"


@pytest.mark.parametrize("agent", ["*", "ChAi"])
@pytest.mark.parametrize(
    ("key", "text", "expected"),
    [
        (
            "User-agEnt",
            "User-agent: {agent}\nDisallow: *.xml$\n{key}: Other\nAllow: /feed.xml",
            False,
        ),
        ("User-agEnt", "{key}: {agent}\nDisallow: /feed.xml", False),
        ("DiS-allow", "User-agent: {agent}\n{key}: /feed.xml", False),
        ("Al-low", "Useragent: {agent}\nDisallow: /\n{key}: /feed.xml", True),
        ("Al-low", "User-agent: {agent}\n{key}: index.html", "robots_invalid"),
        ("Crawl-deLay", "User-agent: {agent}\nDisallow: */private/\n{key}: 30", "robots_pacing"),
        ("Request-rate", "User-agent: {agent}\nDisallow: */private/\n{key}: 2/10", "robots_pacing"),
        ("Site-map", "{key}: https://example.org/map.xml", True),
    ],
)
def test_directive_spellings(agent, key, text, expected):
    """Apply the same separator rules to all six directives."""
    for separator in ("", " ", "-", "_", " -_\t"):
        spelling = key.replace("-", separator)
        try:
            rules = policy(text.format(agent=agent, key=spelling))
        except DomainError as error:
            assert error.code == expected, spelling
        else:
            assert rules.allows("/feed.xml") is expected, spelling
            if expected is False:
                assert rules.allows("/jobs")


@pytest.mark.parametrize("agent", ["*", "ChAi"])
@pytest.mark.parametrize(
    "key", ["Dissallow", "Dissalow", "Disalow", "Diasllow", "Disallaw", "Di_ss-Allow"]
)
def test_misspelled_denial(agent, key):
    """Common spelling mistakes still restrict ordinary files and ones with leading stars."""
    for path in ("/private/", "*/private/"):
        rules = policy(f"User-agent: {agent}\nDisallow: {path}\n{key}: /googlefeed.xml")
        assert not rules.allows("/googlefeed.xml")
        assert rules.allows("/jobs")


@pytest.mark.parametrize("key", ["Useragent", "User_agent", "User--agent"])
def test_correcting_a_key_cannot_remove_a_restriction(key):
    """A corrected group boundary can also move a restriction to another agent."""
    text = f"Sitemap: https://example.org/map.xml\nUser-agent: *\nAllow: /jobs\n{key}: Other\n"
    assert not policy(text + "Disallow: /private").allows("/private")
    with pytest.raises(DomainError) as error:
        policy(text + "Crawl-delay: 30")
    assert error.value.code == "robots_pacing"


def test_corrected_allow_cannot_override_an_existing_denial():
    """A spelling that only the corrected reading recognizes cannot grant access alone."""
    rules = policy("User-agent: *\nDisallow: /jobs\nAl_low: /jobs")
    assert not rules.allows("/jobs")


def test_corrected_zero_delay_cannot_cancel_an_existing_limit():
    """Keep the original restriction if a typo would give chai a zero delay."""
    with pytest.raises(DomainError) as error:
        policy("User-agent: *\nCrawl-delay: 5\nUser-agent: chai\nCrawl_delay: 0")
    assert error.value.code == "robots_pacing"


@pytest.mark.parametrize("agent", ["*", "chai"])
@pytest.mark.parametrize("line", ["Disallow: /bad%", "Disallow: relative", "Disallow /jobs"])
def test_unreadable_denial_in_shared_group(agent, line):
    """A second name cannot hide a denial from either matching group."""
    for first, second in [(agent, "Example12bot"), ("Example12bot", agent)]:
        with pytest.raises(DomainError) as error:
            policy(f"User-agent: {first}\nUser-agent: {second}\n{line}")
        assert error.value.code == "robots_invalid"


@pytest.mark.parametrize("agent", ["ChAi/2", "Example, chai", "* extra", "chai.example.test"])
def test_ambiguous_agent(agent):
    """An unusual name could still address this program."""
    with pytest.raises(DomainError) as error:
        policy(f"User-agent: {agent}\nDisallow: /")
    assert error.value.code == "robots_invalid"


@pytest.mark.parametrize("empty", ["", "Disallow:\n", "Allow:\n"])
def test_empty_named_group(empty):
    """Even a final group without paths is a match for the product."""
    rules = policy("User-agent: *\nDisallow: /\nUser-agent: chai\n" + empty)
    assert rules.allows("/retail")


@pytest.mark.parametrize(
    ("pattern", "blocked", "allowed"),
    [
        ("/Jobs", "/Jobs/archive", "/jobs"),
        ("/care$", "/care", "/care/"),
        ("/care", "/care", "/home/care"),
        ("/a*b*c$", "/abc", "/abcd"),
        ("/a*aba$", "/a/ababa", "/aba"),
        ("/a*b*b$", "/abb", "/ab"),
        ("/file%2A$", "/file*", "/file-name"),
        ("/file%24", "/file$", "/file"),
        ("/file%2a", "/file%2A", "/file"),
        ("/file%23", "/file%23", "/file"),
        ("/a%2fb", "/a%2Fb", "/a/b"),
        ("/a*2F", "/a2F", "/a%2F"),
        ("/a*b$", "/aab", "/aaba"),
        ("/a$b", "/a$b", "/ab"),
        ("/a/b", "/a/b", "/a%2Fb"),
        ("/a%3Fb", "/a%3fb", "/a?b"),
        ("/%7E%62ar", "/~bar", "/~BAR"),
        ("/ツ", "/%e3%83%84", "/%25e3%2583%2584"),
        ("/b%C3%BCro", "/büro", "/buro"),
    ],
)
def test_path_matching(pattern, blocked, allowed):
    """Match literal octets and non-overlapping wildcard spans from the start."""
    rules = policy(f"User-agent: *\nDisallow: {pattern}")
    assert not rules.allows(blocked)
    assert rules.allows(allowed)


@pytest.mark.parametrize(
    ("allow", "disallow", "path", "expected"),
    [
        ("/jobs/*", "/jobs/secret/", "/jobs/secret/1", False),
        ("/jobs%2Fsecret", "/jobs", "/jobs/secret", False),
        ("/jobs/public", "/jobs", "/jobs/public/1", True),
        ("/jobs/%61", "/jobs/a", "/jobs/a", True),
        ("/a*b", "/ab*", "/ab", False),
        ("/a********b", "/ab*", "/ab", False),
        ("/*ツ", "/abc", "/abcツ", True),
        ("/*ツ", "/abcde", "/abcdeツ", False),
    ],
)
def test_specificity(allow, disallow, path, expected):
    """Use normalized rule octets, regardless of expansion and rule order."""
    for first, second in [
        (f"Allow: {allow}", f"Disallow: {disallow}"),
        (f"Disallow: {disallow}", f"Allow: {allow}"),
    ]:
        rules = policy(f"User-agent: *\n{first}\n{second}")
        assert rules.allows(path) is expected


@pytest.mark.parametrize(
    "pacing",
    [
        "Crawl-delay: 1",
        "Crawl-delay: 0.1",
        "Crawl-delay: -1",
        "Crawl-delay:",
        "Crawl-delay: NaN",
        "Crawl-delay: 0\nCrawl-delay: 1",
        "Request-rate: 2/10",
        "Request-rate: invalid",
    ],
)
def test_pacing(pacing):
    """An applicable restriction or ambiguity stops a preview in either order."""
    wildcard = f"User-agent: *\n{pacing}\n"
    named = "User-agent: chai\nAllow: /\n"
    for text in (wildcard + named, named + wildcard, named + pacing):
        with pytest.raises(DomainError) as error:
            policy(text)
        assert error.value.code == "robots_pacing"


def test_zero_delay_cannot_cancel_a_rate_limit():
    """A named zero delay says nothing about a wildcard request-rate."""
    with pytest.raises(DomainError) as error:
        policy("User-agent: *\nRequest-rate: 2/10\nUser-agent: chai\nCrawl-delay: 0")
    assert error.value.code == "robots_pacing"


def test_zero_delay_and_unrelated_pacing():
    """A plain zero is enforceable, and unrelated restrictions stay in their group."""
    rules = policy(
        "User-agent: Other\nRequest-rate: 2/10\nCrawl-delay: invalid\n"
        "User-agent: chai\nCrawl-delay: 0.00\nDisallow: /internal"
    )
    assert rules.allows("/jobs")
    assert not rules.allows("/internal")


@pytest.mark.parametrize(
    ("first", "second"),
    [("chai", "*"), ("*", "chai"), ("chai", "Other"), ("*", "Other")],
)
def test_pacing_does_not_split_path_groups(first, second):
    """Only a path directive ends the list of agents sharing those paths."""
    rules = policy(
        f"User-agent: {first}\nCrawl-delay: 0\nUser-agent: {second}\nDisallow: /care\n"
        "User-agent: Another\nDisallow: /retail"
    )
    assert not rules.allows("/care/1")
    assert rules.allows("/retail")


def test_pacing_remains_scoped_within_a_shared_path_group():
    """Only the second agent requests a rate limit, while both share the denial."""
    rules = policy(
        "User-agent: chai\nCrawl-delay: 0\nUser-agent: Other\nRequest-rate: 2/10\nDisallow: /care"
    )
    assert not rules.allows("/care/1")
    assert rules.allows("/retail")


def test_byte_limit():
    """Read the very last rule at the limit and reject any excess."""
    assert MAX_ROBOTS_BYTES == 512 * 1024
    end = "\nUser-agent: *\nDisallow: /büro"
    text = "#".ljust(MAX_ROBOTS_BYTES - len(end.encode())) + end
    assert not policy(text).allows("/büro")
    with pytest.raises(DomainError) as error:
        policy(text + "\n")
    assert error.value.code == "robots_invalid"


def test_long_delay():
    """Do not round a small positive delay down or parse huge integers."""
    for number in ("9" * 10000, "0." + "0" * 10000 + "1"):
        with pytest.raises(DomainError) as error:
            policy("User-agent: *\nCrawl-delay: " + number)
        assert error.value.code == "robots_pacing"


@pytest.mark.parametrize("start", ["/", "*"])
def test_long_wildcard_miss(start):
    """Handle repeated near matches without recursive or exponential work."""
    pattern = start + "臨**" * 30000 + "b*c$"
    rules = policy(f"User-agent: *\nDisallow: {pattern}")
    assert rules.allows("/" + "臨" * 30000 + "ac")
    assert not rules.allows("/" + "臨" * 30000 + "bc")


@pytest.mark.parametrize("start", ["/", ""])
def test_search_limit(start):
    """Decline excessive aggregate work instead of skipping a possible denial."""
    rules = policy("User-agent: *\n" + "".join(f"Disallow: {start}*{i}\n" for i in range(1500)))
    with pytest.raises(DomainError) as error:
        rules.allows("/" + "a" * 100000)
    assert error.value.code == "robots_invalid"


def test_implicit_robots_access():
    """A blanket disallow cannot hide the policy itself."""
    rules = policy("User-agent: *\nDisallow: /")
    assert rules.allows("/robots.txt")
    assert not rules.allows("/robots.txt.bak")
