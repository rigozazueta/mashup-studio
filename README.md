# Mashup Studio

A natural-language assistant for building **house music mash-ups** in Ableton Live.

You talk to it like an engineer sitting next to you:

> *"Pull up the stems for 'Deep Inside' and 'Finally', check if the keys clash, set the project to 124 BPM, bring the vocal in over the second instrumental, and tighten the compression on the bass so they glue together."*

Under the hood it:

1. **Imports stems exported from Mixed In Key** (Vocals / Instruments / Bass / Drums), reading key + BPM from the MIK filenames/tags.
2. **Checks harmonic compatibility** on the Camelot wheel and works out tempo/pitch adjustments so tracks blend.
3. **Controls Ableton Live in real time** over [AbletonOSC](https://github.com/ideoforms/AbletonOSC) — tempo, levels, sends, clip warp/pitch, and the parameters of EQ/compressor/limiter devices on your tracks.
4. **Generates extra sounds with Suno** (risers, vocal chops, toplines, FX beds) straight into your stem library.
5. **Masters your bounced mix offline** (EQ → compressor → limiter → LUFS targeting) using Spotify's `pedalboard`, all driven by natural language ("warmer low end, –8 LUFS, don't squash the transients").

The "brain" is Claude (`claude-opus-4-8`) running a tool-use agent loop: every instruction you type is translated into concrete tool calls against Ableton, the stem library, Suno, or the mastering engine.

---

## Requirements

- **macOS or Windows machine running Ableton Live 11 or 12** (this app must run on the same machine as Live — it talks to it over localhost UDP).
- Python 3.10+
- [AbletonOSC](https://github.com/ideoforms/AbletonOSC) installed as a Remote Script in Live (see below).
- An Anthropic API key (`ANTHROPIC_API_KEY`).
- Optionally, a Suno API endpoint + key (see *Suno setup*).

## Install

```bash
cd mashup-studio
python -m venv .venv && source .venv/bin/activate
pip install -e .
cp .env.example .env   # then fill in your keys/paths
```

### Install AbletonOSC in Live

1. Download/clone [AbletonOSC](https://github.com/ideoforms/AbletonOSC).
2. Copy the `AbletonOSC` folder into your Live *User Library* `Remote Scripts` folder
   (e.g. `~/Music/Ableton/User Library/Remote Scripts/` on macOS).
3. In Live: **Preferences → Link/Tempo/MIDI → Control Surface → AbletonOSC**.
4. Live now listens on UDP port **11000** and replies on **11001** (the defaults in `.env.example`).

### Set up the mash-up template set (one-time)

Ableton's API does not allow remote scripts to load arbitrary audio files or insert new devices,
so Mashup Studio works against a **template set** you create once:

1. Create a Live set with 8 audio tracks named `Stem 1` … `Stem 8`.
2. On **each stem track**, add: `EQ Eight` → `Compressor`.
3. On the **Master** track, add: `Glue Compressor` → `Limiter`.
4. Save it as `Mashup Template.als`.

When the agent "loads" stems it stages them in a `_MashupSession/` folder with unambiguous,
key/BPM-stamped filenames and tells you exactly which file to drag onto which track/slot —
a 5-second drag per stem. Everything after that (tempo, warp, pitch, levels, EQ, compression,
playback) is fully remote-controlled.

### Mixed In Key stems

Point `STEM_LIBRARY_DIR` in `.env` at the folder where Mixed In Key writes its stem exports.
Mashup Studio understands MIK's naming (camelot key + BPM in the filename, e.g.
`8A - 124 - Artist - Title - Vocals.wav`) and groups the four stem files per song. If the key/BPM
aren't in the filename it falls back to ID3/metadata tags.

### Suno setup

Suno does not currently offer an official public API, so the Suno client speaks a generic
"generate → poll → download" protocol compatible with the common third-party Suno API gateways
(e.g. sunoapi.org-style endpoints). Set in `.env`:

```
SUNO_API_BASE_URL=https://api.sunoapi.org
SUNO_API_KEY=sk-...
```

Generated audio is downloaded into `<stem library>/suno/` so it shows up as importable material
like any other stem. If you don't configure Suno, everything else still works.

## Run

Make sure Live is open with your template set, then:

```bash
mashup
```

Example session:

```
you> import my stems and tell me what I have
you> which of these tracks mix well with "Deep Inside"?
you> set the project to 124 bpm and stage the Deep Inside drums + the Finally vocal
you> the vocal is sitting on top of the bass — cut some 200Hz on stem 2 and add 3dB of compression on the bass
you> generate an 8 bar white-noise riser with suno, housey, 124bpm
you> I bounced the mix to ~/Desktop/mix.wav — master it to -8 LUFS, warm but punchy
```

Type `/quit` to exit, `/reset` to clear the conversation.

## What the agent can do (tool surface)

| Area | Tools |
|---|---|
| Stem library | scan/import MIK stems, list songs + key/BPM, Camelot compatibility check, tempo/pitch plan |
| Staging | copy chosen stems into `_MashupSession/` with drag-in instructions |
| Ableton (live, via OSC) | get session state, set tempo, play/stop, fire clips/scenes, track volume/pan/sends/mute/solo, clip warp + pitch, list devices, get/set any device parameter (EQ bands, compressor threshold/ratio/attack/release, limiter gain/ceiling) |
| Suno | generate sounds from a prompt, poll, download into the library |
| Mastering | measure LUFS/peak, render a mastering chain (HPF, low/high shelf, glue compression, limiter, LUFS target) to a new file |

## Running it without API costs

Three options, cheapest first:

1. **API-free subcommands** — every deterministic operation works with zero LLM calls:
   `mashup scan`, `mashup pairs`, `mashup compat 8A 9A`, `mashup tempo 124 120`,
   `mashup stage 'song:vocals' ...`, `mashup live tempo/play/volume/pitch/state`,
   `mashup measure mix.wav`, `mashup master mix.wav --target-lufs -8 --warmth 1.5`.
   No `ANTHROPIC_API_KEY` needed.
2. **Claude Code on your subscription** — if you have a Claude Pro/Max plan, open this folder in
   Claude Code and just talk to it. `CLAUDE.md` teaches it the whole workflow and command surface,
   so it acts as the engineer using the commands above — covered by your flat monthly plan,
   no per-token API billing.
3. **Cheaper chat model** — if you do use the built-in chat (`mashup`), set
   `ANTHROPIC_MODEL=claude-haiku-4-5` in `.env` (~5x cheaper than the default Opus). A typical
   mash-up session is a few dozen tool calls; even on Opus that's usually well under a dollar,
   but Haiku makes it pocket change.

## Limitations (honest list)

- **Loading audio into Live tracks is a manual drag** — Live's remote-script API can't insert files or devices; the template-set workflow above is the reliable workaround.
- Device parameter values over OSC are the raw normalized values Live exposes; the agent knows the common mappings for stock EQ Eight / Compressor / Glue / Limiter and will confirm what it set.
- Suno access depends on whichever API gateway you configure; quality/latency is theirs.
- Key detection trusts Mixed In Key's analysis (that's the point of importing from MIK).

## Development

```bash
pip install -e ".[dev]"
pytest
```
