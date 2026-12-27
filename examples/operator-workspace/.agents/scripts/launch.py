#!/usr/bin/env python3
"""Start any agent client from this checkout with chai trust and key.

Usage: python3 .agents/scripts/launch.py <client> [args...]
Example: python3 .agents/scripts/launch.py codex

Sets CHAI_URL from .agents/mcp.json, points each runtime's CA variable at
CHAI_CA_FILE (or certs/chai-ca.pem when present) for a private CA, asks
for CHAI_TOKEN when the environment lacks it, and checks the key against
chai before starting the client. A rejected key is asked for again, and
so is one that may do Everything: MCP takes one that may Help me. Puts
.agents/bin on the PATH, where chai-files is.
The key stays in the client's process environment and is never written.
"""
from pathlib import Path
from urllib.parse import urlsplit
import getpass
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

root = Path(__file__).resolve().parents[2]
if len(sys.argv) < 2:
    raise SystemExit(__doc__.strip())

url = urlsplit(json.loads((root / '.agents/mcp.json').read_text())['mcpServers']['chai-mcp']['url'])
origin = f'{url.scheme}://{url.netloc}'
os.environ.setdefault('CHAI_URL', origin)
capabilities = f'{origin}/api/v1/capabilities'
context = ssl.create_default_context()
local_ca = root / 'certs/chai-ca.pem'
ca = os.environ.get('CHAI_CA_FILE') or (str(local_ca) if local_ca.is_file() else '')
if ca:
    os.environ['CHAI_CA_FILE'] = ca
    os.environ.setdefault('NODE_EXTRA_CA_CERTS', ca)    # Claude Code, Gemini CLI, Cursor, VS Code, opencode
    os.environ.setdefault('CODEX_CA_CERTIFICATE', ca)   # Codex
    context.load_verify_locations(ca)


def accepted(token):
    """Return True or False for the server's answer, None if it cannot be reached."""
    request = urllib.request.Request(capabilities, headers={'Authorization': f'Bearer {token}'})
    try:
        with urllib.request.urlopen(request, timeout=10, context=context) as response:
            try:
                kind = json.load(response).get('token_kind')
            except ValueError:
                kind = None
            if kind == 'owner':
                print('This key may do Everything and works over REST only. Make one that may '
                      'Help me (Settings › Connections).', file=sys.stderr)
                return False
            return True
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            return False
        print(f'chai check returned HTTP {error.code}; starting anyway.', file=sys.stderr)
    except OSError as error:
        print(f'chai is unreachable ({error}); starting anyway.', file=sys.stderr)
    return None


token = os.environ.get('CHAI_TOKEN', '').strip()
while True:
    if not token:
        if not sys.stdin.isatty():
            raise SystemExit('CHAI_TOKEN is not set and there is no terminal to ask for it')
        token = getpass.getpass('chai key: ').strip()
        continue
    if accepted(token) is not False:
        break
    print(f'chai rejected the key ({len(token)} characters).', file=sys.stderr)
    if not sys.stdin.isatty():
        raise SystemExit('Set a valid CHAI_TOKEN and start again')
    token = ''

os.environ['CHAI_TOKEN'] = token
os.environ['PATH'] = f'{root}/.agents/bin{os.pathsep}' + os.environ.get('PATH', os.defpath)
os.chdir(root)
os.execvp(sys.argv[1], sys.argv[1:])
