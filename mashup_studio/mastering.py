"""Offline mastering: measure loudness and render an EQ -> compression -> limiter chain.

Uses Spotify's pedalboard for DSP and pyloudnorm for LUFS measurement so the agent
can hit a loudness target ("master this to -8 LUFS, warm but punchy") deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
import pyloudnorm
import soundfile as sf
from pedalboard import (
    Compressor,
    Gain,
    HighShelfFilter,
    HighpassFilter,
    Limiter,
    LowShelfFilter,
    PeakFilter,
    Pedalboard,
)


@dataclass
class MasterSettings:
    """All knobs the agent can turn. Defaults are a transparent house master."""

    highpass_hz: float = 24.0
    low_shelf_hz: float = 110.0
    low_shelf_db: float = 0.0          # + warmth / - thin out
    mud_cut_hz: float = 250.0
    mud_cut_db: float = 0.0            # negative = clean up mud
    presence_hz: float = 3500.0
    presence_db: float = 0.0           # + bite / - smooth
    high_shelf_hz: float = 10000.0
    high_shelf_db: float = 0.0         # + air
    comp_threshold_db: float = -12.0
    comp_ratio: float = 1.8            # gentle glue by default
    comp_attack_ms: float = 30.0       # slow attack preserves transients
    comp_release_ms: float = 150.0
    target_lufs: float = -9.0          # club-ready house loudness
    ceiling_db: float = -0.8           # true-peak safety

    @classmethod
    def from_dict(cls, overrides: dict) -> "MasterSettings":
        settings = cls()
        for key, value in (overrides or {}).items():
            if hasattr(settings, key) and value is not None:
                setattr(settings, key, float(value))
        return settings


def measure(path: Path) -> dict:
    audio, sr = sf.read(str(path))
    if audio.ndim == 1:
        audio = audio[:, None]
    meter = pyloudnorm.Meter(sr)
    loudness = meter.integrated_loudness(audio)
    peak_db = 20 * np.log10(max(np.abs(audio).max(), 1e-9))
    return {
        "file": str(path),
        "sample_rate": sr,
        "duration_s": round(audio.shape[0] / sr, 2),
        "integrated_lufs": round(float(loudness), 2),
        "peak_dbfs": round(float(peak_db), 2),
    }


def master(input_path: Path, output_path: Path | None = None, settings: MasterSettings | None = None) -> dict:
    """Render the mastering chain and iterate gain until the LUFS target is hit."""
    settings = settings or MasterSettings()
    audio, sr = sf.read(str(input_path))
    if audio.ndim == 1:
        audio = audio[:, None]
    audio = audio.astype(np.float32)

    chain = Pedalboard([
        HighpassFilter(cutoff_frequency_hz=settings.highpass_hz),
        LowShelfFilter(cutoff_frequency_hz=settings.low_shelf_hz, gain_db=settings.low_shelf_db),
        PeakFilter(cutoff_frequency_hz=settings.mud_cut_hz, gain_db=settings.mud_cut_db, q=1.0),
        PeakFilter(cutoff_frequency_hz=settings.presence_hz, gain_db=settings.presence_db, q=0.9),
        HighShelfFilter(cutoff_frequency_hz=settings.high_shelf_hz, gain_db=settings.high_shelf_db),
        Compressor(
            threshold_db=settings.comp_threshold_db,
            ratio=settings.comp_ratio,
            attack_ms=settings.comp_attack_ms,
            release_ms=settings.comp_release_ms,
        ),
    ])
    processed = chain(audio.T, sr).T

    # Gain-stage into the limiter until integrated loudness lands on target.
    # Note: pedalboard's Limiter applies makeup gain of its own, so we must
    # measure the actual rendered output each pass and correct iteratively.
    meter = pyloudnorm.Meter(sr)
    gain_db = settings.target_lufs - meter.integrated_loudness(processed.astype(np.float64))
    result = processed
    for _ in range(8):
        stage = Pedalboard([
            Gain(gain_db=gain_db),
            Limiter(threshold_db=settings.ceiling_db, release_ms=80.0),
        ])
        result = stage(processed.T, sr).T
        loudness = meter.integrated_loudness(result.astype(np.float64))
        delta = settings.target_lufs - loudness
        if abs(delta) < 0.2:
            break
        gain_db += delta

    out = output_path or input_path.with_name(f"{input_path.stem} [mastered]{input_path.suffix or '.wav'}")
    sf.write(str(out), result, sr)

    final = measure(out)
    return {
        "output_file": str(out),
        "applied_settings": asdict(settings),
        "gain_into_limiter_db": round(gain_db, 2),
        "result": final,
    }
