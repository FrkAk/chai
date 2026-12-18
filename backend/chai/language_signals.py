"""Language tags from job checks and the person's own names and codes."""

import json
import re
import unicodedata
from pathlib import Path

# Bullets end a clause; typographic apostrophes are apostrophes. Letters that have
# no accent to strip are spelled out: "biegła", "påkrævet", "nødvendig".
_FOLD = str.maketrans(
    {"ß": "ss", "ł": "l", "ø": "o", "æ": "ae", "’": "'", "`": "'", **dict.fromkeys("•·▪◦●", "\n")}
)


def fold(text):
    """Lower case ASCII without accents: ß as ss, ø as o, bullets as line breaks; other letters go."""
    text = (text or "").lower().translate(_FOLD)
    if text.isascii():
        return text
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


# Language names (folded) in the languages read, each with its ISO 639-1 code, in
# the order en, de, fr, it, es, pt, nl, pl, Nordic, fi. Swedish, Danish and Norwegian share a column: their names
# differ by an ending at most ("engelska", "engelsk").
_NAME_TABLE = {
    "en": (
        "english",
        "englisch",
        "anglais anglaise",
        "inglese",
        "ingles inglesa",
        "ingles inglesa",
        "engels",
        "angielski angielskiego angielskim",
        "engelsk engelska",
        "englanti englantia englannin",
    ),
    "de": (
        "german",
        "deutsch schweizerdeutsch",
        "allemand allemande",
        "tedesco tedesca",
        "aleman alemana",
        "alemao alema",
        "duits",
        "niemiecki niemieckiego niemieckim",
        "tysk tyska",
        "saksa saksaa saksan",
    ),
    "fr": (
        "french",
        "franzosisch",
        "francais francaise",
        "francese",
        "frances francesa",
        "frances francesa",
        "frans",
        "francuski francuskiego francuskim",
        "fransk franska",
        "ranska ranskaa ranskan",
    ),
    "it": (
        "italian",
        "italienisch",
        "italien italienne",
        "italiano italiana",
        "italiano italiana",
        "italiano italiana",
        "italiaans",
        "wloski wloskiego wloskim",
        "italiensk italienska",
        "italiaa italian",
    ),
    "es": (
        "spanish",
        "spanisch",
        "espagnol espagnole",
        "spagnolo spagnola castellano",
        "espanol espanola castellano",
        "espanhol",
        "spaans",
        "hiszpanski hiszpanskiego hiszpanskim",
        "spansk spanska",
        "espanja espanjaa espanjan",
    ),
    "nl": (
        "dutch flemish",
        "niederlandisch hollandisch flamisch",
        "neerlandais neerlandaise",
        "olandese",
        "neerlandes holandes",
        "neerlandes holandes",
        "nederlands vlaams",
        "niderlandzki niderlandzkiego holenderski holenderskiego",
        "nederlandsk nederlandska hollandska",
        "hollanti hollantia hollannin",
    ),
    "pt": (
        "portuguese",
        "portugiesisch",
        "portugais portugaise",
        "portoghese",
        "portugues portuguesa",
        "portugues portuguesa",
        "portugees",
        "portugalski portugalskiego portugalskim",
        "portugisisk portugisiska",
        "portugali portugalia portugalin",
    ),
    "pl": (
        "polish",
        "polnisch",
        "polonais",
        "polacco",
        "polaco",
        "polones",
        "pools",
        "polski polskiego polskim",
        "polsk polska",
        "puola puolaa puolan",
    ),
    "sv": (
        "swedish",
        "schwedisch",
        "suedois",
        "svedese",
        "sueco",
        "sueco",
        "zweeds",
        "szwedzki szwedzkiego szwedzkim",
        "svensk svenska",
        "ruotsi ruotsia ruotsin",
    ),
    "da": (
        "danish",
        "danisch",
        "danois",
        "danese",
        "danes",
        "dinamarques",
        "deens",
        "dunski dunskiego dunskim",
        "dansk danska",
        "tanska tanskaa tanskan",
    ),
    "no": (
        "norwegian",
        "norwegisch",
        "norvegien norvegienne",
        "norvegese",
        "noruego",
        "noruegues",
        "noors",
        "norweski norweskiego norweskim",
        "norsk norska",
        "norja norjaa norjan",
    ),
    "fi": (
        "finnish",
        "finnisch",
        "finnois",
        "finlandese",
        "finlandes",
        "finlandes",
        "fins",
        "finski finskiego finskim",
        "finsk finska",
        "suomi suomea suomen",
    ),
    "cs": (
        "czech",
        "tschechisch",
        "tcheque",
        "ceco",
        "checo",
        "tcheco",
        "tsjechisch",
        "czeski czeskiego",
        "tjekkisk tsjekkisk tjeckiska",
        "tsekki tsekkia tsekin",
    ),
    "ru": (
        "russian",
        "russisch",
        "russe",
        "russo",
        "ruso",
        "russo",
        "russisch",
        "rosyjski rosyjskiego",
        "russisk ryska",
        "venaja venajaa venajan",
    ),
    "ja": (
        "japanese",
        "japanisch",
        "japonais",
        "giapponese",
        "japones",
        "japones",
        "japans",
        "japonski japonskiego",
        "japansk japanska",
        "japani japania japanin",
    ),
    "zh": (
        "chinese mandarin",
        "chinesisch",
        "chinois",
        "cinese",
        "chino",
        "chines mandarim",
        "chinees mandarijn",
        "chinski chinskiego",
        "kinesisk kinesiska",
        "kiina kiinaa kiinan",
    ),
    "ar": (
        "arabic",
        "arabisch",
        "arabe",
        "arabo",
        "arabe",
        "arabe",
        "arabisch",
        "arabski arabskiego",
        "arabisk arabiska",
        "arabiaa arabian",
    ),
    "tr": (
        "turkish",
        "turkisch",
        "turc",
        "turco",
        "turco",
        "turco",
        "turks",
        "turecki tureckiego",
        "tyrkisk turkiska",
        "turkki turkkia turkin",
    ),
    "ko": (
        "korean",
        "koreanisch",
        "coreen",
        "coreano",
        "coreano",
        "coreano",
        "koreaans",
        "koreanski koreanskiego",
        "koreansk koreanska",
        "koreaa korean",
    ),
}
NAMES = {
    name: code
    for code, columns in _NAME_TABLE.items()
    for names in columns
    for name in names.split()
}


def language_name(code):
    """The English name of a language, or its ISO code where we have none."""
    return _NAME_TABLE[code][0].split()[0].capitalize() if code in _NAME_TABLE else code.upper()


def spoken_line(codes):
    """The owner's line for judging, using ISO codes where we have no English name."""
    if not codes:
        return None
    return "I speak: " + ", ".join(map(language_name, codes))


def normalize_languages(values):
    """Language codes: "English" and "en" are both en."""
    result = []
    for value in values:
        key = fold(value).strip()
        code = key if len(key) == 2 else NAMES.get(key, key)
        if code not in result:
            result.append(code)
    return result


# Generated by scripts/language_codes.mjs from the same Intl data as the dashboard.
_CODES = json.loads(Path(__file__).with_name("language_codes.json").read_text(encoding="utf-8"))
_PROFILE_CODES = {value for key, value in _CODES.items() if len(key) == 2}
_TAG = re.compile(
    r"([a-z]{2,3})(?:-[a-z]{4})?(?:-(?:[a-z]{2}|[0-9]{3}))?(?:-(?:[0-9][a-z0-9]{3}|[a-z0-9]{5,8}))*"
)


def primary_language(tag):
    """Read the preferred language of a tag, ignoring script, region and variants."""
    match = _TAG.fullmatch(tag.strip().lower())
    return _CODES.get(match[1], "") if match else ""


def spoken_codes(codes):
    """Compare Profile's two-letter choices without rewriting the person's saved line."""
    return {code for tag in codes if (code := primary_language(tag))}


def written_languages(ad):
    """Distinct primary tags in the check's order, after unquoted entries were dropped."""
    return list(
        dict.fromkeys(
            code for row in ad.get("written_in") or () if (code := primary_language(row["tag"]))
        )
    )


def required_languages(ad, *, quoted=False):
    """One code per alternative in each required group, in the order of the check.

    Without group numbers the requirements can be alternatives. Never hide a job
    on the strength of several ungrouped rows.
    """
    required = [row for row in ad.get("languages", []) if row["need"] == "required"]
    if quoted and len(required) > 1 and any(row.get("choice") is None for row in required):
        return []
    groups = {}
    for index, row in enumerate(required):
        choice = row.get("choice")
        groups.setdefault(choice if choice is not None else str(index), []).append(row)

    def code(row):
        """Only explicit tags can have three letters."""
        if "tag" in row or row.get("choice") is not None:
            return primary_language(row.get("tag") or "")
        name = normalize_languages([row["language"]])[0]
        return primary_language(name) if len(name) == 2 else ""

    result = []
    for rows in groups.values():
        codes = dict.fromkeys(map(code, rows))
        if quoted and (
            not _PROFILE_CODES.issuperset(codes) or not any(row["quote"] for row in rows)
        ):
            continue
        codes.pop("", None)
        if codes:
            result.append(tuple(codes))
    return list(map(list, dict.fromkeys(result)))
