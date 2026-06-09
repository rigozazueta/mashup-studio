import numpy as np
import pytest

soundfile = pytest.importorskip("soundfile")
pytest.importorskip("pedalboard")
pytest.importorskip("pyloudnorm")

from mashup_studio.mastering import MasterSettings, master, measure


@pytest.fixture
def mix_file(tmp_path):
    sr = 44100
    t = np.linspace(0, 4, sr * 4)
    # bass + kick-ish thump + hats so the meter has broadband content
    audio = (
        0.15 * np.sin(2 * np.pi * 55 * t)
        + 0.1 * np.sin(2 * np.pi * 220 * t)
        + 0.02 * np.random.default_rng(7).standard_normal(len(t))
    ).astype("float32")
    path = tmp_path / "mix.wav"
    soundfile.write(str(path), np.stack([audio, audio], axis=1), sr)
    return path


@pytest.mark.parametrize("target", [-14.0, -10.0, -8.0])
def test_master_hits_lufs_target(mix_file, target):
    result = master(mix_file, settings=MasterSettings.from_dict({"target_lufs": target}))
    assert abs(result["result"]["integrated_lufs"] - target) < 0.5, result
    assert result["result"]["peak_dbfs"] <= 0.0


def test_master_does_not_overwrite_input(mix_file):
    before = measure(mix_file)
    result = master(mix_file)
    assert result["output_file"] != str(mix_file)
    assert measure(mix_file)["integrated_lufs"] == before["integrated_lufs"]


def test_settings_overrides_apply(mix_file):
    result = master(mix_file, settings=MasterSettings.from_dict({"target_lufs": -12, "low_shelf_db": 2.0}))
    assert result["applied_settings"]["target_lufs"] == -12
    assert result["applied_settings"]["low_shelf_db"] == 2.0
