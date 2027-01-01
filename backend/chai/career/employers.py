"""How the name of an employer is read."""

import re
import unicodedata

from ..common import clean_line

# Legal forms in the countries chai searches, each also with dots or spaces: S.p.A., e. V.
_FORMS = (
    "gGmbH GmbH mbH gAG AG SE KGaA KG OHG GbR PartG PartGmbB eG eV eK eU UG Co "
    "Inc Incorporated Corp Corporation LLC LLP LP Ltd Limited PLC CIC Pty Pte Pvt "
    "SA SAS SASU SARL Sàrl EURL SCI SNC BV BVBA NV VOF CVBA SpA Srl Srls Sapa "
    "SL SLU SAU Lda Ltda EIRL SAdeCV AB AS ASA ApS Oy Oyj Spzoo spzoo sro Kft Zrt Nyrt "
    "OÜ UAB SIA doo EOOD OOD AŞ Şti SdnBhd Tbk KK"
)
_FORM = "|".join(
    r"\.? ?".join(map(re.escape, form)) for form in sorted(_FORMS.split(), key=len, reverse=True)
)
# "S A S A S A" splits into forms in many ways, and trying them all takes minutes for one long
# name. So each form is read once, the longest that fits, with its dot.
_LEGAL = rf"(?>(?:,| [&+]| und| and)? (?:(?:{_FORM})\.?+|\(haftungsbeschränkt\))(?!\w))+"
_LEGAL_END = re.compile(_LEGAL + "$", re.IGNORECASE)
# Where an employer stands in a title, up to a bracket or a mark.
_AT = re.compile(r"(?:\s(?:at|bei|beim)\s|@)[^()\[\],|]*", re.IGNORECASE)


def one_line(text):
    """``text`` as one line in one form per character, as PDFs can hold letters in two."""
    return clean_line(unicodedata.normalize("NFC", text))


def without_legal_form(name):
    """The name of an employer without GmbH, Ltd, S.p.A. and the like at its end."""
    return _LEGAL_END.sub("", one_line(name))


def job_words(title, organization):
    """What a title says of the job. "Engineer at Student Lab" is no student job."""
    title = _AT.sub(" ", one_line(title))
    name = re.escape(without_legal_form(organization))
    return re.sub(rf"(?<!\w){name}(?!\w)", " ", title, flags=re.IGNORECASE) if name else title


def employer_blocks(jobs):
    """Match continuous periods within each employer, keeping the supplied newest-first order.

    Each tuple holds the entry id, employer, period, and whether to stand alone.
    A concurrent job elsewhere does not interrupt an unbroken period.
    """
    by_name = {}
    for key, name, dates, separate in jobs:
        name = without_legal_form(name).casefold()
        if name and dates and dates.kind == "period":
            by_name.setdefault(name, []).append((key, dates, separate))
    return unbroken(by_name.values())


def unbroken(groups):
    """By entry id: the newest entry and the whole period of jobs without a break in one group."""

    def month(value, default):
        """Use bounds only for comparison, never to fill in a printed date."""
        year, _, part = value.partition("-")
        return int(year) * 12 + int(part or default)

    result = {}
    for records in groups:
        spans = []
        last = -1
        for key, dates, separate in sorted(records, key=lambda row: month(row[1].start, 1)):
            if separate:
                last = -1
                continue
            if month(dates.start, 1) > last + 1:
                spans.append((dates, set()))
            start, members = spans[-1]
            members.add(key)
            end = month(dates.end, 12) if dates.end else float("inf")
            if end > last:
                last = end
                spans[-1] = (dates.model_copy(update={"start": start.start}), members)
        for period, members in spans:
            if len(members) > 1:
                first = next(key for key, _, _ in records if key in members)
                for key in members:
                    result[key] = (first, period)
    return result
