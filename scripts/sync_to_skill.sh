#!/usr/bin/env bash
# sync_to_skill.sh — vendor the OpenVox SDK into ~/.claude/skills/openvox/
#
# Copies the `openvox/` package and the SDK's CLI scripts into the
# skill directory so the skill is self-contained. Run this from the
# OpenVoxSDK repo after editing the SDK.
#
# Usage:
#   bash scripts/sync_to_skill.sh                # default location
#   SKILL_DIR=~/.claude/skills/openvox bash scripts/sync_to_skill.sh
#
# Idempotent — rsync-style: removes the vendored openvox/ first so
# deletions in the source propagate.

set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SKILL_DIR="${SKILL_DIR:-$HOME/.claude/skills/openvox}"
SKILL_SCRIPTS="$SKILL_DIR/scripts"

if [[ ! -d "$REPO/openvox" ]]; then
  echo "sync_to_skill.sh: no openvox/ package in $REPO" >&2
  exit 1
fi

if [[ ! -d "$SKILL_DIR" ]]; then
  echo "sync_to_skill.sh: skill directory not found at $SKILL_DIR" >&2
  echo "Create it first (mkdir -p $SKILL_DIR/scripts)" >&2
  exit 1
fi

mkdir -p "$SKILL_SCRIPTS"

# Wipe and re-copy the vendored package so deletions propagate.
if [[ -d "$SKILL_SCRIPTS/openvox" ]]; then
  rm -rf "$SKILL_SCRIPTS/openvox"
fi

cp -R "$REPO/openvox" "$SKILL_SCRIPTS/openvox"

# Touch __pycache__ so importers don't see a half-copied tree (cosmetic).
touch "$SKILL_SCRIPTS/openvox/__init__.py"

echo "sync_to_skill.sh: vendored $REPO/openvox -> $SKILL_SCRIPTS/openvox"

# Sanity-check the vendored copy.
if "$SKILL_DIR/scripts/voices.py" --json >/dev/null 2>&1; then
  echo "sync_to_skill.sh: vendored copy passes --json sanity check"
else
  echo "sync_to_skill.sh: WARNING vendored copy failed sanity check; check $SKILL_DIR/scripts/" >&2
fi