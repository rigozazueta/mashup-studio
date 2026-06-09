"""Camelot wheel harmonic-mixing helpers.

Mixed In Key labels songs with Camelot codes (1A-12A minor, 1B-12B major).
Two songs blend cleanly when their codes are identical, one number apart on
the same letter, or the same number on the other letter (relative major/minor).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Camelot code -> (musical key name, semitone pitch class of the tonic)
CAMELOT_TO_KEY: dict[str, tuple[str, int]] = {
    "1A": ("Ab minor", 8), "2A": ("Eb minor", 3), "3A": ("Bb minor", 10),
    "4A": ("F minor", 5), "5A": ("C minor", 0), "6A": ("G minor", 7),
    "7A": ("D minor", 2), "8A": ("A minor", 9), "9A": ("E minor", 4),
    "10A": ("B minor", 11), "11A": ("F# minor", 6), "12A": ("Db minor", 1),
    "1B": ("B major", 11), "2B": ("F# major", 6), "3B": ("Db major", 1),
    "4B": ("Ab major", 8), "5B": ("Eb major", 3), "6B": ("Bb major", 10),
    "7B": ("F major", 5), "8B": ("C major", 0), "9B": ("G major", 7),
    "10B": ("D major", 2), "11B": ("A major", 9), "12B": ("E major", 4),
}

_NOTE_TO_PC = {
    "C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3, "E": 4, "F": 5,
    "F#": 6, "GB": 6, "G": 7, "G#": 8, "AB": 8, "A": 9, "A#": 10, "BB": 10, "B": 11,
}

_KEY_TO_CAMELOT = {}
for code, (name, _pc) in CAMELOT_TO_KEY.items():
    note, quality = name.split()
    _KEY_TO_CAMELOT[(_NOTE_TO_PC[note.upper()], quality == "minor")] = code

_CAMELOT_RE = re.compile(r"\b(1[0-2]|[1-9])\s*([AB])\b", re.IGNORECASE)
_KEYNAME_RE = re.compile(r"\b([A-Ga-g][#b]?)\s*(maj(?:or)?|min(?:or)?|m\b)?", re.IGNORECASE)


def normalize_key(text: str) -> str | None:
    """Parse '8A', 'Am', 'A minor', 'F# major' etc. into a Camelot code, or None."""
    text = text.strip()
    m = _CAMELOT_RE.search(text)
    if m:
        return f"{int(m.group(1))}{m.group(2).upper()}"
    m = _KEYNAME_RE.match(text)
    if m:
        pc = _NOTE_TO_PC.get(m.group(1).upper())
        if pc is None:
            return None
        quality = (m.group(2) or "").lower()
        # Bare note name ("A") -> assume major; "m"/"min"/"minor" -> minor
        is_minor = quality.startswith("m") and not quality.startswith("maj")
        return _KEY_TO_CAMELOT.get((pc, is_minor))
    return None


@dataclass
class Compatibility:
    compatible: bool
    relationship: str
    semitone_shift: int  # shift to apply to track B to match track A's key (0 if already blendable)


def check_compatibility(key_a: str, key_b: str) -> Compatibility:
    """Camelot-wheel compatibility between two keys (camelot codes or key names)."""
    a, b = normalize_key(key_a), normalize_key(key_b)
    if a is None or b is None:
        return Compatibility(False, f"could not parse key(s): {key_a!r}, {key_b!r}", 0)

    num_a, let_a = int(a[:-1]), a[-1]
    num_b, let_b = int(b[:-1]), b[-1]
    pc_a, pc_b = CAMELOT_TO_KEY[a][1], CAMELOT_TO_KEY[b][1]

    if a == b:
        return Compatibility(True, "same key — perfect blend", 0)
    if let_a == let_b and (num_a - num_b) % 12 in (1, 11):
        return Compatibility(True, "adjacent on the Camelot wheel (+/-1) — energy-compatible blend", 0)
    if num_a == num_b and let_a != let_b:
        return Compatibility(True, "relative major/minor — clean blend", 0)

    # Not directly compatible: compute the smallest pitch shift that lands B on A's tonic.
    shift = (pc_a - pc_b) % 12
    if shift > 6:
        shift -= 12
    return Compatibility(
        False,
        f"{a} ({CAMELOT_TO_KEY[a][0]}) vs {b} ({CAMELOT_TO_KEY[b][0]}) clash — "
        f"shift the second track {shift:+d} semitones to match",
        shift,
    )


def tempo_plan(bpm_a: float, bpm_b: float, target_bpm: float | None = None) -> dict:
    """Stretch percentages to bring two tracks to a common tempo (default: track A's BPM)."""
    target = target_bpm or bpm_a
    return {
        "target_bpm": target,
        "track_a_stretch_pct": round((target / bpm_a - 1) * 100, 2),
        "track_b_stretch_pct": round((target / bpm_b - 1) * 100, 2),
        "note": "Within +/-6% Ableton's warp is transparent; beyond ~8% expect artifacts on full stems.",
    }
