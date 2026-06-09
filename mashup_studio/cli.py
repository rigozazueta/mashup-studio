"""Command-line interface.

`mashup` with no arguments starts the natural-language chat (uses the Anthropic API).
Every deterministic operation is also exposed as a direct subcommand that makes
NO API calls at all — scan, pairs, compat, tempo, stage, measure, master, live.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import Config

BANNER = """\
Mashup Studio — natural-language house mash-ups
  /quit to exit, /reset to clear the conversation.
  Make sure Ableton Live is open with the AbletonOSC control surface enabled.
  (Tip: `mashup --help` lists API-free subcommands for scan/master/etc.)
"""


def chat(config: Config) -> int:
    if not config.anthropic_api_key:
        print("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and fill it in,\n"
              "or use the API-free subcommands (`mashup --help`).", file=sys.stderr)
        return 1
    from .agent import MashupAgent  # imported here so API-free commands don't need the SDK

    agent = MashupAgent(config, on_tool=lambda name, args: print(f"  ⚙ {name} {args}"))
    print(BANNER)
    try:
        while True:
            try:
                user = input("you> ").strip()
            except EOFError:
                break
            if not user:
                continue
            if user in ("/quit", "/exit"):
                break
            if user == "/reset":
                agent.reset()
                print("(conversation cleared)")
                continue
            try:
                reply = agent.chat(user)
            except KeyboardInterrupt:
                print("\n(interrupted)")
                continue
            except Exception as e:
                print(f"error: {e}", file=sys.stderr)
                continue
            print(f"\n{reply}\n")
    except KeyboardInterrupt:
        pass
    finally:
        agent.toolbox.close()
    return 0


# ---------- API-free subcommands ----------

def cmd_scan(config: Config, _args) -> int:
    from .stems import scan_library

    songs = scan_library(config.stem_library_dir)
    if not songs:
        print(f"No audio found in {config.stem_library_dir} — check STEM_LIBRARY_DIR in .env")
        return 1
    for s in songs:
        kinds = ", ".join(sorted({st.kind for st in s.stems}))
        print(f"  [{s.key or '??':>3} {s.bpm or '??':>5}bpm] {s.name}  ({kinds})")
    return 0


def cmd_pairs(config: Config, _args) -> int:
    from .camelot import check_compatibility
    from .stems import scan_library

    songs = [s for s in scan_library(config.stem_library_dir) if s.key]
    if len(songs) < 2:
        print("Need at least two songs with detected keys. Run `mashup scan` to see what was found.")
        return 1
    found = False
    for i, a in enumerate(songs):
        for b in songs[i + 1:]:
            c = check_compatibility(a.key, b.key)
            if c.compatible:
                found = True
                drift = abs((a.bpm or 0) - (b.bpm or 0))
                bpm_note = f", BPM gap {drift:g}" if a.bpm and b.bpm else ""
                print(f"  ✓ {a.name} ({a.key}) + {b.name} ({b.key}) — {c.relationship}{bpm_note}")
    if not found:
        print("No directly compatible pairs. Use `mashup compat KEY_A KEY_B` to see semitone shifts.")
    return 0


def cmd_compat(_config: Config, args) -> int:
    from .camelot import check_compatibility

    c = check_compatibility(args.key_a, args.key_b)
    print(f"  compatible: {c.compatible}")
    print(f"  {c.relationship}")
    if not c.compatible and c.semitone_shift:
        print(f"  fix: pitch the second track {c.semitone_shift:+d} semitones (clip > pitch_coarse)")
    return 0


def cmd_tempo(_config: Config, args) -> int:
    from .camelot import tempo_plan

    plan = tempo_plan(args.bpm_a, args.bpm_b, args.target)
    for k, v in plan.items():
        print(f"  {k}: {v}")
    return 0


def cmd_stage(config: Config, args) -> int:
    from .stems import find_song, scan_library, stage_stems

    songs = scan_library(config.stem_library_dir)
    selections = []
    for spec in args.selections:
        if ":" not in spec:
            print(f"Bad selection {spec!r} — use 'song name:stem', e.g. 'deep inside:vocals'", file=sys.stderr)
            return 1
        name, _, kind = spec.rpartition(":")
        song = find_song(songs, name)
        if song is None:
            print(f"No song matching {name!r}. Run `mashup scan` for names.", file=sys.stderr)
            return 1
        selections.append((song, kind.strip().lower()))
    instructions = stage_stems(config.stem_library_dir / "_MashupSession", selections)
    for inst in instructions:
        if "error" in inst:
            print(f"  ✗ {inst['error']}")
        else:
            print(f"  ✓ {inst['staged_file']}\n      → drag to {inst['drag_to']}")
    return 0


def cmd_measure(_config: Config, args) -> int:
    from .mastering import measure

    print(json.dumps(measure(Path(args.file).expanduser()), indent=2))
    return 0


def cmd_master(_config: Config, args) -> int:
    from .mastering import MasterSettings, master

    overrides = {
        "target_lufs": args.target_lufs,
        "low_shelf_db": args.warmth,
        "mud_cut_db": args.mud_cut,
        "presence_db": args.presence,
        "high_shelf_db": args.air,
        "comp_ratio": args.ratio,
        "comp_attack_ms": args.attack,
        "comp_release_ms": args.release,
        "ceiling_db": args.ceiling,
    }
    settings = MasterSettings.from_dict({k: v for k, v in overrides.items() if v is not None})
    result = master(
        Path(args.file).expanduser(),
        Path(args.output).expanduser() if args.output else None,
        settings,
    )
    print(f"  wrote: {result['output_file']}")
    print(f"  gain into limiter: {result['gain_into_limiter_db']} dB")
    print(f"  result: {result['result']['integrated_lufs']} LUFS, peak {result['result']['peak_dbfs']} dBFS")
    return 0


def cmd_live(config: Config, args) -> int:
    from .ableton import AbletonClient, AbletonError

    client = AbletonClient(config.ableton_host, config.ableton_send_port, config.ableton_receive_port)
    try:
        if args.live_command == "state":
            print(json.dumps(client.session_state(), indent=2))
        elif args.live_command == "tempo":
            if args.value is not None:
                client.set_tempo(float(args.value))
            print(f"  tempo: {client.get_tempo():g} bpm")
        elif args.live_command == "play":
            client.play()
        elif args.live_command == "stop":
            client.stop()
        elif args.live_command == "volume":
            client.set_volume(int(args.value), float(args.value2))
            print(f"  track {args.value} volume -> {args.value2} (0.85 = 0 dB)")
        elif args.live_command == "pitch":
            client.set_clip_pitch(int(args.value), int(args.value2), int(args.value3))
            print(f"  track {args.value} slot {args.value2} pitch -> {args.value3:+d} st")
        return 0
    except AbletonError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        client.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="mashup",
        description="House mash-up assistant. No subcommand = chat mode (Anthropic API). "
                    "All subcommands below run locally with NO API calls.",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("scan", help="List songs in the stem library with key/BPM/stems")
    sub.add_parser("pairs", help="List every harmonically compatible song pairing in the library")

    p = sub.add_parser("compat", help="Check two keys on the Camelot wheel")
    p.add_argument("key_a"); p.add_argument("key_b")

    p = sub.add_parser("tempo", help="Stretch plan to bring two BPMs together")
    p.add_argument("bpm_a", type=float); p.add_argument("bpm_b", type=float)
    p.add_argument("--target", type=float, default=None)

    p = sub.add_parser("stage", help="Stage stems for Ableton, e.g.: mashup stage 'deep inside:vocals' 'finally:drums'")
    p.add_argument("selections", nargs="+", metavar="'song:stem'")

    p = sub.add_parser("measure", help="Measure LUFS/peak of an audio file")
    p.add_argument("file")

    p = sub.add_parser("master", help="Master an audio file offline (EQ -> glue -> limiter, LUFS target)")
    p.add_argument("file")
    p.add_argument("--output", help="Output file (default: '<input> [mastered].wav')")
    p.add_argument("--target-lufs", type=float, dest="target_lufs", help="Loudness target (default -9)")
    p.add_argument("--warmth", type=float, help="Low shelf dB at 110 Hz (+ = warmer)")
    p.add_argument("--mud-cut", type=float, dest="mud_cut", help="Cut dB at 250 Hz (negative = cleaner)")
    p.add_argument("--presence", type=float, help="Bell dB at 3.5 kHz")
    p.add_argument("--air", type=float, help="High shelf dB at 10 kHz")
    p.add_argument("--ratio", type=float, help="Glue compressor ratio (default 1.8)")
    p.add_argument("--attack", type=float, help="Compressor attack ms (default 30)")
    p.add_argument("--release", type=float, help="Compressor release ms (default 150)")
    p.add_argument("--ceiling", type=float, help="Limiter ceiling dBFS (default -0.8)")

    p = sub.add_parser("live", help="Direct Ableton control: state | tempo [BPM] | play | stop | volume TRACK 0..1 | pitch TRACK SLOT SEMITONES")
    p.add_argument("live_command", choices=["state", "tempo", "play", "stop", "volume", "pitch"])
    p.add_argument("value", nargs="?", default=None)
    p.add_argument("value2", nargs="?", default=None)
    p.add_argument("value3", nargs="?", default=None)

    args = parser.parse_args()
    config = Config.from_env()

    handlers = {
        "scan": cmd_scan,
        "pairs": cmd_pairs,
        "compat": cmd_compat,
        "tempo": cmd_tempo,
        "stage": cmd_stage,
        "measure": cmd_measure,
        "master": cmd_master,
        "live": cmd_live,
    }
    if args.command is None:
        return chat(config)
    return handlers[args.command](config, args)


if __name__ == "__main__":
    sys.exit(main())
