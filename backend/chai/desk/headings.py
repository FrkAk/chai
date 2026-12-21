"""Use the writer’s headings and date words when supplied."""

from ..career.models import CareerDates

OTHER_HEADING = {"de": "Weitere Angaben", "en": "Additional information"}
# The printer groups publications under interests.
SECTIONS = {
    "de": {
        "summary": "Kurzprofil",
        "competencies": "Kernkompetenzen",
        "experience": "Berufserfahrung",
        "projects": "Projekte",
        "volunteering": "Ehrenamt",
        "education": "Ausbildung",
        "certifications": "Zertifikate",
        "awards": "Auszeichnungen",
        "interests": "Publikationen",
        "skills": "Kenntnisse",
    },
    "en": {
        "summary": "Professional summary",
        "competencies": "Core competencies",
        "experience": "Work experience",
        "projects": "Projects",
        "volunteering": "Volunteering",
        "education": "Education",
        "certifications": "Certifications",
        "awards": "Awards",
        "interests": "Publications",
        "skills": "Skills",
    },
}
WORDS = {
    "de": {
        "present": "heute",
        "period": "{} bis {}",
        "languages": "Sprachen",
        "skills_languages": "Kenntnisse und Sprachen",
    },
    "en": {
        "present": "now",
        "period": "{} to {}",
        "languages": "Languages",
        "skills_languages": "Skills and languages",
    },
}
MONTHS = {
    "de": [
        "Januar",
        "Februar",
        "März",
        "April",
        "Mai",
        "Juni",
        "Juli",
        "August",
        "September",
        "Oktober",
        "November",
        "Dezember",
    ],
    "en": [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ],
}


def sections_for(language, labels, skills, languages):
    """Use the printed heading for what the skills section actually contains."""
    if labels:
        titles = {k: v for k, v in labels.items() if not k.startswith("month_")}
        titles["interests"] = titles.pop("publications")
    else:
        titles = SECTIONS[language].copy()
    if languages:
        titles["skills"] = (labels or WORDS[language])[
            "skills_languages" if skills else "languages"
        ]
    return titles


def format_dates(dates: CareerDates | None, language=None, labels=None) -> str:
    """Use the writer's month patterns, or numeric dates before a CV exists."""
    if dates is None:
        return ""

    def printed(value):
        """A missing year marker leaves the year after the month."""
        year, _, month = value.partition("-")
        if not month:
            return year
        if labels:
            pattern = labels[f"month_{month}"]
            return pattern.replace("YYYY", year) if "YYYY" in pattern else f"{pattern} {year}"
        if language:
            return f"{MONTHS[language][int(month) - 1]} {year}"
        return value

    start = printed(dates.start)
    if dates.kind == "single":
        return start
    defaults = WORDS[language] if language and not labels else {}
    end = (labels or defaults).get("present", "now") if dates.current else printed(dates.end)
    return defaults.get("period", "{} – {}").format(start, end)


def degree_year(dates: CareerDates | None) -> str:
    """The year a degree ended, as its CV line gives it; empty while current or undated."""
    return "" if dates is None or dates.current else (dates.end or dates.start)[:4]
