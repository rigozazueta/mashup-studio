from pathlib import Path

from mashup_studio.stems import scan_library, find_song, stage_stems


def make_song(tmp_path: Path, folder: str, files: list[str]) -> None:
    d = tmp_path / folder
    d.mkdir()
    for f in files:
        (d / f).write_bytes(b"\x00fake-audio")


def test_scan_parses_mik_naming(tmp_path):
    make_song(tmp_path, "Deep Inside", [
        "8A - 124 - Hardrive - Deep Inside - Vocals.wav",
        "8A - 124 - Hardrive - Deep Inside - Instruments.wav",
        "8A - 124 - Hardrive - Deep Inside - Bass.wav",
        "8A - 124 - Hardrive - Deep Inside - Drums.wav",
    ])
    songs = scan_library(tmp_path)
    assert len(songs) == 1
    song = songs[0]
    assert song.key == "8A"
    assert song.bpm == 124
    assert sorted(s.kind for s in song.stems) == ["bass", "drums", "instruments", "vocals"]


def test_find_song_partial_match(tmp_path):
    make_song(tmp_path, "Finally (Stems)", ["9A - 122 - CeCe Peniston - Finally - Vocals.wav"])
    songs = scan_library(tmp_path)
    assert find_song(songs, "finally") is songs[0]
    assert find_song(songs, "missing") is None


def test_stage_stems_copies_and_instructs(tmp_path):
    make_song(tmp_path, "Deep Inside", ["8A - 124 - Hardrive - Deep Inside - Vocals.wav"])
    songs = scan_library(tmp_path)
    session = tmp_path / "_MashupSession"
    instructions = stage_stems(session, [(songs[0], "vocals")])
    assert len(instructions) == 1
    staged = Path(instructions[0]["staged_file"])
    assert staged.exists()
    assert "Stem 1" in instructions[0]["drag_to"]
    assert "[8A 124bpm]" in staged.name


def test_stage_stems_missing_kind(tmp_path):
    make_song(tmp_path, "Deep Inside", ["8A - 124 - Hardrive - Deep Inside - Vocals.wav"])
    songs = scan_library(tmp_path)
    instructions = stage_stems(tmp_path / "s", [(songs[0], "drums")])
    assert "error" in instructions[0]
