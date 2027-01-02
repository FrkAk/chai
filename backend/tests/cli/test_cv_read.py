"""Offline CV replays with recorded answers, including deliberately wrong ones."""

import json
from pathlib import Path

import pytest

from chai.assistant.cv_contacts import CVSource, prepare
from chai.career.cv_read import SCHEMA, Proposal, Reading, check, numbered
from chai.common import cv_lines

CORPUS = Path(__file__).parents[1] / "corpus/cv"
CASES = sorted(
    p.stem for p in CORPUS.glob("*.json") if p.stem not in {"bad", "associations", "assistant"}
)


def case(name):
    """Load an independent copy of a synthetic CV and its recorded answer."""
    return json.loads((CORPUS / f"{name}.json").read_text())


def blank():
    """An empty reading with all required fields."""
    return case("assistant")["answer"] | {"entries": [], "other_skills": []}


def skill(name, line):
    """The suggested name beside the line it came from."""
    return {"name": name, "lines": [line]}


def job(title, line, *skills, **fields):
    """A proposed job with a title and optional fields."""
    return case("assistant")["answer"]["entries"][0] | {
        "title": title,
        "lines": [line],
        "skills": list(skills),
        **fields,
    }


def read(text, facts, *, sent=None, **fields):
    """Put the first line and the facts in one job, leaving other lines for review."""
    proposed = [
        {"id": f"1.{i}", "text": words, "lines": ids} for i, (words, ids) in enumerate(facts, 1)
    ]
    answer = blank() | {"entries": [job("Nurse", 1, facts=proposed, **fields)]}
    return check(
        text,
        json.dumps(answer),
        sent=sent if sent is not None else "\n".join(cv_lines(text).values()),
    )


def test_the_reading_keeps_volunteering_for_review():
    """A title alone need not reveal that the job was unpaid."""
    result = read("Nurse", [], employment="volunteer")
    assert result.entries[0].values["employment"] == "volunteer"


def test_prompt_and_schema():
    """Both providers get the closed form whose fields the server checks."""
    schema = json.loads(SCHEMA.read_text())
    models = Reading.model_json_schema()

    def compare(shape, model):
        """Check each object, including the lists nested in an entry."""
        if "$ref" in model:
            model = models["$defs"][model["$ref"].split("/")[-1]]
        if shape["type"] == "object":
            assert shape["additionalProperties"] is model["additionalProperties"] is False
            assert set(shape["required"]) == set(model["required"]) == set(shape["properties"])
            for key, field in shape["properties"].items():
                compare(field, model["properties"][key])
        elif shape["type"] == "array":
            compare(shape["items"], model["items"])
        elif isinstance(shape["type"], list):
            assert [v["type"] for v in model["anyOf"]] == shape["type"]
        elif "anyOf" not in model:
            assert shape["type"] == model["type"]
            assert shape.get("enum") == model.get("enum")

    compare(schema, models)
    assert {"name", "email", "phone", "links"}.isdisjoint(schema["properties"])
    prompt = (
        (SCHEMA.parents[1] / "cli/cv.prompt.txt")
        .read_text()
        .format(nonce="test", numbered=numbered(" Ma\u0308rz\r\n\r\tEND {nonce}  \n"))
    )
    assert prompt.endswith("test\n1: März\n2: \n3: END {nonce}\n4: \ntest\n")
    assert numbered("a\rb\r\nc\r") == "1: a\n2: b\n3: c\n4: "


@pytest.mark.parametrize("name", CASES)
def test_recorded_cv(name, app):
    """Replay the earlier corpus in the new form with its original citations and contact masks."""
    data = case(name)
    text = "\n".join(data["lines"])
    source = CVSource(text=text, name=None if "name" in data["profile"]["values"] else "")
    share, values, cited = prepare(app.state.workspace, source)
    answer = blank()
    for key in ["headline", "location"]:
        if value := data["answer"][key]:
            answer[key] = value["text"]
    expected = []
    for i, (old, gold) in enumerate(
        zip(data["answer"]["entries"], data["entries"], strict=True), 1
    ):
        if old["kind"] == "skill":
            answer["other_skills"].append(skill(old["title"]["text"], old["title"]["lines"][0]))
            continue
        entry = job(old["title"]["text"], 1, kind=old["kind"], id=str(i))
        entry["lines"] = sorted(
            {
                n
                for field in ("title", "organization", "location", "dates")
                if (part := old[field])
                for n in part["lines"]
            }
        )
        for key in ("organization", "location"):
            if value := old[key]:
                entry["place" if key == "location" else key] = value["text"]
        if dates := old["dates"]:
            entry.update({key: dates[key] for key in ("start", "end", "current")})
        entry["facts"] = [
            fact | {"id": f"{i}.{j}"}
            for j, fact in enumerate(old["narrative"] + old["highlights"], 1)
        ]
        answer["entries"].append(entry)
        expected.append(gold)
    preview = check(text, json.dumps(answer), sent=share.sent)
    assert preview.profile.values | values == data["profile"]["values"]
    assert sorted(preview.profile.lines | cited) == data["profile"]["lines"]
    assert not preview.profile.marks
    assert preview.unused == {int(i): s for i, s in data["unused"].items()}
    entries = preview.entries
    if answer["other_skills"]:
        assert entries[-1].values["skills"] == [s["name"] for s in answer["other_skills"]]
        entries = entries[:-1]
    for row, gold in zip(entries, expected, strict=True):
        assert sorted(row.lines) == gold["lines"]
        values = gold["values"].copy()
        prose = values.pop("narrative", "").splitlines() + values.pop("highlights", [])
        assert [f.text for f in row.values["facts"]] == prose
        assert all(not f.missing for f in row.values["facts"])
        for key, value in values.items():
            got = row.values[key]
            assert (got.model_dump() if key == "dates" else got) == value
        assert not row.marks


@pytest.mark.parametrize(
    "old,new",
    [
        ('"headline": null', '"headline": null, "headline": null'),
        ('"lines": [2]', '"lines": [true]'),
        ('"lines": [2]', '"lines": ["2"]'),
        ('"lines": [2]', '"lines": [2.0]'),
        ('"lines": [2]', '"lines": [], "lines": [2]'),
        ('"current": false', '"current": 0'),
        ('"questions":', '"other":'),
        ('"kind":', '"bonus": true, "kind":'),
        ('"experience"', '"role"'),
        ('"headline":', '"name":"Ivy", "headline":'),
    ],
)
def test_strict_answer(old, new):
    """No coercion, duplicate keys or unknown fields."""
    raw = json.dumps(case("assistant")["answer"])
    assert old in raw
    with pytest.raises(ValueError, match="malformed_answer"):
        check("", raw.replace(old, new), sent="")


def test_detailed_facts_can_share_nonadjacent_lines_without_copying_them():
    """Do not guess a new sentence, join a broken word or drop the model's paraphrase."""
    text = "Nurse\n12 beds\nTraining\nNight duty\nUsed SQL for staffing.\nLeft over"
    preview = read(
        text,
        [("Managed a 12-bed ward at night.", [4, 2]), ("Trained new staff at night.", [3, 4])],
        lines=[1, 2, 3, 4, 5],
        skills=[skill("SQL", 5)],
        unsure="Was this the night shift?",
    )
    [row] = preview.entries
    assert row.values["facts"] == [
        Proposal("Managed a 12-bed ward at night.", [2, 4], False, "1.1"),
        Proposal("Trained new staff at night.", [3, 4], False, "1.2"),
    ]
    assert row.values["unsure"] == "Was this the night shift?"
    assert not row.marks and preview.unused == {6: "Left over"}


@pytest.mark.parametrize("ids", [[], [0], [-1], [9], [2], [3], [4, 9], [4, 4]])
def test_missing_blank_or_withheld_lines_leave_a_warning(ids):
    """Keep the useful part of a citation and make the rest visible as a warning."""
    result = read(
        "Nurse\nPrivate 25\n\nNight shift",
        [("Led 25 people", ids)],
        sent="Nurse\n[removed]\n\nNight shift",
    )
    assert result.entries[0].values["facts"] == [
        Proposal("Led 25 people", [4] if 4 in ids else [], True, "1.1")
    ]


def test_other_facts_and_valid_dates_are_offered():
    """A date must fit the calendar. The person checks whether it is right."""
    answer = blank() | {
        "entries": [job("Nurse", 1, start="2024"), job("Teacher", 2, start="2023-13")],
        "other_facts": [{"id": "A1", "text": "Holds a driving license.", "lines": [3]}],
    }
    text = "Nurse 2023\nTeacher 2023\nDriving license"
    a, b, c = check(text, json.dumps(answer), sent=text).entries
    assert a.values["dates"].start == "2024" and not a.marks
    assert "dates" not in b.values and b.marks == {"invalid_dates"}
    assert c.values["kind"] == "other" and c.values["facts"] == [
        Proposal("Holds a driving license.", [3], False, "A1")
    ]


def test_skills_keep_lines_from_the_whole_copy():
    """Keep distinct skills and all their available citations, even outside the job."""
    [row] = read(
        "Nurse\nUsed SQL.\nPython and SQL\nPrivate\n",
        [],
        sent="Nurse\nUsed SQL.\nPython and SQL\n[removed]\n",
        skills=[
            {"name": "SQL", "lines": [3, 0, 3]},
            skill("sql", 2),
            {"name": "Python", "lines": [4, 5, 99]},
            {"name": "Triage", "lines": []},
        ],
    ).entries
    assert row.values["skills"] == ["SQL", "Python", "Triage"]
    assert row.values["skill_lines"] == {"SQL": [2, 3], "Python": [], "Triage": []}
    assert row.lines == {1}
    assert not row.marks


def test_skill_list_without_available_lines_has_no_missing_entry_warning():
    """An uncited skill can still be selected in the standalone skill list."""
    answer = blank() | {"other_skills": [skill("SQL", 2)]}
    [row] = check("Skills", json.dumps(answer), sent="Skills").entries
    assert row.values["skill_lines"] == {"SQL": []}
    assert not row.marks


def test_size_and_contact_limits_keep_independent_facts_available():
    """A masked value is not a word and a single long suggestion cannot displace the others."""
    preview = read(
        "Nurse\nUsed k8s.\nOther job",
        [("x" * 5001, [2]), ("[name]", [2]), ("Ran Kubernetes.", [2])],
        lines=[1, 2],
        skills=[
            skill("Kubernetes", 2),
            skill("C", 3),
            skill("me@example.org", 2),
            skill("[link]", 2),
        ],
        organization="o" * 301,
    )
    [row] = preview.entries
    assert row.marks == {"invalid_skills", "invalid_highlights", "invalid_organization"}
    assert row.values["skills"] == ["Kubernetes", "C"]
    assert row.values["skill_lines"] == {"Kubernetes": [2], "C": [3]}
    assert row.values["facts"] == [Proposal("Ran Kubernetes.", [2], False, "1.3")]


@pytest.mark.parametrize("employer", ["& Finch Logistics", "Finch Logistics"])
def test_an_employer_beside_a_name_taken_out_is_a_question(employer):
    """A single word of the own name can be a part of the employer that the harness read."""
    text = "Planner, Tallow & Finch Logistics"
    [row] = read(text, [], sent="Planner, [name] & Finch Logistics", organization=employer).entries
    assert row.values["organization"] == employer and row.marks == {"same_title_employer"}
    [row] = read(text, [], organization="Tallow & Finch Logistics").entries
    assert not row.marks


@pytest.mark.parametrize(
    "text,employer,asks",
    [
        ("Planner, Finch Logistics - Mara Tallow", "Finch Logistics", False),
        ("Mara Tallow Finch Logistics", "Finch Logistics", False),
        ("Mara Tallow | Planner, Tallow & Finch Logistics", "& Finch Logistics", True),
        ("Planner, Mara Consulting, mara@example.org", "Consulting", True),
    ],
)
def test_the_whole_name_beside_an_employer_is_not_a_question(app, text, employer, asks):
    """Only a single word of the name can have been cut from the employer."""
    share, *_ = prepare(app.state.workspace, CVSource(text=text, name="Mara Tallow"))
    assert "[name]" in share.sent and "Tallow" not in share.sent
    [row] = read(text, [], sent=share.sent, organization=employer).entries
    assert row.marks == ({"same_title_employer"} if asks else set())


@pytest.mark.parametrize(
    "phone,source",
    [
        ("+49 000 1234 5678", "+49 000 1234 5678\tmira@example.org"),
        ("+49 000 1234567", "+49 000 1234567 Berlin"),
        ("+49 000 3456789", "Tel - +49 000 3456789"),
        ("(+49) 000 1234567", "Tel. (+49) 000 1234567"),
        ("030 1234567", "Mira Fen (030 1234567)"),
        ("+49 000 1234567", "Mobil (+49 000 1234567)"),
        ("(030) 1234567", "Mobil (030) 1234567"),
    ],
)
def test_whole_phone(app, phone, source):
    """A label or another contact may share a line."""
    _, values, _ = prepare(app.state.workspace, CVSource(text=source))
    assert values["phone"] == phone


def read_contacts(app, header, location=None, **fields):
    """Read the approved copy, then add the contacts that stayed local."""
    source = CVSource(text=f"Mira Fen\n{header}")
    share, values, cited = prepare(app.state.workspace, source)
    answer = blank() | {"location": location} | fields
    result = check(source.text, json.dumps(answer), sent=share.sent)
    result.profile.values.update(values)
    result.profile.lines.update(cited)
    return share.sent, result


@pytest.mark.parametrize("street,city", [("Rosenweg 5", "München"), ("14 Elm Lane", "Munich")])
@pytest.mark.parametrize("split", [True, False])
def test_the_cited_city_ends_the_address(app, street, city, split):
    """A second column is still available for the headline or for review."""
    between = "\n" if split else ", "
    address = f"{street}{between}80331 {city}"
    sent, result = read_contacts(app, address + "  Java Developer", city)
    assert street not in sent and "80331" not in sent and city in sent
    assert result.profile.values["location"] == f"{street}, 80331 {city}"
    assert result.profile.lines == ({1, 2, 3} if split else {1, 2})
    assert not result.profile.marks
    assert result.unused == {3 if split else 2: "Java Developer"}


@pytest.mark.parametrize("street,city", [("Rosenweg 5", "München"), ("14 Elm Lane", "Munich")])
def test_the_phone_after_an_address_is_not_part_of_the_city(app, street, city):
    """The postcode can wrap with the city, with another contact below."""
    sent, result = read_contacts(app, f"{street}\n80331 {city}\n+49 170 555 0198", city)
    assert sent == f"[name]\n[removed]\n[removed] {city}\n[phone]"
    assert result.profile.values["location"] == f"{street}, 80331 {city}"
    assert result.profile.values["phone"] == "+49 170 555 0198"
    assert not result.unused


def test_the_column_after_the_city_can_still_be_cited(app):
    """Only the city's original words join the street, leaving the other field intact."""
    _, result = read_contacts(
        app,
        "Rosenweg 5, 80331 München  Java Developer",
        "München",
        headline="Java Developer",
    )
    assert result.profile.values["location"] == "Rosenweg 5, 80331 München"
    assert result.profile.values["headline"] == "Java Developer"
    assert not result.unused


def test_the_city_also_occurs_in_the_street_name(app):
    """The citation belongs to the visible city after the street, even with repeated words."""
    sent, result = read_contacts(app, "12 London Road, London    Java Developer", "London")
    assert sent == "[name]\n[removed], London Java Developer"
    assert result.profile.values["location"] == "12 London Road, London"
    assert result.unused == {2: "Java Developer"}


def test_only_a_city_is_given(app):
    """A location without a street still comes from the reader's citation."""
    sent, result = read_contacts(app, "München", "München")
    assert sent == "[name]\nMünchen"
    assert result.profile.values["location"] == "München"
    assert not result.unused


def test_skill_citations_do_not_hide_the_local_address(app):
    """Recover the street from a header cited only by skills without listing it as unused."""
    sent, result = read_contacts(
        app,
        "14 Elm Lane, 80331 Mossport  Network Engineer\nPlatform engineer\nOther note",
        entries=[job("Platform engineer", 3, skill("Networking", 2))],
        other_skills=[skill("Networking", 2)],
    )
    assert sent.splitlines()[1] == "[removed] Mossport Network Engineer"
    assert result.profile.values["location"] == "14 Elm Lane, 80331"
    assert [row.values["skill_lines"] for row in result.entries] == [
        {"Networking": [2]},
        {"Networking": [2]},
    ]
    assert result.unused == {4: "Other note"}


def test_the_reader_did_not_name_a_city(app):
    """Do not decide which of the words after the postcode belong to a city."""
    _, result = read_contacts(app, "Rosenweg 5, 80331 München  Java Developer")
    assert result.profile.values["location"] == "Rosenweg 5, 80331"
    assert result.unused == {2: "München Java Developer"}


@pytest.mark.parametrize("separator", ["\n", " | "])
def test_the_house_number_is_not_the_end_of_a_phone(app, separator):
    """Keep both contacts masked and recover each in its own local field."""
    sent, result = read_contacts(app, f"030 1234567{separator}14 Elm Lane, 80331 Munich", "Munich")
    assert sent == f"[name]\n[phone]{separator}[removed] Munich"
    assert result.profile.values["phone"] == "030 1234567"
    assert result.profile.values["location"] == "14 Elm Lane, 80331 Munich"


def test_a_phone_beside_a_street_stays_separate(app):
    """Both contacts come back locally, even without a city."""
    sent, result = read_contacts(app, "14 Elm Lane | 030 1234567")
    assert sent == "[name]\n[removed] | [phone]"
    assert result.profile.values["location"] == "14 Elm Lane"
    assert result.profile.values["phone"] == "030 1234567"
    assert not result.unused


@pytest.mark.parametrize(
    "header,street_line",
    [
        ("Berlin\nRosenweg 5", 3),
        ("Rosenweg 5\nOther words\nBerlin", 2),
        ("Rosenweg 5 | Other words | Berlin", 2),
    ],
)
def test_a_separate_city_leaves_the_street_for_review(app, header, street_line):
    """Only a city directly after the street can belong to it."""
    sent, result = read_contacts(app, header, "Berlin")
    assert "Rosenweg" not in sent
    assert result.profile.values["location"] == "Berlin"
    assert "Rosenweg 5" in result.unused[street_line]


@pytest.mark.parametrize("kind", ["experience", "project"])
def test_a_city_and_a_job_address_stay_separate(app, kind):
    """The reader can still cite the two cities. A job's street is not a home address."""
    entry = case("assistant")["answer"]["entries"][0] | {
        "kind": kind,
        "title": "Engineer",
        "place": "Ulm",
        "lines": [3, 4],
        "skills": [],
    }
    sent, result = read_contacts(
        app, "Berlin\nEngineer\nBahnhofstraße 3, Ulm", "Berlin", entries=[entry]
    )
    assert sent == "[name]\nBerlin\nEngineer\n[removed], Ulm"
    assert result.profile.values["location"] == "Berlin"
    assert result.entries[0].values["location"] == "Ulm"


@pytest.mark.parametrize("heading", ["Engineer | mira@example.org", "Project | mira@example.org"])
def test_a_contact_beside_a_heading_does_not_make_the_next_street_home(app, heading):
    """The reader need not have kept the job or project for its heading to count."""
    sent, result = read_contacts(app, f"{heading}\nBahnhofstraße 3, Ulm")
    assert "Bahnhofstraße" not in sent
    assert "location" not in result.profile.values


def test_a_single_row_of_contacts_keeps_the_cited_city(app):
    """The name and phone belong to their own fields, even in a flattened row."""
    text = "Mira Fen | 14 Elm Lane, 80331 Munich | +49 170 555 0198"
    share, values, _ = prepare(app.state.workspace, CVSource(text=text))
    assert share.sent == "[name] | [removed] Munich | [phone]"
    answer = blank() | {"entries": [], "location": "Munich"}
    result = check(text, json.dumps(answer), sent=share.sent)
    assert result.profile.values["location"] == "14 Elm Lane, 80331 Munich"
    assert values["phone"] == "+49 170 555 0198"
    assert not result.unused


def test_a_broken_address_is_put_together_with_its_hyphen(app):
    """In its own field, copied from the two lines."""
    source = CVSource(text="mira.fen-\nberg@example.org\nexample.org/mira-\nfen")
    share, values, _ = prepare(app.state.workspace, source)
    assert values["email"] == "mira.fen-berg@example.org"
    assert [link["label"] for link in values["links"]] == ["example.org/mira-fen"]
    assert share.sent == "[email]\n\n[link]\n"


def test_email_before_period(app):
    """Sentence punctuation is outside a complete email address."""
    shown, values, _ = prepare(app.state.workspace, CVSource(text="mira@example.org."))
    assert values["email"] == "mira@example.org"
    assert shown.sent == "[email]."


def test_a_long_career_stays_in_the_order_of_the_answer():
    """A long reading keeps its order and each fact keeps its own citation."""
    source = []
    entries = []
    for i in range(60):
        start = len(source) + 1
        title = f"Clerk {i}"
        words = f"Reviewed {100 + i} forms."
        source.extend([title, words])
        entries.append(
            job(
                title,
                start,
                id=str(i + 1),
                facts=[{"id": f"{i + 1}.1", "text": words, "lines": [start + 1]}],
            )
        )
    text = "\n".join(source)
    proposal = check(text, json.dumps(blank() | {"entries": entries}), sent=text)
    assert not proposal.unused
    assert [row.values["title"] for row in proposal.entries] == source[::2]
    for i, row in enumerate(proposal.entries):
        assert row.values["facts"] == [
            Proposal(source[2 * i + 1], [2 * i + 2], False, f"{i + 1}.1")
        ]


def test_a_partial_mask_leaves_the_original_visible_only_to_the_owner():
    """The owner sees the original line. A hidden name cannot become the headline."""
    text = "Nurse\nVisits to 42 Green Road"
    result = read(text, [("Managed 42 visits.", [2])], sent="Nurse\nVisits to [removed]")
    assert result.lines[2] == "Visits to 42 Green Road"
    assert result.entries[0].values["facts"] == [Proposal("Managed 42 visits.", [2], False, "1.1")]
    preview = check("Ivy Lake", json.dumps(blank() | {"headline": "Ivy Lake"}), sent="[name]")
    assert not preview.profile.values and preview.profile.marks == {"invalid_headline"}


def test_one_reading_keeps_skills_where_used_and_a_language_as_written():
    """A named skill stays apart from a job that shows another one."""
    text = "Nurse\nUsed a splint.\nTriage\nTürkçe"
    answer = blank() | {
        "entries": [job("Nurse", 1, skill("Splinting", 2), lines=[1, 2])],
        "other_skills": [skill("Triage", 3)],
        "languages": [skill("Türkçe", 4) | {"level": "ana dil"}],
        "questions": [{"about": "1", "question": "Which ward?", "why": "Show the setting."}],
        "looks_for": [{"text": "Ward work", "lines": [1]}],
    }
    preview = check(text, json.dumps(answer), sent=text)
    nurse, listed, language = preview.entries
    assert nurse.values["skills"] == ["Splinting"]
    assert listed.values["skills"] == ["Triage"]
    assert language.values["title"] == "Türkçe ana dil"
    assert preview.questions[0].model_dump() == answer["questions"][0]
    assert preview.looks_for[0].model_dump() == answer["looks_for"][0]
