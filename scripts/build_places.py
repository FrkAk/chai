"""Build the offline place index from local copies of the public releases.

    python -I scripts/build_places.py cities500.zip admin1CodesASCII.txt cldr-common-48.zip

https://download.geonames.org/export/dump/cities500.zip
https://download.geonames.org/export/dump/admin1CodesASCII.txt
https://unicode.org/Public/cldr/48/cldr-common-48.zip
"""

import argparse
import re
import sqlite3
import struct
import unicodedata
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

OUTPUT = Path(__file__).resolve().parents[1] / "backend/chai/jobs/places.sqlite"


def normalized(name):
    """Fold accents and separate words the same way for every script."""
    letters = unicodedata.normalize("NFKD", name.casefold())
    plain = "".join(c for c in letters if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", plain))


def areas(db, divisions, cldr):
    """Keep local subdivision names and English country labels alongside their aliases."""
    labels = {}
    aliases = set()
    with divisions.open(encoding="utf-8") as lines:
        for line in lines:
            code, name, ascii_name, _ = line.split("\t")
            labels[code] = name
            for alias in (name, ascii_name, code.partition(".")[2]):
                aliases.add((normalized(alias), code))
    with ZipFile(cldr) as archive:
        # GeoNames and ISO use different codes. Join only unambiguous names
        # within the same country, never matching numeric codes by coincidence.
        languages = defaultdict(set)
        data = ElementTree.fromstring(archive.read("common/supplemental/supplementalData.xml"))
        for country in data.findall("./territoryInfo/territory"):
            for language in country.findall("languagePopulation[@officialStatus]"):
                languages[country.attrib["type"]].add(language.attrib["type"].split("_")[0])
        names = defaultdict(set)
        for path in archive.namelist():
            if not path.startswith("common/subdivisions/") or not path.endswith(".xml"):
                continue
            language = Path(path).stem.split("_")[0]
            root = ElementTree.fromstring(archive.read(path))
            for entry in root.iter("subdivision"):
                iso = entry.attrib["type"]
                if language != "en" and language not in languages[iso[:2].upper()]:
                    continue
                if name := normalized(entry.text or ""):
                    names[iso].add(name)
        regions = defaultdict(set)
        for code, name in labels.items():
            regions[code[:2], normalized(name)].add(code)
        qualifiers = set()
        for iso, words in names.items():
            country = iso[:2].upper()
            matches = set().union(*(regions[country, word] for word in words))
            if len(matches) == 1:
                code = matches.pop()
                for word in words | {iso[:2] + " " + iso[2:]}:
                    qualifiers.add((word, code))
        db.executemany("INSERT INTO qualifier VALUES (?,?)", sorted(qualifiers - aliases))

        for path in archive.namelist():
            if not path.startswith("common/main/") or not path.endswith(".xml"):
                continue
            root = ElementTree.fromstring(archive.read(path))
            for entry in root.findall("./localeDisplayNames/territories/territory"):
                code = entry.attrib["type"]
                if len(code) != 2 or not entry.text:
                    continue
                if path == "common/main/en.xml" and "alt" not in entry.attrib:
                    labels[code] = entry.text
                if key := normalized(entry.text):
                    aliases.add((key, code))
                aliases.add((code.lower(), code))
    db.executemany("INSERT INTO area VALUES (?,?)", sorted(labels.items()))
    db.executemany("INSERT INTO area_alias VALUES (?,?)", sorted(aliases))


def places(db, cities):
    """Index each place once, packing its GeoNames ID into each matching name."""
    aliases = defaultdict(bytearray)
    with ZipFile(cities) as archive, archive.open("cities500.txt") as lines:
        for line in lines:
            fields = line.decode().split("\t")
            identifier, name, ascii_name, other, lat, lon = fields[:6]
            region = fields[8] + "." + fields[10]
            db.execute(
                "INSERT INTO place VALUES (?,?,?,?,?,?)",
                (
                    int(identifier),
                    name,
                    region,
                    round(float(lat) * 100000),
                    round(float(lon) * 100000),
                    int(fields[14]),
                ),
            )
            packed = struct.pack("<I", int(identifier))
            primary = {normalized(name), normalized(ascii_name)}
            for key in primary | {normalized(alias) for alias in other.split(",")}:
                if key and (len(key) >= 2 or key in primary):
                    aliases[key].extend(packed)
    db.executemany("INSERT INTO alias VALUES (?,?)", sorted(aliases.items()))


def main():
    """Replace the packaged file only after both sources have been read."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cities", type=Path)
    parser.add_argument("divisions", type=Path)
    parser.add_argument("cldr", type=Path)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    with TemporaryDirectory(dir=args.output.parent) as folder:
        path = Path(folder) / "places.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE place(id INTEGER PRIMARY KEY, name TEXT, region TEXT,
                                   lat_e5 INTEGER, lon_e5 INTEGER, population INTEGER);
                CREATE TABLE alias(name TEXT PRIMARY KEY, ids BLOB) WITHOUT ROWID;
                CREATE TABLE qualifier(name TEXT, code TEXT, PRIMARY KEY(name, code)) WITHOUT ROWID;
                CREATE TABLE area(code TEXT PRIMARY KEY, name TEXT) WITHOUT ROWID;
                CREATE TABLE area_alias(name TEXT, code TEXT, PRIMARY KEY(name, code)) WITHOUT ROWID;
            """)
            areas(db, args.divisions, args.cldr)
            places(db, args.cities)
            db.commit()
            db.execute("VACUUM")
        path.replace(args.output)


if __name__ == "__main__":
    main()
