"""The natural-language brain: a Claude tool-use agent wired to the stem library,
Ableton Live, Suno, and the mastering engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from anthropic import Anthropic

from .ableton import AbletonClient, AbletonError
from .camelot import check_compatibility, tempo_plan
from .config import Config
from .mastering import MasterSettings, master, measure
from .stems import find_song, scan_library, stage_stems
from .suno import SunoClient, SunoError

SYSTEM_PROMPT = """\
You are Mashup Studio, an expert house-music mash-up and mastering engineer embedded in the
user's workflow. You control a real Ableton Live set over OSC, a library of Mixed In Key stem
exports, a Suno generation client, and an offline mastering engine — all via your tools.

Workflow knowledge:
- Harmonic mixing: use the Camelot wheel (check_compatibility). Same code, +/-1 same letter, or
  relative major/minor blend cleanly. Otherwise propose a semitone shift (apply with set_clip_pitch)
  or pick a different pairing.
- Tempo: house lives around 120-128 BPM. Keep stretches within ~+/-6% per stem when possible.
  Set the project tempo once (set_tempo) and let Ableton's warping do the rest; warping must be ON
  for staged clips (set_clip_warping).
- Ableton can't load files remotely: stage_stems copies chosen stems into the session folder and
  returns drag-in instructions. Relay those instructions clearly, then verify with get_session_state
  / clip queries once the user says they've dragged them in.
- Template set layout: tracks "Stem 1".."Stem 8", each with EQ Eight (device 0) and Compressor
  (device 1). Master track has Glue Compressor and Limiter. Use list_devices/get_device_parameters
  to discover the actual parameter indices before setting them — never guess indices.
- Mixing moves for glue: high-pass everything that isn't bass; carve 200-400 Hz where vocal and
  instrumental fight; sidechain feel via compressor attack/release; keep stem levels conservative
  (Live volume 0.85 = 0 dB).
- Device parameter values over OSC are Live's raw values within the min/max you read back. Read
  first, compute the value, set, then read again to confirm. Report what you changed in dB/ms/ratio
  terms the user understands.
- Mastering is offline: the user bounces/exports a mix to a file, then you run master_audio with
  settings derived from their words (e.g. "warmer" -> low_shelf_db +1.5, "less muddy" ->
  mud_cut_db -2, "louder/club ready" -> target_lufs -8, "don't squash" -> slower attack, lower ratio).
  Always measure_audio first and report before/after LUFS and peak.

Behavior:
- Be a decisive engineer: pick good defaults, state them, and act. Ask only when a choice is truly
  the user's call (which song pairing, which vocal).
- Confirm destructive or irreversible actions (overwriting files) before doing them.
- After acting, summarize what changed in musical terms, not OSC addresses.
"""

TOOLS: list[dict] = [
    {
        "name": "scan_stem_library",
        "description": "Scan the Mixed In Key stem library and list every song with its Camelot key, BPM, and available stems (vocals/instruments/bass/drums). Call this first in a session and after Suno downloads.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "check_compatibility",
        "description": "Check harmonic compatibility of two keys on the Camelot wheel and get the semitone shift needed if they clash. Accepts Camelot codes (8A) or key names (A minor).",
        "input_schema": {
            "type": "object",
            "properties": {
                "key_a": {"type": "string"},
                "key_b": {"type": "string"},
            },
            "required": ["key_a", "key_b"],
            "additionalProperties": False,
        },
    },
    {
        "name": "tempo_plan",
        "description": "Compute the stretch percentages required to bring two BPMs to a common target tempo.",
        "input_schema": {
            "type": "object",
            "properties": {
                "bpm_a": {"type": "number"},
                "bpm_b": {"type": "number"},
                "target_bpm": {"type": "number", "description": "Optional; defaults to bpm_a"},
            },
            "required": ["bpm_a", "bpm_b"],
            "additionalProperties": False,
        },
    },
    {
        "name": "stage_stems",
        "description": "Copy chosen stems into the _MashupSession folder with key/BPM-stamped names and return per-file drag-in instructions for the Ableton template tracks.",
        "input_schema": {
            "type": "object",
            "properties": {
                "selections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "song": {"type": "string", "description": "Song name (or unique substring) from scan_stem_library"},
                            "stem": {"type": "string", "enum": ["vocals", "instruments", "bass", "drums", "other"]},
                        },
                        "required": ["song", "stem"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["selections"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_session_state",
        "description": "Read the live Ableton session: tempo, track names, per-track device chains, and volumes.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "set_tempo",
        "description": "Set the Ableton project tempo in BPM.",
        "input_schema": {
            "type": "object",
            "properties": {"bpm": {"type": "number"}},
            "required": ["bpm"],
            "additionalProperties": False,
        },
    },
    {
        "name": "transport",
        "description": "Start or stop Ableton playback, or fire a scene or an individual clip.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["play", "stop", "fire_scene", "fire_clip", "stop_clip"]},
                "track_index": {"type": "integer"},
                "slot_index": {"type": "integer"},
                "scene_index": {"type": "integer"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_mixer",
        "description": "Set track mixer values in Ableton. volume is Live-normalized 0..1 (0.85 = 0 dB); pan is -1..1; send_value is 0..1.",
        "input_schema": {
            "type": "object",
            "properties": {
                "track_index": {"type": "integer"},
                "volume": {"type": "number"},
                "pan": {"type": "number"},
                "send_index": {"type": "integer"},
                "send_value": {"type": "number"},
                "mute": {"type": "boolean"},
                "solo": {"type": "boolean"},
            },
            "required": ["track_index"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_clip",
        "description": "Adjust a clip in Ableton: enable/disable warping and/or set coarse pitch in semitones (for key matching).",
        "input_schema": {
            "type": "object",
            "properties": {
                "track_index": {"type": "integer"},
                "slot_index": {"type": "integer"},
                "warping": {"type": "boolean"},
                "pitch_semitones": {"type": "integer"},
            },
            "required": ["track_index", "slot_index"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_devices",
        "description": "List the device chain on an Ableton track (e.g. ['EQ Eight', 'Compressor']).",
        "input_schema": {
            "type": "object",
            "properties": {"track_index": {"type": "integer"}},
            "required": ["track_index"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_device_parameters",
        "description": "List every parameter of a device on a track with its index, current value, min, and max. ALWAYS call this before set_device_parameter to find the right index and range.",
        "input_schema": {
            "type": "object",
            "properties": {
                "track_index": {"type": "integer"},
                "device_index": {"type": "integer"},
            },
            "required": ["track_index", "device_index"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_device_parameter",
        "description": "Set one device parameter in Ableton (compressor threshold/ratio/attack/release, EQ band gain/freq, limiter ceiling, etc.) using the index and value range from get_device_parameters.",
        "input_schema": {
            "type": "object",
            "properties": {
                "track_index": {"type": "integer"},
                "device_index": {"type": "integer"},
                "parameter_index": {"type": "integer"},
                "value": {"type": "number"},
            },
            "required": ["track_index", "device_index", "parameter_index", "value"],
            "additionalProperties": False,
        },
    },
    {
        "name": "suno_generate",
        "description": "Generate a sound with Suno (riser, FX bed, topline, vocal chop source, percussion loop...) and download it into the stem library. Takes minutes; tell the user it's running.",
        "input_schema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "What to generate, musically specific (include BPM and key!)"},
                "style": {"type": "string", "description": "Style tags, e.g. 'deep house, analog, 124 bpm'"},
                "instrumental": {"type": "boolean", "default": True},
                "title": {"type": "string"},
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "measure_audio",
        "description": "Measure an audio file: integrated LUFS, peak dBFS, duration, sample rate.",
        "input_schema": {
            "type": "object",
            "properties": {"file": {"type": "string"}},
            "required": ["file"],
            "additionalProperties": False,
        },
    },
    {
        "name": "master_audio",
        "description": "Render the offline mastering chain (HPF -> shelves/cuts -> glue compressor -> limiter with LUFS targeting) to a new file. Omitted settings use transparent house-master defaults.",
        "input_schema": {
            "type": "object",
            "properties": {
                "input_file": {"type": "string"},
                "output_file": {"type": "string", "description": "Optional; defaults to '<input> [mastered].wav'"},
                "settings": {
                    "type": "object",
                    "description": "Partial overrides of the mastering chain",
                    "properties": {
                        "highpass_hz": {"type": "number"},
                        "low_shelf_hz": {"type": "number"},
                        "low_shelf_db": {"type": "number"},
                        "mud_cut_hz": {"type": "number"},
                        "mud_cut_db": {"type": "number"},
                        "presence_hz": {"type": "number"},
                        "presence_db": {"type": "number"},
                        "high_shelf_hz": {"type": "number"},
                        "high_shelf_db": {"type": "number"},
                        "comp_threshold_db": {"type": "number"},
                        "comp_ratio": {"type": "number"},
                        "comp_attack_ms": {"type": "number"},
                        "comp_release_ms": {"type": "number"},
                        "target_lufs": {"type": "number"},
                        "ceiling_db": {"type": "number"},
                    },
                    "additionalProperties": False,
                },
            },
            "required": ["input_file"],
            "additionalProperties": False,
        },
    },
]


class Toolbox:
    """Executes tool calls; lazily connects to Ableton/Suno so the rest works without them."""

    def __init__(self, config: Config):
        self.config = config
        self._ableton: AbletonClient | None = None
        self._songs = []

    @property
    def ableton(self) -> AbletonClient:
        if self._ableton is None:
            self._ableton = AbletonClient(
                self.config.ableton_host,
                self.config.ableton_send_port,
                self.config.ableton_receive_port,
            )
        return self._ableton

    def close(self) -> None:
        if self._ableton is not None:
            self._ableton.close()

    # Each handler returns a JSON-serializable result.

    def scan_stem_library(self) -> Any:
        self._songs = scan_library(self.config.stem_library_dir)
        if not self._songs:
            return {"songs": [], "note": f"No audio found in {self.config.stem_library_dir} — check STEM_LIBRARY_DIR."}
        return {"songs": [s.to_dict() for s in self._songs]}

    def check_compatibility(self, key_a: str, key_b: str) -> Any:
        c = check_compatibility(key_a, key_b)
        return {"compatible": c.compatible, "relationship": c.relationship, "semitone_shift": c.semitone_shift}

    def tempo_plan(self, bpm_a: float, bpm_b: float, target_bpm: float | None = None) -> Any:
        return tempo_plan(bpm_a, bpm_b, target_bpm)

    def stage_stems(self, selections: list[dict]) -> Any:
        if not self._songs:
            self._songs = scan_library(self.config.stem_library_dir)
        resolved = []
        for sel in selections:
            song = find_song(self._songs, sel["song"])
            if song is None:
                return {"error": f"No song matching {sel['song']!r}. Run scan_stem_library and use the listed names."}
            resolved.append((song, sel["stem"]))
        session_dir = self.config.stem_library_dir / "_MashupSession"
        return {"instructions": stage_stems(session_dir, resolved), "session_folder": str(session_dir)}

    def get_session_state(self) -> Any:
        return self.ableton.session_state()

    def set_tempo(self, bpm: float) -> Any:
        self.ableton.set_tempo(bpm)
        return {"tempo": self.ableton.get_tempo()}

    def transport(self, action: str, track_index: int = 0, slot_index: int = 0, scene_index: int = 0) -> Any:
        a = self.ableton
        if action == "play":
            a.play()
        elif action == "stop":
            a.stop()
        elif action == "fire_scene":
            a.fire_scene(scene_index)
        elif action == "fire_clip":
            a.fire_clip(track_index, slot_index)
        elif action == "stop_clip":
            a.stop_clip(track_index, slot_index)
        return {"ok": True, "action": action}

    def set_mixer(self, track_index: int, volume: float | None = None, pan: float | None = None,
                  send_index: int | None = None, send_value: float | None = None,
                  mute: bool | None = None, solo: bool | None = None) -> Any:
        a = self.ableton
        if volume is not None:
            a.set_volume(track_index, volume)
        if pan is not None:
            a.set_pan(track_index, pan)
        if send_index is not None and send_value is not None:
            a.set_send(track_index, send_index, send_value)
        if mute is not None:
            a.set_mute(track_index, mute)
        if solo is not None:
            a.set_solo(track_index, solo)
        return {"ok": True, "track_index": track_index}

    def set_clip(self, track_index: int, slot_index: int, warping: bool | None = None,
                 pitch_semitones: int | None = None) -> Any:
        if warping is not None:
            self.ableton.set_clip_warping(track_index, slot_index, warping)
        if pitch_semitones is not None:
            self.ableton.set_clip_pitch(track_index, slot_index, pitch_semitones)
        return {"ok": True}

    def list_devices(self, track_index: int) -> Any:
        return {"devices": self.ableton.get_devices(track_index)}

    def get_device_parameters(self, track_index: int, device_index: int) -> Any:
        return {"parameters": self.ableton.get_device_parameters(track_index, device_index)}

    def set_device_parameter(self, track_index: int, device_index: int, parameter_index: int, value: float) -> Any:
        self.ableton.set_device_parameter(track_index, device_index, parameter_index, value)
        params = self.ableton.get_device_parameters(track_index, device_index)
        confirmed = params[parameter_index] if parameter_index < len(params) else None
        return {"ok": True, "confirmed": confirmed}

    def suno_generate(self, prompt: str, style: str = "", instrumental: bool = True, title: str = "") -> Any:
        client = SunoClient(
            self.config.suno_base_url,
            self.config.suno_api_key,
            self.config.stem_library_dir / "suno",
        )
        return {"clips": client.generate(prompt, style=style, instrumental=instrumental, title=title)}

    def measure_audio(self, file: str) -> Any:
        return measure(Path(file).expanduser())

    def master_audio(self, input_file: str, output_file: str | None = None, settings: dict | None = None) -> Any:
        return master(
            Path(input_file).expanduser(),
            Path(output_file).expanduser() if output_file else None,
            MasterSettings.from_dict(settings or {}),
        )

    def dispatch(self, name: str, tool_input: dict) -> tuple[str, bool]:
        """Run a tool; returns (json_result, is_error)."""
        handler: Callable | None = getattr(self, name, None)
        if handler is None:
            return json.dumps({"error": f"unknown tool {name}"}), True
        try:
            return json.dumps(handler(**tool_input), default=str), False
        except (AbletonError, SunoError, FileNotFoundError, ValueError) as e:
            return json.dumps({"error": str(e)}), True
        except Exception as e:  # surface anything else to the model so it can adapt
            return json.dumps({"error": f"{type(e).__name__}: {e}"}), True


class MashupAgent:
    def __init__(self, config: Config, on_tool: Callable[[str, dict], None] | None = None):
        self.config = config
        self.client = Anthropic(api_key=config.anthropic_api_key or None)
        self.toolbox = Toolbox(config)
        self.messages: list[dict] = []
        self.on_tool = on_tool or (lambda name, args: None)

    def reset(self) -> None:
        self.messages = []

    def chat(self, user_text: str) -> str:
        """One user turn: runs the tool loop until Claude finishes, returns the final text."""
        self.messages.append({"role": "user", "content": user_text})
        final_text: list[str] = []

        while True:
            response = self.client.messages.create(
                model=self.config.anthropic_model,
                max_tokens=16000,
                thinking={"type": "adaptive"},
                system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
                tools=TOOLS,
                messages=self.messages,
            )
            self.messages.append({"role": "assistant", "content": response.content})

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            for block in response.content:
                if block.type == "text" and block.text.strip():
                    final_text.append(block.text)

            if response.stop_reason == "pause_turn":
                continue
            if not tool_uses or response.stop_reason != "tool_use":
                break

            results = []
            for tool in tool_uses:
                self.on_tool(tool.name, tool.input)
                result_json, is_error = self.toolbox.dispatch(tool.name, dict(tool.input))
                results.append({
                    "type": "tool_result",
                    "tool_use_id": tool.id,
                    "content": result_json,
                    "is_error": is_error,
                })
            self.messages.append({"role": "user", "content": results})

        return "\n\n".join(final_text)
