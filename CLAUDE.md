# Project Instructions for AI Agents

This file provides instructions and context for AI coding agents working on this project.

<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:7510c1e2 -->
## Beads Issue Tracker

This project uses **bd (beads)** for issue tracking. Run `bd prime` to see full workflow context and commands.

### Quick Reference

```bash
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work
bd close <id>         # Complete work
```

### Rules

- Use `bd` for ALL task tracking — do NOT use TodoWrite, TaskCreate, or markdown TODO lists
- Run `bd prime` for detailed command reference and session close protocol
- Use `bd remember` for persistent knowledge — do NOT use MEMORY.md files

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/SYNC_CONCEPTS.md for details and anti-patterns.

## Session Completion

**When ending a work session**, you MUST complete ALL steps below. Work is NOT complete until `git push` succeeds.

**MANDATORY WORKFLOW:**

1. **File issues for remaining work** - Create issues for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **PUSH TO REMOTE** - This is MANDATORY:
   ```bash
   git pull --rebase
   git push
   git status  # MUST show "up to date with origin"
   ```
5. **Clean up** - Clear stashes, prune remote branches
6. **Verify** - All changes committed AND pushed
7. **Hand off** - Provide context for next session

**CRITICAL RULES:**
- Work is NOT complete until `git push` succeeds
- NEVER stop before pushing - that leaves work stranded locally
- NEVER say "ready to push when you are" - YOU must push
- If push fails, resolve and retry until it succeeds
<!-- END BEADS INTEGRATION -->


## Build & Test

```bash
# Install for development (editable)
pip install -e .

# Unit tests (in-process stdlib mock — no server needed)
python3 -m pytest tests/ -v

# Live integration tests against the running OpenVox server
OPENVOX_LIVE=1 python3 -m pytest tests/test_live.py -v

# Vendor the SDK into the Claude Code skill at ~/.claude/skills/openvox/
bash scripts/sync_to_skill.sh
```

## Architecture Overview

**OpenVox SDK** is a typed Python wrapper around the local OpenVox
HTTP API at `http://127.0.0.1:9876/v1`. Zero runtime dependencies —
stdlib (`urllib`, `json`, `base64`, `http.server`) only.

```
OpenVoxSDK/
├── openvox/
│   ├── client.py       # HTTP client: all 8 endpoints, 429 backoff, SSE parser
│   ├── synthesize.py   # speak() / stream() / WAVConcatenator
│   ├── chunking.py     # smart_chunk_text (CJK-aware, ported from OpenVox backend.py)
│   ├── clones.py       # clone discovery helpers
│   ├── models.py       # dataclasses: Model, Voice, Language, SpeechParams, StreamChunk
│   ├── errors.py       # typed exceptions: ServerDown, RateLimited, VoiceNotFound, ...
│   ├── constants.py    # verified API constants
│   └── cli/            # `openvox-speak`, `openvox-voices` console scripts
├── bin/                # direct shims (no install required)
├── scripts/
│   └── sync_to_skill.sh  # vendors openvox/ into ~/.claude/skills/openvox/
└── tests/
    ├── fake_server.py  # stdlib ThreadingHTTPServer mirroring the verified API
    └── test_*.py       # 35 unit tests + 9 live tests (OPENVOX_LIVE=1)
```

The companion **Claude Code skill** at `~/.claude/skills/openvox/`
ships a vendored copy of the `openvox/` package plus thin
`speak.py`/`voices.py` entrypoints. Update with `sync_to_skill.sh`
when the SDK changes.

## Conventions & Patterns

- **No runtime dependencies.** Stdlib only.
- **Errors are typed.** Catch `ServerDown` for graceful text fallback;
  other errors are programming bugs (`InvalidRequest`) or
  configuration mistakes (`VoiceNotFound`) — do not retry.
- **Voice clones are first-class.** A clone is just a voice id; the
  SDK's `cloned_voices()` / `find_voice()` make discovery ergonomic.
  Clones have no creation API — uploads happen in the OpenVox GUI.
- **Auto-chunking for long text.** `speak()` runs
  `smart_chunk_text()` (CJK-aware, ~40 words/chunk) before
  concatenating WAVs server-side. Don't pre-chunk manually.
- **The text reply is authoritative.** Audio is additive — when the
  server is unreachable, the caller should fall back to text, not
  block.
- **All `.md` docs are authored Michael Pay** (not Claude/AI),
  per the user's global CLAUDE.md instruction.
