from mashup_studio.camelot import check_compatibility, normalize_key, tempo_plan


def test_normalize_camelot_codes():
    assert normalize_key("8A") == "8A"
    assert normalize_key("12b") == "12B"
    assert normalize_key("8A - 124 - Artist") == "8A"


def test_normalize_key_names():
    assert normalize_key("A minor") == "8A"
    assert normalize_key("Am") == "8A"
    assert normalize_key("C major") == "8B"
    assert normalize_key("C") == "8B"
    assert normalize_key("F# minor") == "11A"
    assert normalize_key("Bb minor") == "3A"
    assert normalize_key("nonsense") is None


def test_same_key_compatible():
    c = check_compatibility("8A", "8A")
    assert c.compatible and c.semitone_shift == 0


def test_adjacent_compatible():
    assert check_compatibility("8A", "9A").compatible
    assert check_compatibility("1A", "12A").compatible  # wraps around the wheel


def test_relative_major_minor():
    assert check_compatibility("8A", "8B").compatible


def test_clash_suggests_shift():
    c = check_compatibility("8A", "10A")  # A minor vs B minor -> shift -2
    assert not c.compatible
    assert c.semitone_shift == -2


def test_tempo_plan():
    plan = tempo_plan(124, 120)
    assert plan["target_bpm"] == 124
    assert plan["track_a_stretch_pct"] == 0.0
    assert abs(plan["track_b_stretch_pct"] - 3.33) < 0.01
