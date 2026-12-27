#!/bin/sh
# Run the job search once, unattended, from this agent folder; cron, launchd and
# systemd call it. The scheduler's environment holds CHAI_TOKEN: one key made for
# this schedule. The report goes to .local/reports/.
#
# It uses Claude Code. There is no run for Codex yet: its commands would reach either
# every address or not even chai.
set -eu
cd "$(dirname "$0")/.."
: "${CHAI_TOKEN:?Set CHAI_TOKEN in the environment of the scheduler.}"
export PATH="$PWD/.agents/bin:$PATH"
if [ -f certs/chai-ca.pem ]; then
  export CHAI_CA_FILE="${CHAI_CA_FILE:-$PWD/certs/chai-ca.pem}"
fi
if [ -n "${CHAI_CA_FILE:-}" ]; then
  export NODE_EXTRA_CA_CERTS="${NODE_EXTRA_CA_CERTS:-$CHAI_CA_FILE}"
fi
mkdir -p .local/reports

# Only what is named here: no settings, servers or browser of yours, and the same
# permissions as .claude/settings.json. Anything else is refused, not asked.
exec claude -p "Run my job search with the run-job-search skill. AGENTS.md says how to move files." \
  --restricted --strict-mcp-config --mcp-config .mcp.json \
  --tools "Bash,Read,Write,Edit,Glob,Grep" --permission-mode dontAsk \
  --allowedTools "mcp__chai-mcp__*,Bash(chai-files),Edit(/.local/**)" \
  --disallowedTools "Edit(/.local/**/.*),Edit(/.local/**/[Cc][Ll][Aa][Uu][Dd][Ee]*.[Mm][Dd]),Edit(/.local/**/[Aa][Gg][Ee][Nn][Tt][Ssſ]*.[Mm][Dd])" \
  >".local/reports/$(date +%Y-%m-%d-%H%M).md"
