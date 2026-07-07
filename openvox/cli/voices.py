"""`openvox-voices` — discover models, languages, voices, and clones.

Usage:
    openvox-voices                         # all models + voice counts
    openvox-voices --model omnivoice       # voices for one model
    openvox-voices --model omnivoice --language en
    openvox-voices --clones                # only user-uploaded cloned voices
    openvox-voices --json                  # machine-readable output
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Sequence

from .. import OpenVox
from ..clones import cloned_voices
from ..errors import OpenVoxError


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="openvox-voices",
        description="List models, voices, languages, and cloned voices from OpenVox.",
    )
    p.add_argument("--model", help="Filter by model id")
    p.add_argument("--language", help="Filter voices by language code (requires --model)")
    p.add_argument("--clones", action="store_true", help="Show only cloned voices (requires --model)")
    p.add_argument("--languages", action="store_true", help="Show languages for a model instead of voices")
    p.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON")
    p.add_argument("--base-url", default=os.environ.get("OPENVOX_BASE_URL"),
                   help="OpenVox server base URL")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    vox = OpenVox(base_url=args.base_url or "http://127.0.0.1:9876")

    if not vox.health():
        print(f"openvox-voices: server unreachable at {vox.base_url}", file=sys.stderr)
        return 1

    try:
        models = vox.models()
    except Exception as e:  # noqa: BLE001
        print(f"openvox-voices: failed to list models: {e}", file=sys.stderr)
        return 1

    if args.languages and not args.model:
        print("openvox-voices: --languages requires --model", file=sys.stderr)
        return 2

    if args.as_json:
        out = _render_json(vox, models, args)
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    out_lines = _render_human(vox, models, args)
    sys.stdout.write("\n".join(out_lines) + "\n")
    return 0


def _render_json(vox: OpenVox, models, args: argparse.Namespace):
    """Render the requested view as a JSON-serializable dict."""
    payload: dict = {"models": []}
    for m in models:
        entry = {
            "id": m.id,
            "display_name": m.display_name,
            "voice_count": m.voice_count,
            "supports_streaming": m.supports_streaming,
        }
        if args.model and m.id != args.model:
            continue
        if args.languages:
            entry["languages"] = [
                {"code": l.code, "name": l.name, "voice_count": l.voice_count}
                for l in vox.languages(m.id)
            ]
        else:
            voices = _select_voices(vox, m.id, args)
            entry["voices"] = [
                {"id": v.id, "name": v.name, "gender": v.gender, "language": v.language,
                 "tags": list(v.tags), "is_cloned": v.is_cloned}
                for v in voices
            ]
        payload["models"].append(entry)
    return payload


def _render_human(vox: OpenVox, models, args: argparse.Namespace) -> list[str]:
    lines: list[str] = []
    shown_models = [m for m in models if not args.model or m.id == args.model]
    if not shown_models:
        lines.append(f"No model matches --model={args.model}")
        return lines

    for m in shown_models:
        lines.append(f"{m.id} — {m.display_name} ({m.voice_count} voices, "
                     f"streaming={'yes' if m.supports_streaming else 'no'})")
        if args.languages:
            for l in vox.languages(m.id):
                lines.append(f"  {l.code:<6} {l.name:<22} voices={l.voice_count}")
        else:
            voices = _select_voices(vox, m.id, args)
            if args.language:
                lines.append(f"  language={args.language}:")
            for v in voices:
                tags = "[" + ",".join(v.tags) + "]" if v.tags else ""
                gender = v.gender or "?"
                lang = v.language or "?"
                clone_marker = " [CLONE]" if v.is_cloned else ""
                lines.append(f"  {v.id:<48} {v.name:<20} {gender:<8} {lang:<14}{tags}{clone_marker}")
    return lines


def _select_voices(vox: OpenVox, model_id: str, args: argparse.Namespace):
    if args.clones:
        return cloned_voices(vox, model_id)
    if args.language:
        return vox.voices(model_id, language=args.language)
    return vox.voices(model_id)


if __name__ == "__main__":
    raise SystemExit(main())