"""The name under which the PDF of a CV or a letter is saved: Ada_Example_Company_CV.pdf."""

import unicodedata

from ...career.outgoing import without_legal_form

_LABELS = {"cv": "CV", "letter": "Letter"}
_LONGEST_COMPANY = 40
# Letters that are written with other letters, or that Unicode does not take apart.
_SPELLED = {
    "ä": "ae",
    "ö": "oe",
    "ü": "ue",
    "ß": "ss",
    "æ": "ae",
    "œ": "oe",
    "ø": "o",
    "ł": "l",
    "đ": "d",
    "ı": "i",
}


def _plain(character):
    """What stands for ``character``: a space for what is no letter or digit.

    An accent goes, a letter of another alphabet stays. An apostrophe and marks that nobody
    sees leave no gap: O'Brien is one word.
    """
    if spelled := _SPELLED.get(character.lower()):
        return spelled.capitalize() if character.isupper() else spelled
    category = unicodedata.category(character)
    if character in "'’ʼ`" or "\u0300" <= character <= "\u036f" or category == "Cf":
        return ""
    if character != "-" and category[0] not in "LMN":
        return " "
    base = unicodedata.normalize("NFD", character)[0]
    return base if base.isascii() else character


def _words(text):
    """The words of ``text`` with "_" between them. MÜLLER becomes MUELLER, Müller Mueller."""
    words = []
    for word in unicodedata.normalize("NFC", text).split():
        plain = "".join(map(_plain, word))
        words += (plain.upper() if word.isupper() else plain).split()
    return "_".join(filter(None, (word.strip("-") for word in words)))


def paper_name(person, company, kind):
    """The file name of a CV or a letter. An empty name or company is left out."""
    company = _words(without_legal_form(company))
    if len(company) > _LONGEST_COMPANY:
        cut = company[: _LONGEST_COMPANY + 1]
        company = cut.rpartition("_")[0] or cut[:-1]
    return "_".join(filter(None, (_words(person), company, _LABELS[kind]))) + ".pdf"
