"""`openvox-speak` — synthesize text to audio via the local OpenVox server.

Usage:
    openvox-speak "hello world"
    openvox-speak "hello" --model omnivoice --voice English-Female-Avery --language en
    openvox-speak "from stdin" < input.txt
    openvox-speak "no audio" --no-play --out out.wav
    echo "streaming test" | openvox-speak --stream

Defaults to `play=True` so the server plays the result locally —
matches the user's verified workflow. Pass `--no-play` to silence
the server; pair with `--out` to write the WAV bytes to disk.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from typing import Sequence

from .. import OpenVox
from ..chunking import smart_chunk_text
from ..errors import OpenVoxError, ServerDown, VoiceNotFound
from ..synthesize import speak as sdk_speak, stream as sdk_stream


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="openvox-speak",
        description="Synthesize speech via OpenVox (local voice server).",
    )
    p.add_argument("text", nargs="?", help="Text to speak (reads from stdin if omitted)")
    p.add_argument("--model", default="supertonic-3",
                   help="Model id (default: supertonic-3)")
    p.add_argument("--voice", default="F4",
                   help="Voice id (default: F4 / Elena on supertonic-3)")
    p.add_argument("--language", default="en", help="Language code (default: en)")
    p.add_argument("--play", dest="play", action="store_true", default=True,
                   help="Have the server play the audio locally (default)")
    p.add_argument("--no-play", dest="play", action="store_false",
                   help="Don't play server-side; write file or return bytes")
    p.add_argument("--out", help="Write the WAV bytes to this file")
    p.add_argument("--stream", action="store_true",
                   help="Use streaming synthesis (lower latency)")
    p.add_argument("--speed", type=float, help="Top-level speed override (e.g. 1.1)")
    p.add_argument("--temperature", type=float, help="Sampling temperature")
    p.add_argument("--top-p", dest="top_p", type=float, help="Top-p sampling")
    p.add_argument("--repetition-penalty", type=float, help="Repetition penalty")
    p.add_argument("--cfg-weight", dest="cfg_weight", type=float, help="Classifier-free guidance weight")
    p.add_argument("--exaggeration", type=float, help="Exaggeration (model-specific)")
    p.add_argument("--seed", type=int, help="Random seed")
    p.add_argument("--auto-pick", action="store_true",
                   help="If voice is rejected, refetch and pick a valid replacement")
    p.add_argument("--base-url", default=os.environ.get("OPENVOX_BASE_URL"),
                   help="OpenVox server base URL (default: $OPENVOX_BASE_URL or http://127.0.0.1:9876)")
    p.add_argument("--quiet", action="store_true", help="Suppress non-error output")
    return p


def _collect_parameters(args: argparse.Namespace) -> dict:
    params = {}
    for key in ("temperature", "top_p", "repetition_penalty", "cfg_weight", "exaggeration", "seed"):
        val = getattr(args, key)
        if val is not None:
            params[key] = val
    return params


def _resolve_voice(vox: OpenVox, model: str, language: str, voice: str | None, *, quiet: bool) -> str:
    """Return the voice id to use.

    The CLI defaults --voice="F4" (Elena on supertonic-3). If the caller
    passes --model omnivoice (or any other model), F4 may be invalid —
    in that case we resolve dynamically: prefer presets, fall back to
    the first available voice. The --auto-pick flag is the recommended
    way to opt into that fallback for unknown voice ids; here we just
    look up by voice name when the id isn't recognized.
    """
    if voice:
        # Validate the requested voice exists on this model; if not, try
        # matching by name (e.g. user said --model omnivoice and we still
        # default to "Elena").
        voices = vox.voices(model, language=language)
        if any(v.id == voice for v in voices):
            return voice
        # Try matching by display name (Elena / Michael / etc.)
        named = next((v for v in voices if v.name.lower() == voice.lower()), None)
        if named is not None:
            if not quiet:
                print(f"openvox-speak: resolved {voice!r} -> {named.id} ({named.name}) "
                      f"on {model}", file=sys.stderr)
            return named.id
        # Last resort: fall back to first preset.
        presets = [v for v in voices if not v.is_cloned]
        chosen = presets[0] if presets else (voices[0] if voices else None)
        if chosen is None:
            raise OpenVoxError(
                f"No voices available for model={model} language={language}")
        if not quiet:
            print(f"openvox-speak: voice {voice!r} not found on {model}; "
                  f"falling back to first preset: {chosen.id} ({chosen.name})",
                  file=sys.stderr)
        return chosen.id
    voices = vox.voices(model, language=language)
    if not voices:
        raise OpenVoxError(f"No voices available for model={model} language={language}")
    presets = [v for v in voices if not v.is_cloned]
    chosen = presets[0] if presets else voices[0]
    if not quiet:
        kind = "preset" if not chosen.is_cloned else "cloned voice"
        print(f"openvox-speak: no --voice given, using first {kind}: "
              f"{chosen.id} ({chosen.name})", file=sys.stderr)
    return chosen.id


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    text = args.text
    if text is None:
        text = sys.stdin.read()
    if not text or not text.strip():
        print("openvox-speak: empty input", file=sys.stderr)
        return 2

    vox = OpenVox(base_url=args.base_url or "http://127.0.0.1:9876")
    if not vox.health():
        print(f"openvox-speak: server unreachable at {vox.base_url}; "
              f"continuing in text mode.", file=sys.stderr)
        if not args.quiet:
            print(text)
        return 0

    try:
        vox.load(args.model)
    except Exception as e:  # noqa: BLE001
        print(f"openvox-speak: load({args.model}) failed: {e}", file=sys.stderr)

    voice_id = _resolve_voice(vox, args.model, args.language, args.voice, quiet=args.quiet)
    parameters = _collect_parameters(args)

    try:
        if args.stream:
            _stream_to_out(vox, text, args, voice_id, parameters)
        else:
            wav = sdk_speak(
                vox, text,
                model=args.model, voice=voice_id, language=args.language,
                play=args.play, speed=args.speed, parameters=parameters or None,
                auto_pick=args.auto_pick,
            )
            _write_or_play(wav, args, text)
    except ServerDown as e:
        print(f"openvox-speak: server went away: {e}", file=sys.stderr)
        if not args.quiet:
            print(text)
        return 0
    except VoiceNotFound as e:
        print(f"openvox-speak: {e}", file=sys.stderr)
        return 3
    except OpenVoxError as e:
        print(f"openvox-speak: {e}", file=sys.stderr)
        return 1

    if not args.quiet and not args.play:
        print(f"openvox-speak: synthesized {len(wav) if not args.stream else 'streamed'} bytes", file=sys.stderr)
    return 0


def _write_or_play(wav: bytes, args: argparse.Namespace, text: str) -> None:
    if args.out:
        with open(args.out, "wb") as f:
            f.write(wav)
        if not args.quiet:
            print(f"openvox-speak: wrote {args.out} ({len(wav)} bytes)", file=sys.stderr)
        return
    if args.play:
        # Server already played; nothing more to do.
        return
    # No --out and --no-play: write to a temp file and let afplay handle it
    # (covers cases where the caller wants the bytes locally but on macOS).
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(wav)
        tmp = f.name
    try:
        if sys.platform == "darwin":
            os.system(f"afplay '{tmp}' >/dev/null 2>&1")
        elif sys.platform.startswith("linux"):
            os.system(f"aplay '{tmp}' >/dev/null 2>&1")
        else:
            print(f"openvox-speak: wrote {tmp} (no afplay/aplay on this platform)", file=sys.stderr)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _stream_to_out(vox: OpenVox, text: str, args: argparse.Namespace,
                   voice_id: str, parameters: dict) -> None:
    """Streaming path — concatenate chunks and write/play."""
    chunks = list(sdk_stream(
        vox, text, model=args.model, voice=voice_id,
        language=args.language, speed=args.speed, parameters=parameters or None,
    ))
    from ..synthesize import WAVConcatenator
    cat = WAVConcatenator()
    for c in chunks:
        cat.feed(c)
    wav = cat.finalize()
    _write_or_play(wav, args, text)


if __name__ == "__main__":
    raise SystemExit(main())