"""Profile proposals distinguish unchanged fields from deliberate clears."""

import json
from pathlib import Path

from chai.cli import answer


def test_strict_profile_form_preserves_explicit_clears():
    """Every key is required, including at the deepest nested object."""
    form = json.loads(Path(answer.__file__).with_name("profile_chat.schema.json").read_text())
    pending = [form]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert set(node["required"]) == set(node["properties"])
                assert node["additionalProperties"] is False
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    omit = {"omit": True}
    edit = {"title": omit, "place": None, "dates": {"end": omit, "current": False}}
    assert answer._unpack({"entries": [edit]}) == {
        "entries": [{"place": None, "dates": {"current": False}}]
    }
    assert answer._unpack({"title": {"omit": 1}}) == {"title": {"omit": 1}}
