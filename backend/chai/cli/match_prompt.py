"""The prompt of one ``chai match`` run: ``match.prompt.txt`` filled with what the service gave."""

from pathlib import Path
from secrets import token_hex

from ..assistant.skills import skills_directory
from ..career.background import numbered
from ..common import visible_text
from ..jobs.judging.head import head_lines
from ..jobs.judging.person import search_lines
from ..web.responses import MatchingInput

# The AI of a terminal judges by the same words.
GUIDE = "triage-jobs/references/how-to-judge.md"


def person_lines(task: MatchingInput) -> dict[int, str]:
    """Everything the person said, by the numbers that an answer names.

    The background keeps the numbers that the person saw, and the lines on the search follow.
    """
    background = numbered(task.background)
    return background | search_lines(background, task.looking_for, task.ruled_out)


def build(task: MatchingInput) -> str:
    """The whole input of a run, the text of job sites between two lines nobody can guess."""
    job = task.job
    lines = [f"{number} {line}" for number, line in person_lines(task).items()]
    ruled_out = len(lines) - len(task.ruled_out)
    looking_for = ruled_out - len(task.looking_for)

    def listed(lines, nothing="(nothing written)"):
        """``lines`` below each other, or a note that there are none."""
        return "\n".join(lines) or nothing

    examples = [
        " ".join(
            f"- {example.title}: judged {example.verdict}, {example.decision} by the person"
            f"{': ' if example.reason else ''}{example.reason}".split()
        )
        for example in task.examples
    ]
    head = [job.location or "not given", *head_lines(job.open_to, job.pay_field)]
    text = (
        Path(__file__)
        .with_name("match.prompt.txt")
        .read_text(encoding="utf-8")
        .format(
            marker=token_hex(16),
            earlier_marker=token_hex(16),
            how_to_judge=(skills_directory() / GUIDE).read_text("utf-8").partition("\n")[2].strip(),
            looking_for=listed(lines[looking_for:ruled_out]),
            ruled_out=listed(lines[ruled_out:]),
            background=task.background or listed([]),
            examples=listed(examples, "(none yet)"),
            title=job.title,
            company=job.company,
            location="\n".join(head),
            completeness="complete" if job.complete else "incomplete, only a part of it is known",
            posting=job.posting,
        )
    )
    return visible_text(text)
