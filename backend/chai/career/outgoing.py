"""What is cut out of the person's own lines before a program may read them.

Names come from the profile and from their entries. Links, email addresses and phone
numbers are also found by their shape. Text that could be a date, a salary or a product
stays.
"""

import hashlib
import json
import re
import unicodedata

from ..addresses import is_web_address
from ..common import CV_PUNCTUATION
from .employers import _LEGAL, one_line, without_legal_form
from .models import DEFAULT_PROFILE
from .records import _setting

# The entries ``k`` a program may read, or facts counted from them, without being asked for each.
# Only unchanged lines from the owner's import may go before a check. A change to verified on
# an unchecked entry means the check was withdrawn.
OUTGOING = """(k.verified=1 OR (
    (k.kind<>'experience' OR k.organization<>'')
    AND EXISTS(
        SELECT 1 FROM events e
        WHERE e.subject_type='career' AND e.subject_id=k.id
          AND e.kind='career_created' AND e.actor='owner'
          AND json_extract(e.payload,'$.imported')=1
    )
    AND NOT EXISTS(
        SELECT 1 FROM events e, json_each(e.payload,'$.fields') field
        WHERE e.subject_type='career' AND e.subject_id=k.id
          AND e.kind='career_updated'
          AND field.value IN ('kind','title','organization','dates','skills',
                              'narrative','metadata','verified')
    )
))"""
# The same for a line ``c`` of an entry: one that came with it and was not touched since.
OUTGOING_LINE = """(c.approved=1 OR (c.version=1 AND c.created_at=k.created_at
    AND NOT EXISTS(SELECT 1 FROM settings WHERE key='cv_source:'||c.id)))"""

# What a program may read only after the owner's check. Of some kinds nothing ever goes but skills.
NEEDS_CHECK = f"""(k.visibility='visible' AND NOT {OUTGOING} AND (
    k.kind IN ('experience','project','education','course','language','skill') OR k.skills<>'[]'
))"""
LINE_NEEDS_CHECK = f"""(c.visibility='visible' AND k.visibility='visible'
    AND k.kind IN ('experience','project','education','course') AND NOT {OUTGOING_LINE})"""

_HYPHEN = r"\-‐-―−"
_GAP = rf"[ ·•|()/.{_HYPHEN}]"
_DAY, _MONTH = r"(?:0?[1-9]|[12]\d|3[01])", r"(?:0?[1-9]|1[0-2])"
_YEAR = r"(?:19|20)\d\d"
_STANDARD = r"\b(?-i:VDE|DIN|EN|ISO|IEC)"
# Dates, spans of days and hours, and standards such as VDE 0105-100 stay, although a phone
# number could look like them.
_KEPT = (
    rf"(?<!\d)(?:{_YEAR}-{_MONTH}(?:-{_DAY})?"
    rf"|{_MONTH}/\d\d ?[{_HYPHEN}] ?{_MONTH}/\d\d"
    rf"|(?:{_DAY}(?:[./]{_MONTH})?[./]? ?[{_HYPHEN}] ?)?{_DAY}[./]{_MONTH}[./](?:{_YEAR}|\d\d)"
    rf"|{_DAY}[./]{_MONTH}[./]? ?[{_HYPHEN}] ?{_DAY}[./]{_MONTH}\b|{_MONTH}[./]{_YEAR}"
    rf"|[0-2]?\d[.:][0-5]\d ?[{_HYPHEN}] ?[0-2]?\d[.:][0-5]\d)(?![./]?\d)"
    r"|\b(?:course|kurs)(?:[ -]?(?:no|nr|number|nummer)\.?)?[: #]+[A-Z]*-?\d{6,12}\b"
    rf"|{_STANDARD}[ -]?\d{{1,5}}+(?:-\d-\d{{1,3}}|[-–./]\d{{1,5}})?+"
    # A spaced dash can introduce "3 Jahre". Three more digits can continue a phone number.
    rf"(?::{_YEAR}(?:-\d\d)?| ?\({_YEAR}\))?(?![ ./:{_HYPHEN}]?\d|(?:{_GAP}*+\d){{3}})"
)
_BEFORE = rf"(?:(?<![\w.,+])|(?<=[a-z]\.)|(?P<label>{_STANDARD}))"
# A number can wrap. A postcode or a date often starts the next column or line.
_NEXT = (
    rf"(?:{_YEAR} ?[{_HYPHEN}]|\d{{5}} [^\W\d_]|{_DAY}[./]{_MONTH}[./]|{_MONTH}[./]{_YEAR}|24/7\b)"
)
_MORE = rf"(?:{_GAP}|\n(?!{_NEXT}|{_YEAR}\b))*\d"
_TEL = r"(?:\b(?:tel(?:efon(?:nummer)?|ephone)?|phone|mob(?:il(?:e|nummer)?)?|handy|cell|fax)\b|☎)"
_PHONE = (
    rf"(?P<tel>{_TEL}[.: ]*)(?!{_NEXT}|\b{_YEAR} {_YEAR}\b)\d(?:{_MORE}){{6}}(?:(?! {_NEXT}){_MORE})*"
    rf"|{_BEFORE}(?:(?:\+ ?\(?\d(?:{_MORE}){{6}}"
    rf"|(?:(?<!\d )|(?=0[1-9])|(?<=\b\d{{5}} ))\(?0 ?\d(?:{_MORE}){{5}})"
    rf"(?:(?! {_NEXT}){_MORE})*"
    r"|[1-9]\d{9,14}\b"
    rf"|\(?[1-9]\d\d\)?[ \n.{_HYPHEN}]?\d{{3}}[ \n.{_HYPHEN}]\d{{4}}(?![.,]?\d)"
    rf"|[1-9]\d\d(?P<gap>[ .{_HYPHEN}])\d{{3}}(?P=gap)(?!000)\d{{3}}(?! ?(?:[.,]?\d|[€$£]|EUR|CHF|USD|GBP)))"
)
# A product like VB.net can also be followed by a slash in a list of skills.
_PAGE = (
    "de|at|ch|li|eu|org|test|info|me|dev|page|blog|name|site|online|uk|ie|fr|it|es|pt|nl|be|lu|"
    "dk|se|no|fi|pl|cz|sk|hu|ro|gr|tr|us|ca|au|nz"
)
_PRODUCT = r"(?:asp\.net|vb\.net|socket\.io|draw\.io|booking\.com|monday\.com|linux\.com)\b"
_PATH = r"(?:/[^\s,;()<>|]*|(?![\w-]))"
_HANDLE = (
    # A word after GitHub can be a skill. A colon introduces a handle only on its own.
    r"(?:\b(?:linkedin|github|gitlab|xing)(?: *: *(?=@?[\w.-]+ *(?:$|[\n,;|]))"
    r"| +(?=@|\w*(?:[^\W\d_]\d|_\w)))|/in/)@?[\w-]+(?:\.[\w-]+)*(?![\w/@-])"
    # A mistyped address is still private. Do not repair it into a new email address.
    r"|(?<![\w.+-])[\w.'’+-]{1,64}+@[\w-]+,[a-z]{2,}\b"
)
_WEB = (
    r"(?:h ?t ?t ?p ?s? ?: ?/ ?/ ?|\bw ?w ?w ?\. ?)"
    r"(?:(?:[\w./-] ){3,}[\w/-]\b|[^\s,;()<>|]+(?: ?/ ?[^\s,;()<>|]+)*)"
)
_LINK = (
    rf"{_WEB}|(?<![\w.@/-])(?:[\w-]+\.(?:[\w-]+\.)*(?-i:{_PAGE})"
    rf"|(?!{_PRODUCT})(?:[\w-]+\.)+(?:com|net|io|ai|app|co|cloud|tech)){_PATH}"
)
_WRITTEN_DOT = r"(?: ?[\[(](?:dot|punkt)[\])] ?| (?:dot|punkt) )"
_DOT = rf"(?:\.| \. ?|{_WRITTEN_DOT})"
_EMAIL = (
    # Avoid retrying every suffix of a long word. A phone number can end before "-mail@".
    r"(?:(?<![\w.+-])|(?<=\d)(?=-))"
    r"(?:(?P<spaced>\b(?:[\w.+-] ){2,63}\w)|[\w.'’+-]{1,64}+"
    r"(?:(?<=-)\n[\w.+-]{1,64})?(?:(?: dot | \. )[\w+-]{1,64}){0,3})"
    rf"(?: at (?=[\w-]+{_WRITTEN_DOT})| ?[\[(]at[\])] ?|@[ \n]?|[ \n]@(?![ \n])"
    rf"|[ \n]@[ \n](?(spaced)|(?=\w |[\w-]+(?: \.|{_WRITTEN_DOT}))))"
    rf"(?:\b(?:[\w-] ){{1,62}}\w{_DOT}\w(?: \w){{1,15}}\b|[\w-]++(?:(?<=-)[ \n][\w-]+)?(?:{_DOT}[\w-]+)+)"
)
# In what the owner writes about the search, a bare name with a dot is a company or a technology,
# as in Example.org or Node.js. An @ before it or a path, a query or a port after it tells an
# address, but not of a degree as in M.Sc/PhD.
_HOST = r"(?:[\w-]+\.)+[^\W\d_][\w-]+"
_WRITTEN = (
    rf"{_WEB}|(?<![^\s,;()<>|])[^\s,;()<>|]*(?: @|@) ?{_HOST}"
    rf"|(?<![\w-])(?<![\w-]\.)(?!(?:asp|vb)\.net/|[\w-]+\.js/"
    rf"|(?-i:[A-Z]\.[A-Z][a-z]{{0,3}}\.?/)){_HOST}"
    r"(?:/|[?#](?=[\w/=&%-])|:\d)[^\s,;()<>|]*"
)
_CONTACT, _IN_WISHES = (
    re.compile(
        rf"(?P<kept>{_KEPT})|(?P<email>{_EMAIL})|(?P<link>{link})|(?P<handle>{_HANDLE})"
        rf"|(?P<phone>{_PHONE})",
        re.IGNORECASE,
    )
    for link in (_LINK, _WRITTEN)
)
_YEARS = re.compile(
    rf"\b(?:{_MONTH}[./])?{_YEAR}(?:\s*[{_HYPHEN}]\s*(?:(?:{_MONTH}[./])?{_YEAR}|today|heute|now|present))?\b",
    re.IGNORECASE,
)
# What ties an employer to a title: a word, or a mark after which nothing else follows.
_AT = r"(?:(?<!\w)(?:at|bei|beim|chez|presso) (?:(?:the|der|dem|den) )?| ?@ ?)"
_MARK = rf"(?:[,|:] ?| [{_HYPHEN}] ?|[{_HYPHEN}] |—)"
_ENDS = rf"(?= ?(?:$|[,;|:()\[\]—]|[{_HYPHEN}] | [{_HYPHEN}]|{_YEAR}\b|(?:in|im) ))"


def has_contact(text):
    """Whether a link, an email address or a phone number stands in ``text``."""
    return any(match["kept"] is None for match in _CONTACT.finditer(text))


def private_words(conn):
    """Profile contacts, including street and postcode but leaving a city by itself."""
    profile = DEFAULT_PROFILE | _setting(conn, "profile", DEFAULT_PROFILE)["data"]
    words = [(key, one_line(profile[key])) for key in ("name", "email", "phone")]
    words.extend(("former", digest) for digest in _setting(conn, "former_names", [])["data"])
    for part in one_line(profile["location"]).split(","):
        if re.search(r"\d", part):
            words.append(("address", part.strip()))
            words.extend(("address", code) for code in re.findall(r"\b\d{5}\b", part))
    for link in profile["links"]:
        url = re.sub(r"^(?:https?://)?(?:www\.)?|/$", "", one_line(link.get("url", "")))
        words.append(("link", url))
    return [(kind, word) for kind, word in words if word]


_LETTERS = str.maketrans({"ı": "i", "ł": "l", "ø": "o", "đ": "d", "æ": "a", "œ": "o"})


def folded(text):
    """Compare both spellings in one alphabet, retaining the original word boundaries."""
    letters, positions = [], []
    for index, char in enumerate(text):
        letters_here = (
            char.lower()
            if char.isascii()
            else unicodedata.normalize("NFD", char.casefold()).translate(_LETTERS)
        )
        for letter in letters_here:
            if (
                letter == "e"
                and letters
                and letters[-1] in "aou"
                and positions[-1] == index - 1
                and text[index + 1 : index + 2].isalpha()
            ):
                continue
            if not unicodedata.combining(letter):
                letters.append(letter)
                positions.append(index)
    return "".join(letters), positions


_PARTICLES = {"von", "van", "der", "de", "zu", "dr", "prof", "m.a", "geb"}


def name_words(text):
    """Match earlier profile names without storing a second copy of the old profile."""
    for word in re.finditer(r"[^\W\d_]+", text):
        key = folded(word[0])[0]
        if len(key) > 1 and key not in _PARTICLES:
            yield word.span(), hashlib.sha256(key.encode()).hexdigest()


def _names(plain, positions, name, organization):
    """Keep a surname in an employer name, but remove a person named beside it."""
    parts, singles = [], []
    for word in re.split(rf"[\s,_{_HYPHEN}]+", name):
        key = folded(word)[0]
        if not key:
            continue
        # A PDF can put spaces even inside the ue that stands for ü.
        parts.append(_BREAK.join(re.escape(c) + ("(?: e)?" if c in "aou" else "") for c in key))
        if len(word) > 1 and word.casefold().rstrip(".") not in _PARTICLES:
            singles.append(parts[-1])
    if not parts:
        return
    gap = rf"[\s,_{_HYPHEN}]+"
    patterns = [gap.join(parts)] if len(parts) > 1 else []
    if organization and singles:
        # A pair may be reversed or omit a middle name. A title can precede just one word.
        part = "(?:" + "|".join(singles) + ")"
        initial = re.escape(folded(name)[0][0])
        patterns.append(rf"(?:{part}|herr|frau|mr\.?|mrs\.?|ms\.?|{initial}\.){gap}{part}")
    if not organization or len(parts) == 1:
        patterns.extend(rf"{part}(?!\.? {_YEAR}\b)" for part in singles)
    # The next letter gives the true end even when an e was folded into the last vowel.
    for pattern in patterns:
        for match in re.finditer(rf"(?<![^\W_]){pattern}(?![^\W_])", plain):
            yield positions[match.start()], positions[match.end()], "name"


def _own_hosts(text, private):
    """Find the bare hosts of the person's links and email, and that address written with "at"."""
    for kind, word in private:
        front, _, domain = word.rpartition("@") if kind == "email" else ("", "", word)
        host = re.match(rf"(?i:(?:https?://)?(?:www\.)?)({_HOST})", domain)
        # The name of a site that everybody uses tells nothing.
        shared = host and re.search(
            r"\b(?:github|gitlab|linkedin|xing)\.com$", host[1], re.IGNORECASE
        )
        if kind == "name" or not host or (shared and not front):
            continue
        address = rf"(?:{re.escape(front)} at ){'' if shared else '?'}" if front else ""
        own = rf"(?<![\w-])(?<![\w-]\.){address}(?:[\w-]+\.)*{re.escape(host[1])}(?![\w-]|\.\w)"
        for match in re.finditer(own, text, re.IGNORECASE):
            yield match.start(), match.end(), kind


# Match the profile before guessing where a phone stops or a postcode starts.
_BREAK = r"[\s()\[\]-]*+"
_PHONE_GAP = r"[\s·•|()\[\]/.\-]*+"


def _phones(text, word):
    """Match the known digits across columns, including German trunk and country codes."""
    digits = re.sub(r"\D", "", word)
    if not digits:
        return
    forms = {digits}
    if prefix := re.match(r"(?:(?:00)?490?|0(?!0))(?=\d{6})", digits):
        number = digits[prefix.end() :]
        forms.update(start + number for start in ("0", "49", "490", "0049", "00490"))
    choices = "|".join(_PHONE_GAP.join(form) for form in sorted(forms, key=len, reverse=True))
    for match in re.finditer(rf"(?<!\d)[(\[]?(?:\+\s*)?(?:{choices})[)\]]?(?!\d)", text):
        yield *match.span(), "phone"


def _former_names(plain, positions, former):
    """Match earlier words and fragments that may wrap in a PDF or a pasted heading."""
    # Do not keep folding every prefix of a long, letter-spaced line.
    words = list(re.finditer(r"[^\W\d_]+", plain))
    for index, first in enumerate(words):
        word = first[0]
        end = index
        while len(word) <= 200:
            if hashlib.sha256(word.encode()).hexdigest() in former:
                yield positions[first.start()], positions[words[end].end()], "name"
            end += 1
            if end == len(words):
                break
            before, after = words[end - 1], words[end]
            gap = plain[before.end() : after.start()]
            if not re.fullmatch(_BREAK, gap):
                break
            if end > index + 1 and gap.isspace() and min(len(before[0]), len(after[0])) > 1:
                break
            # A split can fall inside the ue that stands for ü.
            word += after[0]
            if "ue" in word or "ae" in word or "oe" in word:
                word = folded(word)[0]


# Where "account/project" names a project. Any other link can end in an account and hides its end.
_PROJECT = re.compile(
    r"(?:github\.com|gitlab\.com|bitbucket\.org|codeberg\.org|huggingface\.co)"
    r"/(?!(?:orgs|users|groups|sponsors)/)[\w.-]+/[\w.-]+",
    re.IGNORECASE,
)


def _profile_contacts(text, private, organization, wishes):
    """Find known contacts without changing the source offsets used by the CV reader."""
    if not private:
        return
    private = [(kind, word.translate(CV_PUNCTUATION)) for kind, word in private]
    if wishes:
        yield from _own_hosts(text, private)
    plain, positions = folded(text)
    positions.append(len(text))
    if former := {word for kind, word in private if kind == "former"}:
        yield from _former_names(plain, positions, former)
    for kind, word in private:
        if kind == "former":
            continue
        if kind == "name":
            yield from _names(plain, positions, word, organization)
            continue
        if kind == "phone":
            yield from _phones(text, word)
            continue
        if kind == "link" and "/" in word:
            handle = re.split("[?#]", word, maxsplit=1)[0].rstrip("/").rsplit("/", 1)[-1]
            if len(handle) >= 3 and not _PROJECT.fullmatch(word):
                for match in re.finditer(
                    rf"(?<!\w)@?{re.escape(handle)}(?!\w)", text, re.IGNORECASE
                ):
                    yield match.start(), match.end(), "handle"
        key = re.sub(r"[\s()\[\]-]", "", folded(word)[0])
        if not key:
            continue
        spelling = _BREAK.join(map(re.escape, key))
        if kind == "link":
            spelling = r"(?:https?://)?(?:www\.)?" + spelling
        for match in re.finditer(rf"(?<!\w){spelling}[)\]]?(?!\w)", plain):
            yield positions[match.start()], positions[match.end()], kind


# Street suffixes can stand alone. A year after a place or role is evidence.
_HOUSE = rf"(?!{_YEAR}\b)\d+[a-z]?"
_ENGLISH_STREET = r"[\w-]{1,80}\s+(?:street|road|avenue|lane)"
_STREET_ADDRESS = re.compile(
    r"\b(?:(?:(?:[\w-]{1,80}[\s-]?)?(?:stra(?:ß|ss)e|str\.)"
    rf"|[\w-]{{1,80}}(?:weg|gasse|allee|platz)|(?P<before>{_ENGLISH_STREET}))"
    rf"\s*{_HOUSE}|{_HOUSE}\s+(?P<after>{_ENGLISH_STREET}))\b"
    r"(?P<postcode>[,\s]+(?:D-)?\d{5}\b)?",
    re.IGNORECASE,
)


def _by_shape(text, organization, wishes):
    """Find contacts even before a profile exists, preserving ambiguous dates and amounts."""
    for match in (_IN_WISHES if wishes else _CONTACT).finditer(text):
        if match["kept"]:
            continue
        if (
            organization
            and match["link"]
            and match.start() == 0
            and re.fullmatch(r"(?!www\.)[\w.-]+", match[0], re.IGNORECASE)
        ):
            continue
        start = max(match.start(), match.end("label"), match.end("tel"))
        end = match.end()
        # A PDF can wrap a path after a slash or a hyphen.
        if (
            match["link"]
            and match[0].endswith(("/", "-"))
            and (tail := re.match(r"\n[\w./-]+(?=\s|$)", text[end : end + 2048]))
        ):
            end += tail.end()
        yield start, end, match.lastgroup


def contacts(text, private, *, organization=False, wishes=False):
    """Yield the union of known and inferred spans once, in source order.

    General patterns can extend a known range, never shorten one. A word inside
    an email or a phone prefix mistaken for a postcode cannot split that range.
    """
    text = text.translate(CV_PUNCTUATION)
    found = list(_profile_contacts(text, private, organization, wishes))
    for match in _STREET_ADDRESS.finditer(text):
        # A quantity and two ordinary words can describe work, as in “30 fps lane detection”.
        street = match["before"] or match["after"]
        if street and not match["postcode"] and street.islower():
            continue
        found.append((*match.span(), "address"))
    for whole in dict.fromkeys((text, text.replace("\n", " "))):
        found.extend(_by_shape(whole, organization, wishes))
    current = None
    for start, end, kind in sorted(found, key=lambda span: (span[0], -span[1])):
        # A phone can run into the house number of the next street. Mask both contacts
        # separately so the CV reader can put each back into its own field.
        if (
            current
            and current[2] == "phone"
            and kind == "address"
            and current[0] < start < current[1] < end
            and text[start : current[1]].isdecimal()
        ):
            phone = text[current[0] : start].rstrip(" \n|·•")
            current = current[0], current[0] + len(phone), "phone"
        if current and start < current[1]:
            if end > current[1]:
                current = current[0], end, current[2]
            continue
        if current:
            yield current
        current = start, end, kind
    if current:
        yield current


def _masked(text, spans):
    """Blank the complete ranges while retaining the offsets of later contacts."""
    result = list(text)
    for start, end, _ in spans:
        result[start:end] = " " * (end - start)
    return "".join(result)


def without(text, private, *, organization=False, wishes=False, paragraphs=False):
    """Remove overlapping contact ranges across the whole text, including wrapped numbers."""
    text = "\n".join(map(one_line, text.strip().splitlines())) if paragraphs else one_line(text)
    result = _masked(text, contacts(text, private, organization=organization, wishes=wishes))
    if paragraphs:
        lines = (" ".join(line.split()) for line in result.splitlines())
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return " ".join(result.split())


def message_links(text):
    """Read whole web addresses, never a hostname embedded in a path or another scheme."""
    for token in re.finditer(r"""[^\s<>"“”]+""", text):
        start, end = token.span()
        word = text[start:end].lstrip("([{'‘")
        start = end - len(word)
        word = word.rstrip(".,;:!?'’")
        for opening, closing in ("()", "[]", "{}"):
            if word.endswith(closing) and word.count(closing) > word.count(opening):
                word = word[:-1]
        if not word:
            continue
        scheme = re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", word)
        if not scheme and not re.match(_LINK, word, re.IGNORECASE):
            continue
        url = word if scheme else "https://" + word
        if is_web_address(url):
            yield start, start + len(word), url
        elif scheme and ("://" in word or word.lower().startswith("file:")):
            yield start, start + len(word), None


def chat_line(text, private, *, links=False, organization=False):
    """Check contacts across spaces before interpreting any typed address."""
    text = "\n".join(map(one_line, text.strip().splitlines()))
    spans = []
    check = text.translate(str.maketrans(",;", "  ")) if links else text
    for start, end, kind in contacts(check, private, organization=organization):
        if links:
            if start and text[start - 1] in ",;":
                spans.append((start - 1, start, "separator"))
            if kind == "link":
                continue
        # The CV reader separates a possible postcode from a phone (_NEXT).
        # The chat needs neither the postcode nor the last digits of a wrapped number.
        if kind == "phone" and (tail := re.match(r"\s+\d{5}\b", text[end:])):
            end += tail.end()
        spans.append((start, end, kind))
    text = _masked(text, spans)
    if links:
        text = _masked(text, ((a, b, "link") for a, b, url in message_links(text) if not url))
    return " ".join(text.split())


def ad_text(text, private):
    """Keep the original ad for job evidence, except for the owner's known contacts."""
    spans = _profile_contacts(text.translate(CV_PUNCTUATION), private, False, False)
    return _masked(text, spans).strip()


def preference_lines(items, private):
    """Only the words left in a preference section can go to the program."""
    lines = (without(item["text"], private, wishes=True) for item in json.loads(items))
    return list(filter(None, lines))


def job_facts(items, private):
    """The distinct lines a person can allow, identified by exactly what would go."""
    return {
        hashlib.sha256(text.encode()).hexdigest(): text for text in preference_lines(items, private)
    }


def tied_employers(organizations):
    """What finds an employer that a word or a mark ties to a title, also without its legal form."""
    names = set()
    for name in map(one_line, organizations):
        names |= {name, without_legal_form(name)}
    # The longest first, so that no part of a longer name stays.
    names = sorted(names - {""}, key=len, reverse=True)
    if not names:
        return re.compile("(?!)")
    name = rf"(?:{'|'.join(map(re.escape, names))})(?!\.?\w)(?-i:{_LEGAL})?"
    return re.compile(
        rf"{_AT}{name}|(?:(?P<open>[(\[])|{_MARK}){name}{_ENDS}|^{name} ?(?:[,|:—]|[{_HYPHEN}] )",
        re.IGNORECASE,
    )


def title_without(text, employers, private):
    """A title without years and the employers tied to it, as in "Nurse at Example Clinic"."""
    whole = one_line(text)
    text = employers.sub(lambda match: match["open"] or " ", whole)
    text = _YEARS.sub(" ", without(text, private))
    if text == whole:
        return whole
    # Brackets that lost their words, and marks beside a bracket.
    marks = rf"(?:[\s,|:]|[{_HYPHEN}]\s)*"
    text = re.sub(
        rf"([(\[]){marks}", r"\1", re.sub(rf"{marks}(?:\s[{_HYPHEN}])?([)\]])", r"\1", text)
    )
    text = re.sub(r"\(\)|\[\]", " ", text)
    return " ".join(text.split()).strip(" ,:|-‐‑‒–—−")
