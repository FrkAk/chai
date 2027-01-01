"""The source filters every collector applies to a posting."""

import re
from collections import Counter
from functools import cache, lru_cache

from ..common import search_fold, visible_text
from . import places
from .duplicate_signals import (
    _DOTTED,
    _PLACE_SPLIT,
    _REMOTE,
    CITY_COUNTRY,
    COUNTRY_CODES,
    EXONYMS,
    _fold,
    _vocabulary,
    location_parts,
    place_name,
    words,
)

# A site can put any text into the short fields of an ad, such as its job type.
FIELD_CHARS = 100
# A list of countries can name every country.
_COUNTRIES = 250
_COUNTRY_CHARS = 50
# Cities in Germany with about 100,000 people or more, and Passau, where a reviewed employer hires.
CITIES = [
    city
    for cities in (
        "Aachen|Augsburg|Bergisch Gladbach|Berlin|Bielefeld|Bochum|Bonn|Bottrop|Braunschweig",
        "Bremen|Bremerhaven|Chemnitz|Cologne|Cottbus|Darmstadt|Dortmund|Dresden|Duisburg",
        "Düsseldorf|Erfurt|Erlangen|Essen|Frankfurt|Frankfurt (Oder)|Freiburg|Fürth|Gelsenkirchen|Göttingen",
        "Gütersloh|Hagen|Halle|Hamburg|Hamm|Hanau|Hanover|Heidelberg|Heilbronn|Herne",
        "Hildesheim|Ingolstadt|Jena|Kaiserslautern|Karlsruhe|Kassel|Kiel|Koblenz|Krefeld",
        "Leipzig|Leverkusen|Lübeck|Ludwigshafen|Magdeburg|Mainz|Mannheim|Moers",
        "Mönchengladbach|Mülheim|Munich|Münster|Neuss|Nuremberg|Oberhausen|Offenbach",
        "Oldenburg|Osnabrück|Paderborn|Passau|Pforzheim|Potsdam|Recklinghausen|Regensburg",
        "Remscheid|Reutlingen|Rostock|Saarbrücken|Salzgitter|Siegen|Solingen|Stuttgart|Trier",
        "Ulm|Wiesbaden|Wolfsburg|Wuppertal|Würzburg",
    )
    for city in cities.split("|")
]
_STATES = {
    "BB": "Brandenburg|BB",
    "BW": "Baden-Württemberg|BW|BaWü",
    "BY": "Bayern|Bavaria|BY",
    "HE": "Hessen|Hesse|HE",
    "MV": "Mecklenburg|Mecklenburg-Vorpommern|MV",
    "NI": "Niedersachsen|Lower Saxony|NI",
    "NW": "Nordrhein-Westfalen|North Rhine-Westphalia|NRW|NW",
    "RP": "Rheinland-Pfalz|Rhineland-Palatinate|RP",
    "SH": "Schleswig-Holstein|SH",
    "SL": "Saarland|SL",
    "SN": "Sachsen|Saxony|SN",
    "ST": "Sachsen-Anhalt|Saxony-Anhalt|ST",
    "TH": "Thüringen|Thuringia|TH",
}
# The towns around twelve large cities: those that border the city, and those where its S-Bahn,
# U-Bahn or tram stops in a district (Kreis) that borders the city. Munich counts together with
# Landkreis München, which lies around it. Large cities count like any other town. So do parts of
# a town that ads name, such as Martinsried, and Adlershof in Berlin. Stelle near Hamburg, Walldorf
# near Frankfurt and Freiberg near Stuttgart are missing: ads mean a job, SAP or Saxony by them. So
# are S-Bahn stops whose name many villages share: Arnbach, Aufhausen, Bachern, Buchenau, Ebenhausen,
# Furth, Grub, Malching and Steinebach near Munich, Schönfließ near Berlin.
# Of towns that share their name, `elsewhere` has the words that follow the name of the others.
_AROUND_CITIES = {
    "Munich": {
        "states": "BY",
        "postcodes": "80|81|82|83|85",
        "elsewhere": "Alz|Vils|Baden|Kärnten|Mühldorf|Westerham|Teck|Neckar|Ries|Schwaben|Weinstraße|"
        "Niederbayern|Landshut|Straubing|Unterfranken|Solothurn|Tirol",
        "towns": "Altenerding|Altomünster|Argelsried|Aschheim|Aying|Baierbrunn|Baldham|"
        "Bergkirchen|Brunnthal|Buchenhain|Dachau|Deisenhofen|Dornach|Dürrnhaar|Ebersberg|Eching|"
        "Eglharting|Eichenau|Erding|Erdweg|Esterhofen|Esting|Fasanenpark|Feldafing|Feldkirchen|"
        "Freising|Fürstenfeldbruck|Garching|Gauting|Geisenbrunn|Germering|Gernlinden|Gilching|"
        "Gräfelfing|Grafing|Grafrath|Grasbrunn|Gröbenzell|Gronsdorf|Großhelfendorf|Großhesselohe|"
        "Grünwald|Haar|Hallbergmoos|Harthaus|Hebertshausen|Heimstetten|Herrsching|Hochbrück|"
        "Hohenbrunn|Höhenkirchen|Hohenschäftlarn|Höllriegelskreuth|Holzkirchen|Icking|Ismaning|"
        "Karlsfeld|Keferloh|Kirchheim|Kirchseeon|Kleinberghofen|Krailling|Lochham|Lohhof|Maisach|"
        "Mammendorf|Markt Indersdorf|Markt Schwaben|Martinsried|Neubiberg|Neufahrn|Neugilching|"
        "Neuried|Niederroth|Oberding|Oberhaching|Oberpfaffenhofen|Oberschleißheim|Olching|"
        "Ottenhofen|Otterfing|Ottobrunn|Parsdorf|Peiß|Petershausen|Planegg|Pöcking|Poing|"
        "Possenhofen|Puchheim|Pullach|Pulling|Putzbrunn|Riemerling|Röhrmoos|Sauerlach|Schäftlarn|"
        "Schöngeising|Schwabhausen|Seefeld|Siegertsbrunn|Starnberg|Stockdorf|Straßlach|"
        "Taufkirchen|Türkenfeld|Tutzing|Unterföhring|Unterhaching|Unterpfaffenhofen|"
        "Unterschleißheim|Vaterstetten|Vierkirchen|Weßling|Wolfratshausen|Wörthsee|Zorneding",
    },
    "Berlin": {
        "states": "BB",
        "postcodes": "10|12|13|14|15|16",
        "elsewhere": "Chiemsee|Schwarzwald|Weser|Altmark|Bungsberg",
        "towns": "Adlershof|Ahrensfelde|Babelsberg|Bergfelde|Bernau|Birkenstein|Birkenwerder|"
        "Blankenfelde|Borgsdorf|Dahlewitz|Dallgow|Eichwalde|Erkner|Falkensee|Fredersdorf|"
        "Glienicke|Golm|Gosen|Griebnitzsee|Großbeeren|Hennigsdorf|Hohen Neuendorf|Hönow|"
        "Hoppegarten|Kleinmachnow|Königs Wusterhausen|Lehnitz|Mahlow|Mühlenbeck|Mühlenbecker Land|"
        "Neuenhagen|Oranienburg|Panketal|Petershagen|Potsdam|Röntgental|Rüdersdorf|Schönefeld|"
        "Schöneiche|Schönerlinde|Schönwalde|Schulzendorf|Stahnsdorf|Strausberg|Teltow|Wandlitz|"
        "Waßmannsdorf|Wildau|Woltersdorf|Zepernick|Zeuthen",
    },
    "Hamburg": {
        "states": "NI|SH",
        "postcodes": "20|21|22|25",
        "elsewhere": "Aller",
        "towns": "Ahrensburg|Ammersbek|Appen|Aumühle|Barsbüttel|Bönningstedt|Börnsen|Buxtehude|"
        "Drage|Ellerbek|Escheburg|Geesthacht|Glinde|Großhansdorf|Halstenbek|Horneburg|Jersbek|"
        "Jork|Neu Wulmstorf|Norderstedt|Oststeinbek|Pinneberg|Reinbek|Rellingen|Rosengarten|"
        "Schenefeld|Seevetal|Stade|Stapelfeld|Tangstedt|Wedel|Wentorf|Winsen|Wohltorf",
    },
    "Cologne": {
        "states": "NW",
        "postcodes": "40|41|50|51|53",
        "elsewhere": "Eifel|Pfalz|Schwaben",
        "towns": "Alfter|Bergisch Gladbach|Bornheim|Brühl|Dormagen|Eitorf|Frechen|Hennef|Hürth|"
        "Kerpen|Langenfeld|Leverkusen|Monheim|Niederkassel|Pulheim|Rösrath|Siegburg|Troisdorf|"
        "Wesseling|Windeck",
    },
    "Frankfurt": {
        "states": "HE",
        "postcodes": "60|61|63|64|65",
        "elsewhere": "Emsland|Bremerhaven|Salmünster|Rhön|Dalsheim|Unterfranken|Donau|Queich|Hundheim|Rosenberg|Saar|"
        "Murr|Laufen|Donnersberg|Glan|Wald|Hallenberg",
        "towns": "Bad Homburg|Bad Soden|Bad Vilbel|Bischofsheim|Dietzenbach|Dreieich|Egelsbach|"
        "Eppstein|Eschborn|Flörsheim|Friedberg|Friedrichsdorf|Ginsheim|Groß-Gerau|Hanau|"
        "Hattersheim|Heusenstamm|Hochheim|Hofheim|Karben|Kelkheim|Kelsterbach|Kriftel|Kronberg|"
        "Langen|Liederbach|Maintal|Mörfelden|Mühlheim|Neu-Isenburg|Niederdorfelden|Obertshausen|"
        "Oberursel|Offenbach|Raunheim|Riedstadt|Rodgau|Rödermark|Rüsselsheim|Schwalbach|"
        "Steinbach|Sulzbach",
    },
    "Stuttgart": {
        "states": "BW",
        "postcodes": "70|71|73|74",
        "elsewhere": "Ries|Schwaben|Weinstraße|München|Baden|Eck|Erzgebirge|Spree",
        "towns": "Altbach|Asperg|Backnang|Benningen|Bietigheim|Böblingen|Ditzingen|Echterdingen|"
        "Ehningen|Esslingen|Fellbach|Filderstadt|Freiberg am Neckar|Gärtringen|Gerlingen|"
        "Herrenberg|Kernen|Kirchheim|Korntal|Kornwestheim|Leinfelden|Leonberg|Leutenbach|"
        "Ludwigsburg|Magstadt|Marbach|Möglingen|Neuhausen|Ostfildern|Plochingen|Remseck|"
        "Remshalden|Renningen|Rutesheim|Schorndorf|Schwaikheim|Sindelfingen|Tamm|Waiblingen|"
        "Weil der Stadt|Weinstadt|Wendlingen|Wernau|Winnenden|Winterbach",
    },
    "Düsseldorf": {
        "states": "NW",
        "postcodes": "40|41|47",
        "elsewhere": "Eifel|Schwaben",
        "towns": "Dormagen|Duisburg|Erkrath|Hilden|Kaarst|Langenfeld|Meerbusch|Mettmann|Monheim|"
        "Neuss|Ratingen",
    },
    "Leipzig": {
        "states": "SN|ST",
        "postcodes": "04",
        "elsewhere": "Thüringer Wald",
        "towns": "Böhlen|Borna|Borsdorf|Brandis|Delitzsch|Eilenburg|Geithain|Großpösna|Jesewitz|"
        "Krostitz|Markkleeberg|Markranstädt|Neukieritzsch|Pegau|Rackwitz|Schkeuditz|Taucha|"
        "Torgau|Wurzen|Zwenkau",
    },
    "Dortmund": {
        "states": "NW",
        "postcodes": "44|45|58|59",
        "elsewhere": "Teutoburger|Bremischen",
        "towns": "Bochum|Castrop-Rauxel|Hagen|Herdecke|Holzwickede|Kamen|Lünen|Recklinghausen|"
        "Schwerte|Unna|Waltrop|Wetter|Witten",
    },
    "Essen": {
        "states": "NW",
        "postcodes": "40|42|44|45|46",
        "elsewhere": "Kärlich|Mosel|Baden|Nahe|Appel|Rheinhausen|Donau",
        "towns": "Bochum|Bottrop|Gelsenkirchen|Gladbeck|Haltern|Hattingen|Heiligenhaus|Marl|"
        "Mülheim|Oberhausen|Ratingen|Recklinghausen|Velbert",
    },
    "Dresden": {
        "states": "SN",
        "postcodes": "01",
        "elsewhere": "Anhalt|Nordheide",
        "towns": "Arnsdorf|Bad Schandau|Bannewitz|Coswig|Dohna|Dürrröhrsdorf|Freital|Heidenau|"
        "Kamenz|Klipphausen|Kreischa|Meißen|Moritzburg|Ottendorf-Okrilla|Pirna|Radeberg|Radebeul|"
        "Radeburg|Tharandt|Wachau|Weinböhla|Wilsdruff",
    },
    "Nuremberg": {
        "states": "BY",
        "postcodes": "90|91",
        "elsewhere": "Allgäu|Landshut|Niederbayern|Odenwald|Our|Rhein|Schwarzwald|Erding",
        "towns": "Allersberg|Altdorf|Baiersdorf|Bubenreuth|Büchenbach|Burgthann|Erlangen|Feucht|"
        "Fürth|Heroldsberg|Hersbruck|Kalchreuth|Lauf|Oberasbach|Rednitzhembach|Röthenbach|Rohr|"
        "Roßtal|Roth|Rückersdorf|Schwabach|Schwaig|Schwarzenbruck|Stein|Wendelstein|Zirndorf",
    },
}
_EU = "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK"
_EUROPE = f"{_EU} CH GB LI NO RS TR UA"
_LATAM = "AR BR CL CO MX PE"
# The countries behind other words of a remote place: regions and the states of the US.
_AREAS = {
    name: frozenset(codes.split())
    for codes, names in {
        _EU: "eu|european union|eea",
        _EUROPE: "europe|europa|emea",
        "AT CH DE": "dach|d a ch",
        "DE": "deutschlandweit|bundesweit",
        "CA US": "north america|nordamerika",
        f"CA US {_LATAM}": "americas",
        "AU CN HK ID IN JP KR MY NZ PH SG TH TW VN": "apac|asia|asien|asia pacific",
        _LATAM: "latam|latin america|south america",
        "GB": "scotland|wales",
        "US": "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|"
        "georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|"
        "massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|"
        "new hampshire|new jersey|new mexico|north carolina|north dakota|ohio|oklahoma|"
        "oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|"
        "vermont|virginia|west virginia|wisconsin|wyoming|"
        "al|ak|az|ar|co|ct|fl|ga|hi|id|il|ia|ks|ky|la|ma|md|me|mi|mn|mo|ms|mt|nc|nd|ne|nh|nj|nm|nv|"
        "ny|oh|ok|pa|ri|sc|sd|tn|tx|ut|va|vt|wa|wi|wv|wy|dc",
    }.items()
    for name in names.split("|")
}
# Countries that COUNTRY_CODES leaves out.
_AREAS |= {
    name: frozenset({country[:2]})
    for countries in (
        "AR argentina|argentinien, BG bulgaria|bulgarien, BR brazil|brasilien|brasil, CL chile",
        "CN china, CO colombia|kolumbien, CY cyprus|zypern, EE estonia|estland",
        "GR greece|griechenland, HK hong kong, HR croatia|kroatien, HU hungary|ungarn",
        "ID indonesia|indonesien, IL israel, KR korea, LT lithuania|litauen, LV latvia|lettland",
        "MT malta, MX mexico|mexiko, MY malaysia, NZ new zealand|neuseeland, PE peru",
        "PH philippines|philippinen, RO romania|rumanien, RS serbia|serbien",
        "SI slovenia|slowenien, SK slovakia|slowakei, TH thailand, TR turkey|turkei|turkiye",
        "TW taiwan, UA ukraine, VN vietnam, ZA south africa|sudafrika",
    )
    for country in countries.split(", ")
    for name in country[3:].split("|")
}
_AREAS |= {name: frozenset({code}) for name, code in COUNTRY_CODES.items()}
# "BE" is Berlin too, and the others are words.
_AREAS |= {
    code.lower(): frozenset({code}) for code in {*COUNTRY_CODES.values()} - {"BE", "IN", "IT", "NO"}
}
_CODES = frozenset().union(*_AREAS.values())
# Large towns, those of CITIES and those that CITY_COUNTRY leaves out.
_TOWNS = {
    name: frozenset({code})
    for code, names in {
        "DE": "|".join(" ".join(words(_fold(city))) for city in CITIES),
        "AU": "melbourne|sydney",
        "CA": "montreal|ontario|toronto|vancouver",
        "ES": "barcelona|madrid",
        "FR": "paris",
        "GB": "london",
        "IE": "dublin",
        "IN": "bangalore|bengaluru|hyderabad|mumbai|pune",
        "JP": "tokyo",
        "NL": "amsterdam",
        "SE": "stockholm",
        "US": "atlanta|austin|boston|chicago|denver|los angeles|new york|new york city|nyc|"
        "san francisco|san francisco bay|seattle|washington",
    }.items()
    for name in names.split("|")
} | {name: frozenset({code}) for name, code in CITY_COUNTRY.items()}
_TOWNS |= {name: _TOWNS[city] for name, city in EXONYMS.items()}
_OFFICE = r"\b(?:hybrid\w*|on[ -]?site|vor ort)\b"
_REMOTE_WORK = re.compile(
    r"\b(?:(?:hybrid\w*|anteilig|teilweise|partly|partially)[ -]+remote"
    r"|remote[ -]+(?:days?|options?|tage?|fridays?))\b|[(\[]\s*hybrid\w*,\s*remote\b"
    rf"|(?P<remote>{_REMOTE.pattern})"
)
_SIGN = r"[,/()\[\]·|–—-]"
_SHORT = re.compile(rf"(?:{_SIGN}\s*[A-Z]{{2}}\b|^\s*[A-Z]{{2}}\s*(?={_SIGN})|\b(?:US|UK|EU|DE)\b)")
_REMOTE_ALONE = re.compile(r"(?:^|[·;|]|\b(?:or|oder)\b)\s*remote\s*(?:$|[·;|]|\b(?:or|oder)\b)")
# Words around a country in a wish or a site field.
_AROUND_COUNTRY = _vocabulary(
    "the in within from inside anywhere across only based fully work working 100 innerhalb aus "
    "nur von der den gesamte ganz ganze first region area greater metro"
)
_COMPASS = _vocabulary(
    "east west north south central eastern western northern southern coast pacific"
)
_WORLD = re.compile(r"worldwide|weltweit|anywhere in the world|\bglobal\b")
# "and surroundings" behind the name of a place.
SURROUNDINGS = re.compile(
    r"\s*(?:[,&+]|\b(?:and|und|et|e|y)\b)\s*(?:the )?(?:surroundings?(?: areas?| region)?"
    r"|umgebung|umland|umkreis|environs|alentours|dintorni|alrededores)(?: \d+ ?km)?$",
    re.IGNORECASE,
)


def _short(value):
    """A text of a site cut to ``FIELD_CHARS``, or the texts among the first ten of a list."""
    if isinstance(value, list):
        return [visible_text(item)[:FIELD_CHARS] for item in value[:10] if isinstance(item, str)]
    return visible_text(value)[:FIELD_CHARS] if isinstance(value, str) else value


def stated_countries(names):
    """The countries a site names, in its own words.

    A list that is broken or too long gives None, for not stated: a part of it would shut out who
    stands in the rest.
    """
    if not isinstance(names, list) or not 0 < len(names) <= _COUNTRIES:
        return None
    texts = [" ".join(visible_text(n).split()) if isinstance(n, str) else "" for n in names]
    if all(0 < len(text) <= _COUNTRY_CHARS for text in texts):
        return list(dict.fromkeys(texts))
    return None


def shorten_types(metadata):
    """``metadata`` with short job and workplace types, under each name a source uses, and with
    a list of countries only as far as a site can mean it."""
    names = ("job_type", "job_types", "job_type_raw", "employment_type", "workplace_type")
    short = {name: _short(metadata[name]) for name in names if name in metadata}
    categories = metadata.get("categories")
    if isinstance(categories, dict) and "commitment" in categories:
        short["categories"] = {**categories, "commitment": _short(categories["commitment"])}
    countries = stated_countries(metadata.get("eligible_countries"))
    kept = {name: value for name, value in metadata.items() if name != "eligible_countries"}
    return {**kept, **short, **({"eligible_countries": countries} if countries else {})}


@lru_cache(maxsize=256)
def _named(text, *, towns=True):
    """Countries of a wish or site field. An unknown part leaves its scope uncertain."""
    if text in _CODES:
        return (frozenset({text}),)
    text = _DOTTED.sub("", _fold(text))
    if _WORLD.search(text):
        return (frozenset("*"),)
    names = []
    for part in _PLACE_SPLIT.split(_REMOTE.sub(" ", text)):
        named = [word for word in words(part) if word not in _AROUND_COUNTRY]
        name, wide = " ".join(named), " ".join(word for word in named if word not in _COMPASS)
        if named or (part.strip() and not words(part)):
            names.append(
                _AREAS.get(name) or _AREAS.get(wide) or (_TOWNS.get(name) if towns else None)
            )
    return tuple(names)


def excluded_title(title, terms):
    """Match whole words so "SAP" does not exclude "Sapling" (titles and company names)."""
    title = search_fold(str(title or "").casefold())
    return any(
        re.search(r"(?<!\w)" + re.escape(search_fold(term.casefold())) + r"(?!\w)", title)
        for term in terms
    )


@lru_cache(maxsize=64)
def _plain(place):
    """The words of a place between spaces, with ü, ue and u as one letter.

    "Aue", "Neuenburg" and "Quedlinburg" keep their "ue", which is no ü.
    """
    folded = re.sub(r"(?<=[ao])e|(?<=(?<![aeiouq])u)e", "", _fold(place))
    return f" {' '.join(words(folded))} "


# The names of each city in EXONYMS, as _plain writes them.
_CITY_NAMES = {}
for _local, _city in EXONYMS.items():
    _CITY_NAMES.setdefault(_city, {_plain(_city)}).add(_plain(_local))


@lru_cache(maxsize=256)
def place_names(term):
    """``term`` and the other names of the same city, as ``_plain`` writes them.

    They are the same for two texts that name one place, in any spelling or language.
    """
    own = _plain(term)
    return frozenset(next((names for names in _CITY_NAMES.values() if own in names), {own}))


def names_place(text, term, whole_words=False):
    """Whether a place names ``term``, also in another spelling or language.

    Another name counts only as whole words: "Rome" is also "Rom", but not Romania. With
    ``whole_words`` so does ``term`` itself: "Essen" is not in "Hessen".
    """
    if not whole_words and term.casefold() in text.casefold():
        return True
    # A site can send any amount of text as a place, and `_plain` needs much memory and keeps it.
    start = _plain(text[:2000])
    return any(name in start for name in place_names(term))


_ODER = re.compile(
    r"\bfrankfurt(?:\s*\(\s*oder\s*\)|\s*/\s*oder\b|\s+an der oder\b|\s+oder(?=\s*(?:$|[,;)}\]\d])))",
    re.IGNORECASE,
)


def names_city(place, city):
    """Count each Frankfurt separately. In “Frankfurt oder München”, oder joins cities."""
    if city == "Frankfurt (Oder)":
        return bool(_ODER.search(place[:2000]))
    if city == "Frankfurt":
        place = _ODER.sub(" ", place[:2000])
    return names_place(place, city, whole_words=True)


def _in_city(place, cities):
    """Whether a place names one of the cities. "Hessen" does not name Essen."""
    return any(names_city(place, city) for city in cities)


def _any_of(names):
    """A pattern for any of these names, given as "A|B", as ``_plain`` writes them."""
    return "|".join(_plain(name).strip() for name in names.split("|"))


@cache
def _town_patterns(city):
    """The first words of the towns around ``city``, and two patterns for a plain place.

    One finds a part of another large city, as in "Heidelberg Kirchheim", the other a town around
    ``city``. No such town are "84416 Taufkirchen", "Taufkirchen (Vils)", "Neuried, Baden",
    "Neuried, DE, 77743" and "Potsdam, NY".
    """
    around = _AROUND_CITIES[city]
    states = around["states"].split("|")
    others = [names for state, names in _STATES.items() if state not in states]
    others += [around["elsewhere"], "AT|CH|NY|New York"]
    others += [name for name, code in COUNTRY_CODES.items() if code != "DE"]
    home = [_STATES[state] for state in states] + ["DE|D|Germany|Deutschland"]
    home, others, towns = (_any_of("|".join(names)) for names in (home, others, [around["towns"]]))
    # Konstanz has a Petershausen.
    cities = {_plain(name).strip() for name in [*CITIES, *EXONYMS, *CITY_COUNTRY, "Konstanz"]}
    own = tuple(name.strip() for name in place_names(city))
    cities = "|".join(name for name in cities if not name.startswith(own))
    zone = around["postcodes"]
    first = {town.split()[0] for town in towns.split("|")}
    return (
        first,
        re.compile(rf"(?<= )({cities}) (?:{towns})(?= )"),
        re.compile(
            rf"(?: (?:{zone})\d{{3}}|(?<! \d{{5}})) (?:{towns})"
            r"(?! (?:(?:a|am|an|bei|d|der|im|in|kr|kreis|landkreis|lkr|ob|u|unter) )*"
            rf"(?:{others}) )"
            rf"(?!(?: (?:{home}))* (?!(?:{zone})\d{{3}} )\d{{5}}(?: (?:{home}))* (?:0 |$)) "
        ),
    )


_CITY_WITH_TOWNS = {name: city for city in _AROUND_CITIES for name in place_names(city)}
_STATE_NAMES = {_plain(name) for names in _STATES.values() for name in names.split("|")}
_GERMAN = _STATE_NAMES | {" be ", " d ", " de ", " hb ", " hh "}
# "Frankfurt am Main", "Frankfurt/Main" and "Frankfurt a. M." are Frankfurt.
_ON_THE_MAIN = re.compile(
    r"(?<=\bfrankfurt)[\s(/]*(?:am?\b\.?\s*)?(?:main|m)\b\.?\)?", re.IGNORECASE
)


@lru_cache(maxsize=256)
def city_with_towns(term):
    """The large city that is all ``term`` names, or None. A wish for it takes its towns too."""
    # Most places of a list are no such city, and to split them takes long.
    plain = _plain(term)
    if not any(name in plain for name in _CITY_WITH_TOWNS) or _ODER.search(term):
        return None
    term = _ON_THE_MAIN.sub("", SURROUNDINGS.sub("", term))
    places, countries, remote = location_parts(term)
    names = {_plain(name) for name in places} - _STATE_NAMES
    # "ND" in "Munich, ND" is no part of Germany.
    short = {_plain(name) for part in _PLACE_SPLIT.split(_fold(term)) if (name := place_name(part))}
    short = {name for name in short if len(name) < 5} - _GERMAN
    if remote or short or len(names) != 1 or not countries <= {"DE"}:
        return None
    return _CITY_WITH_TOWNS.get(*names)


@lru_cache(maxsize=64)
def _parts(place):
    """A plain place with 0 where it ends and 1 where a name in it ends.

    In "Garching · Hessen" the state belongs to no town. "Zürich / Seefeld" can be two towns, and
    "Zürich-Seefeld" is one.
    """
    ends = re.sub(r"[·;|]", " 0 ", place)
    ends = re.sub(r"[^\w .–-]| [–-] ", " 1 ", ends)
    return re.sub("(?: 1)+(?= )", " 1", _plain(ends))


def _near_city(place, city):
    """Whether a place names a town around this large city."""
    if city not in _AROUND_CITIES:
        return False
    first, quarters, towns = _town_patterns(city)
    # Most ads name no such town, so the slower looks are only for those that do.
    if first.isdisjoint(_plain(place[:2000]).split()):
        return False
    parts = _parts(place[:2000])
    return bool(
        towns.search(parts.replace(" 1 ", " "))
        and towns.search(quarters.sub(r"\1 0", parts).replace(" 1 ", " "))
    )


def in_or_near(place, term):
    """Whether a place names the large city that ``term`` names, or a town around it."""
    city = city_with_towns(term)
    return bool(city) and (names_city(place, city) or _near_city(place, city))


# European towns may just name an office. Other towns, states, countries and regions set limits.
_LIMITS = {name: area for name, area in _TOWNS.items() if area.isdisjoint(_EUROPE.split())}
_LIMITS |= {name.strip(): {"DE"} for name in _STATE_NAMES if len(name.strip()) > 2}
_LIMITS |= {code.lower(): {code} for code in _CODES - {"BE", "IN", "IT", "NO"}} | _AREAS
_GEOGRAPHY = _TOWNS | _LIMITS
_NAMES = re.compile(r"\b(?:" + "|".join(map(re.escape, _GEOGRAPHY)) + r")\b")


def remote_place(place, metadata):
    """Read the whole place if remote work is an option beyond occasional days at home."""
    text = _fold(place[:2000])
    if any(match["remote"] for match in _REMOTE_WORK.finditer(text)):
        return text
    workplace = str(metadata.get("workplace_type") or "").casefold()
    if _REMOTE.search(text) or re.search(_OFFICE, text) or workplace == "hybrid":
        return None
    flag = metadata.get("is_remote", metadata.get("remote"))
    if workplace == "remote" or flag:
        return text
    # An ad can give only the countries for remote work beside an office.
    if not workplace and flag is None and stated_countries(metadata.get("eligible_countries")):
        return ""


@lru_cache(maxsize=64)
def _wished_area(terms):
    """The countries of the chosen places, and whether chai knows that of each.

    Somebody who chose Munich and Europe can take a remote job open to Germany.
    """
    areas = []
    for term in terms:
        german = city_with_towns(term) or any(_near_city(term, city) for city in _AROUND_CITIES)
        areas += [frozenset({"DE"})] if german else _named(term) or [None]
        areas += [None] * ("anywhere" in term)
    known = [area for area in areas if area and "*" not in area]
    countries = [area for area in known if len(area) == 1]
    return frozenset().union(*(countries or known)), len(known) == len(areas)


def _in_countries(place, metadata, countries):
    """Keep national and regional openings without treating another office as nationwide."""
    allowed = {*countries, "*"}
    remote = remote_place(place, metadata) is not None
    areas = _named(place[:2000], towns=False)
    if remote:
        codes = words(" ".join(_SHORT.findall(place[:2000])))
        if allowed.intersection(code.upper() for code in codes):
            return True
    if any(areas):
        return (remote or all(areas)) and any(area and allowed.intersection(area) for area in areas)
    given = stated_countries(metadata.get("eligible_countries"))
    if remote and given:
        return any(area and allowed.intersection(area) for name in given for area in _named(name))
    return not place


def circle_match(item, circles):
    """One nearby office wins. A remote offer follows the existing eligibility rules."""
    location = str(item.get("location") or "")
    metadata = item.get("metadata") or {}
    result = "away"
    for circle in circles:
        reading = places.judge(location, circle["id"], circle["km"])
        if reading == "near":
            return reading
        if reading == "unclear":
            result = reading
    if remote_place(location, metadata) is not None:
        countries = [places.country_code(c["id"]) for c in circles]
        if not matches_filters(item, {"locations": [*countries, "Remote"]}):
            return "away"
        return "near" if _in_countries(location, metadata, countries) and location else "unclear"
    return result


def matches_filters(item, filters, *, require_near=False):
    """Whether an ad passes the title, company and place filters of its source."""
    if excluded_title(item.get("title"), filters.get("exclude_titles") or []):
        return False
    # Aggregators and agencies that re-post other companies' jobs.
    if item.get("company") and excluded_title(
        item.get("company"), filters.get("exclude_companies") or []
    ):
        return False
    titles = filters.get("titles") or []
    if titles and not any(
        search_fold(term.casefold()) in search_fold(str(item.get("title") or "").casefold())
        for term in titles
    ):
        return False
    if "any_of" in filters:
        return any(matches_filters(item, choice) for choice in filters["any_of"])
    if circles := filters.get("circles"):
        decision = circle_match(item, circles)
        if decision == "away" or (require_near and decision != "near"):
            return False
        # A reviewed full feed also applies its own office selection.
        if "only_cities" not in filters:
            return True
    locations = [term.casefold() for term in filters.get("locations", [])]
    place = str(item.get("location") or "").strip()
    other_city = False
    if "only_cities" in filters or "cities" in filters:
        chosen = filters.get("only_cities", filters.get("cities"))
        chosen = CITIES if chosen is None else chosen
        if _in_city(place, chosen) or any(_near_city(place, city) for city in chosen):
            return True
        if "only_cities" in filters:
            # With all offices of a local board selected, keep an unclear label without
            # extending a city search to a radius the person did not choose.
            if points := filters.get("office_points"):
                if circles:
                    return decision == "unclear"
                return any(places.judge(place, point, 0) == "unclear" for point in points)
            return False
        if countries := filters.get("countries"):
            if any(names_place(place, term) for term in locations):
                return True
            return _in_countries(place, item.get("metadata") or {}, countries)
        other_city = chosen is not CITIES and _in_city(place, CITIES)
    specific = [term for term in locations if term not in ("remote", "worldwide", "anywhere")]
    if not other_city:
        if not locations or any(names_place(place, t) or in_or_near(place, t) for t in specific):
            return True
        if len(specific) == len(locations):
            return not place
    metadata = item.get("metadata") or {}
    text = remote_place(place, metadata)
    if text is None:
        return not place
    if _WORLD.search(text) or (not other_city and not specific):
        return True
    codes = set(words(" ".join(_SHORT.findall(_DOTTED.sub("", place[:2000])))))
    names = _NAMES.findall(" ".join(words(_DOTTED.sub("", text))))
    names = [name for name in names if len(name) != 2 or name in codes]
    if other_city:
        # Keep compounds such as Süddeutschland, as names_place does for reviewed boards.
        return "deutschland" in text or any("DE" in _LIMITS.get(name, ()) for name in names)
    wished, sure = _wished_area(tuple(specific))
    if any(wished & _GEOGRAPHY[name] for name in names):
        return True
    # Without "Remote" the reviewed sources need a stated match.
    keep_unknown = "remote" in locations or place.casefold() in locations
    if any(name in _LIMITS for name in names) and not _REMOTE_ALONE.search(text):
        return keep_unknown and not sure
    if "anywhere" in text:
        return keep_unknown
    given = stated_countries(metadata.get("eligible_countries")) or []
    areas = [area for name in given for area in _named(name)]
    if any(area and area & {*wished, "*"} for area in areas):
        return True
    return keep_unknown and not (sure and areas and all(areas))


def count_places(items, filters, previous=None):
    """How many ads give each text as their place, and how many each chosen place finds.

    Both follow the other filters. An ad that gives no place is found by every one, so it says
    nothing about where the jobs are and counts for none.
    """
    texts, found = Counter(), dict.fromkeys(filters.get("locations") or [], 0)
    matches = []
    without_places = {**filters, "locations": [], "circles": []}
    for item in items:
        if matches_filters(item, without_places):
            if circles := filters.get("circles"):
                decision = circle_match(item, circles)
                matches.append(
                    {
                        "title": str(item.get("title") or "")[:400],
                        "location": item.get("job_location", item["location"]),
                        "match": decision,
                        "lost": decision == "away"
                        and previous is not None
                        and matches_filters(item, previous),
                    }
                )
            texts[item["location"]] += 1
            for place in found if item["location"].strip() else ():
                found[place] += matches_filters(item, {"locations": [place]})
    return {
        "texts": texts,
        "chosen": found,
        **({"matches": matches} if filters.get("circles") else {}),
    }
