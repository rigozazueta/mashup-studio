"""Mixed In Key stem library: scan exported stem folders, parse key/BPM, stage files for Ableton.

Mixed In Key's stem export writes one folder per song containing four files
(Vocals / Instruments / Bass / Drums), and its filename template usually embeds
the Camelot key and BPM, e.g. ``8A - 124 - Artist - Title - Vocals.wav``.
We parse the filename first and fall back to audio metadata tags.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .camelot import normalize_key

AUDIO_EXTS = {".wav", ".aiff", ".aif", ".flac", ".mp3", ".m4a", ".ogg"}
STEM_KINDS = ("vocals", "instruments", "instrumental", "bass", "drums", "melody", "music", "other")

_BPM_RE = re.compile(r"\b(\d{2,3})(?:\.\d+)?\s*bpm\b|\b(6[0-9]|[7-9][0-9]|1[0-9]{2})\b")
_CAMELOT_IN_NAME_RE = re.compile(r"\b(1[0-2]|[1-9])([AB])\b", re.IGNORECASE)


@dataclass
class Stem:
    path: Path
    kind: str  # vocals / instruments / bass / drums / other


@dataclass
class Song:
    name: str
    folder: Path
    key: str | None = None  # Camelot code
    bpm: float | None = None
    stems: list[Stem] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "folder": str(self.folder),
            "key": self.key,
            "bpm": self.bpm,
            "stems": [{"kind": s.kind, "file": str(s.path)} for s in self.stems],
        }


def _classify_stem(filename: str) -> str:
    low = filename.lower()
    for kind in STEM_KINDS:
        if kind in low:
            return {"instrumental": "instruments", "music": "instruments", "melody": "instruments"}.get(kind, kind)
    return "other"


def _parse_key_bpm_from_name(name: str) -> tuple[str | None, float | None]:
    key = None
    m = _CAMELOT_IN_NAME_RE.search(name)
    if m:
        key = normalize_key(m.group(0))
    bpm = None
    m = _BPM_RE.search(name)
    if m:
        value = m.group(1) or m.group(2)
        if value:
            candidate = float(value)
            if 60 <= candidate <= 200:
                bpm = candidate
    return key, bpm


def _read_tags(path: Path) -> tuple[str | None, float | None]:
    """Fall back to metadata tags (Mixed In Key writes initialkey/bpm to many formats)."""
    try:
        import mutagen
        audio = mutagen.File(path, easy=True)
        if audio is None or not audio.tags:
            return None, None
        key = None
        bpm = None
        for tag in ("initialkey", "key", "TKEY"):
            values = audio.tags.get(tag)
            if values:
                key = normalize_key(str(values[0]))
                break
        for tag in ("bpm", "TBPM"):
            values = audio.tags.get(tag)
            if values:
                try:
                    bpm = float(str(values[0]))
                except ValueError:
                    pass
                break
        return key, bpm
    except Exception:
        return None, None


def scan_library(library_dir: Path) -> list[Song]:
    """Group audio files in the library into songs (one MIK export folder = one song)."""
    songs: list[Song] = []
    if not library_dir.exists():
        return songs

    for folder in sorted(p for p in library_dir.iterdir() if p.is_dir()):
        files = sorted(f for f in folder.iterdir() if f.suffix.lower() in AUDIO_EXTS)
        if not files:
            continue
        song = Song(name=folder.name, folder=folder)
        for f in files:
            song.stems.append(Stem(path=f, kind=_classify_stem(f.stem)))
            if song.key is None or song.bpm is None:
                key, bpm = _parse_key_bpm_from_name(f.stem)
                if key is None and bpm is None:
                    key, bpm = _read_tags(f)
                song.key = song.key or key
                song.bpm = song.bpm or bpm
        songs.append(song)

    # Loose files directly in the library root (e.g. downloaded Suno clips) — one "song" each.
    for f in sorted(p for p in library_dir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS):
        key, bpm = _parse_key_bpm_from_name(f.stem)
        songs.append(Song(name=f.stem, folder=library_dir, key=key, bpm=bpm, stems=[Stem(f, _classify_stem(f.stem))]))
    return songs


def find_song(songs: list[Song], query: str) -> Song | None:
    q = query.lower()
    exact = [s for s in songs if s.name.lower() == q]
    if exact:
        return exact[0]
    partial = [s for s in songs if q in s.name.lower()]
    return partial[0] if partial else None


def stage_stems(
    session_dir: Path,
    selections: list[tuple[Song, str]],
) -> list[dict]:
    """Copy (song, stem_kind) selections into the session folder with clear names.

    Returns drag-in instructions: which staged file goes to which Ableton track.
    """
    session_dir.mkdir(parents=True, exist_ok=True)
    instructions = []
    for i, (song, kind) in enumerate(selections, start=1):
        stem = next((s for s in song.stems if s.kind == kind), None)
        if stem is None:
            instructions.append({"error": f"{song.name} has no '{kind}' stem"})
            continue
        key = song.key or "??"
        bpm = f"{song.bpm:g}" if song.bpm else "??"
        dest = session_dir / f"{i:02d} [{key} {bpm}bpm] {song.name} - {kind}{stem.path.suffix}"
        shutil.copy2(stem.path, dest)
        instructions.append({
            "staged_file": str(dest),
            "drag_to": f"Ableton track 'Stem {i}', first empty clip slot",
            "source_key": song.key,
            "source_bpm": song.bpm,
        })
    return instructions
