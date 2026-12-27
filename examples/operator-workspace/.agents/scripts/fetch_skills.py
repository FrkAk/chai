#!/usr/bin/env python3
"""Copy the workflow skills served by your chai server into .agents/skills/.

Usage: python3 .agents/scripts/fetch_skills.py

Agents connected over MCP can already read skills with skills_get, the prompts
or the chai://skills/<name> resources.
This copy serves clients that load Agent Skills from disk, and matches
the server after a successful fetch. Needs CHAI_URL and CHAI_TOKEN (launch.py sets the
URL); CHAI_CA_FILE is used for a private certificate authority.
Skills fetched earlier but no longer served are removed; others are kept.
"""
from contextlib import ExitStack
from pathlib import Path, PurePosixPath
import json
import os
import re
import ssl
import tempfile
import urllib.parse
import urllib.request

root = Path(__file__).resolve().parents[2]
target = root / '.agents/skills'
manifest = target / '.fetched.json'
origin = os.environ.get('CHAI_URL', '').rstrip('/')
token = os.environ.get('CHAI_TOKEN', '')
if not origin or not token:
    raise SystemExit('Set CHAI_URL and CHAI_TOKEN (or run through launch.py).')
context = ssl.create_default_context()
if os.environ.get('CHAI_CA_FILE'):
    context.load_verify_locations(os.environ['CHAI_CA_FILE'])


def get(path):
    """Read one JSON response from chai."""
    request = urllib.request.Request(origin + '/api/v1' + path,
                                     headers={'Authorization': f'Bearer {token}'})
    with urllib.request.urlopen(request, timeout=30, context=context) as response:
        return json.load(response)


version = get('/workspace').get('version', 'unknown')
skills = get('/skills')['items']
if not skills:
    raise SystemExit('The server lists no skills; nothing was changed.')
previous = json.loads(manifest.read_text())['skills'] if manifest.is_file() else []
names = [skill['name'] for skill in skills]
for name in [*previous, *names]:
    if not re.fullmatch(r'[a-z0-9-]+', name):
        raise SystemExit(f'Refusing unsafe skill name {name!r}.')
    if name not in previous and os.path.lexists(target / name):
        raise SystemExit(f'Move your own skill {name} aside before fetching chai skills.')

# A failed download must leave the working copy and its manifest together.
with tempfile.TemporaryDirectory(dir=target.parent) as temp:
    staged = Path(temp)
    for skill in skills:
        name = skill['name']
        if 'SKILL.md' not in skill['files']:
            raise SystemExit(f'Missing SKILL.md for {name}.')
        for relative in skill['files']:
            path = PurePosixPath(relative)
            if path.is_absolute() or '..' in path.parts:
                raise SystemExit(f'Refusing unsafe path {relative!r} from the server.')
            quoted = urllib.parse.quote(relative)
            content = get(f"/skills/{name}/files/{quoted}")['content']
            file = staged / name / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content)
    updated = staged / manifest.name
    updated.write_text(json.dumps({'origin': origin, 'version': version,
                                   'skills': names}, indent=2) + '\n')
    target.mkdir(exist_ok=True)
    # Put folders back in reverse order if a rename fails before the manifest changes.
    with ExitStack() as undo:
        for name in previous:
            folder = target / name
            if os.path.lexists(folder):
                backup = staged / ('.old-' + name)
                folder.rename(backup)
                undo.callback(backup.rename, folder)
        for name in names:
            folder = target / name
            (staged / name).rename(folder)
            undo.callback(folder.rename, staged / name)
        updated.replace(manifest)
        undo.pop_all()
for name in previous:
    if name not in names:
        print(f'Removed {name}.')
print(f'Fetched {len(skills)} skills from chai {version} into .agents/skills/')
