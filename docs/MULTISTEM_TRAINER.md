# Multistem trainer

The multistem trainer turns owner-supplied audio into a synchronized practice
session. It does not download music and never deletes the source recording.

## Source model and labels

`htdemucs_6s` produces six model-defined sources: `vocals`, `drums`, `bass`,
`guitar`, `piano`, and `other`. The player presents these as Voice, Percussion,
Bass, Guitar, Keys, and Other. These labels are deliberately literal.

“Lead” and “chords” are musical roles, not stable source types. A guitar or
keyboard can perform either role, and a separator cannot reliably infer the
role merely by naming its output. `karaokeizer-classify-roles` assigns those
roles in overlapping time windows while retaining the source stems as
provenance.

The current `librosa-chroma-baseline/v1` backend is transparent and runnable on
Python 3.12. It estimates simultaneous pitch-class activity and melodic focus,
then emits `lead`, `chords`, `mixed`, or `rest` with scores and confidence. Its
results are provisional until listening review. Spotify Basic Pitch is the
preferred future note-event backend; its current official Python support ends
at 3.11, so it belongs in a pinned sidecar environment rather than the main
3.12 installation. Essentia's predominant-melody and chord algorithms are a
second useful evidence backend.

## Build one track

```powershell
karaokeizer-multistem --config path\to\pipeline-config.json --track 5
```

Repeat `--track` to select several tracks, or omit it for the full album. The
command writes `multitrack/multistem-manifest.json`, lossless FLAC stems, and a
local HTML trainer beneath the configured output directory. Each manifest row
records the source hash, stem hashes, audio geometry, Demucs model, and trainer
role hint.

Classify the harmonic stems after separation:

```powershell
karaokeizer-classify-roles `
  --manifest path\to\multitrack\multistem-manifest.json `
  --output path\to\multitrack\role-timeline.json
```

## Playback synchronization

The HTML player uses one muted media element as the transport clock. All six
audible stems follow that clock. Play, pause, seek, playback-rate changes, and
track changes are propagated to every stem; drift above 35 ms is corrected.
Mute, solo, and gain are independent of transport state.

This media-element implementation is compatible with local HTTP serving and
does not load an entire song into browser memory. For timing-sensitive drum
training, browser/device latency should be calibrated separately; source-stem
alignment and output-device latency are different measurements.

## Drum transcription and sequencer

The optional `drums` dependency uses Apache-2.0 DrumScript on the already
separated percussion stem. It identifies kicks, snares, open/closed hats,
toms, rides, and crashes using deterministic spectral evidence. Karaokeizer
normalizes those events into a hash-bound JSON artifact retaining raw hit time,
nearest sixteenth, measure/beat position, and quantization error.

The sequencer scrolls two measures beneath a fixed playhead. Hits more than 45
ms from the inferred grid are hollow, rather than presented as false precision.

It also supports song-structure bands. The default analyzer groups recurring
four-measure drum fingerprints and emits explicitly provisional labels. Because
drum patterns alone often remain constant across verses and choruses, a reviewed
`karaokeizer-drum-sections/v1` JSON sidecar can override that inference via
`--sections`. The sidecar is validated for contiguous measures and timestamps;
the player then shows the current section and its boundaries over the grid.

Within each section, the sequencer fingerprints consecutive two-measure drum
patterns at beat resolution. Repeated fingerprints receive stable local names
such as `Pattern A`; sufficiently similar variations remain in that family and
use prime suffixes (`Pattern A-prime`, `Pattern A-double-prime`). Materially different grooves
advance to `Pattern B`, `Pattern C`, and so on. Beat-level fingerprints are
intentional: they tolerate small transient-detection errors while preserving
musically meaningful kick, snare, hat, tom, and cymbal changes. The JSON keeps
each variant's similarity to its base pattern for later review or threshold
tuning.

Karaokeizer can generate deterministic, redistributable 808-style, 909-style,
707-style, and neutral electronic kits. These are original synthesized sounds,
not recordings sampled from the named drum machines:

```powershell
karaokeizer-generate-drum-kit --preset 808 --output-dir path\to\drum-kits\808
karaokeizer-generate-drum-kit --preset 909 --output-dir path\to\drum-kits\909
karaokeizer-generate-drum-kit --preset 707 --output-dir path\to\drum-kits\707
karaokeizer-generate-drum-kit --preset neutral --output-dir path\to\drum-kits\neutral
```

It can also render a kit from the pinned Apache-2.0 Super Synth Lab
Instrument (SSLI) build. A checked-in mapping names the engine, category, and
preset for every drum lane; the renderer captures local PCM, trims and
normalizes it, and records the SSLI commit plus distribution, mapping, and WAV
hashes in `kit.json`:

```powershell
karaokeizer-render-ssli-drum-kit `
  --ssli-source path\to\SuperSynthLabInstrument `
  --ssli-distribution path\to\SuperSynthLabInstrument\dist `
  --mapping examples\ssli-percussion-lab-kit.json `
  --output-dir path\to\drum-kits\ssli-lab
```

The example deliberately mixes conventional DrumSyn voices with SSLI modal
presets such as kalimba, log drum, concert tom, and gamelan gong. New kits are
therefore data-only mappings rather than player code changes. The procedural
Karaokeizer kits remain the dependency-free fallback.

Repeat `karaokeizer-build-drum-sequencer --sample-kit path\to\kit.json` for
each kit to embed it. Every drum layer can independently use Original, any
embedded kit, or Off; whole-kit buttons switch all layers at once. Original
and replacement levels are independently adjustable. The stem remains the
muted transport clock in replacement mode, preserving the transcription
timeline.

For genuine per-layer replacement, the combined drum stem is first split into
kick, snare, hats, toms, and cymbals using the pinned MIT-licensed `drumsep`
revision. Each group can then independently use its original sub-stem, the
embedded generated 808 kit, or silence. Embedding the small generated kit as
data URLs keeps replacement playback working when the HTML is opened directly
from `file://`; no browser fetch permission is required.

The separated groups are spectral estimates, so their raw sum is not the
original drum stem. `karaokeizer-build-drum-residual` writes a lossless
residual equal to the combined stem minus all five groups and records hashes
plus persisted-file reconstruction error in `reconstruction.json`. Mixed mode
always plays that residual underneath whichever original groups remain. Thus
replacing one group preserves the ambience, transients, and shared spectral
energy that do not belong cleanly to any isolated group. The all-original
state bypasses the estimates and plays the pristine combined stem directly.

```powershell
karaokeizer-build-drum-residual `
  --original path\to\drums.flac `
  --parts-dir path\to\drum-parts
```

## Unified album interface

The unified builder replaces the legacy mixer-only HTML with the shared album
shell. It keeps one transport while switching between Perform, instrument, and
Mix stages. Optional instrument packages are supplied independently; the first
implemented package is the drum trainer:

```powershell
karaokeizer-build-unified-player `
  --manifest path\to\multitrack\multistem-manifest.json `
  --album Heroes `
  --output-dir path\to\multitrack `
  --drum-track 5 `
  --drum-sequence 'path\to\multitrack\Heroes - Drum Sequence.json' `
  --drum-parts path\to\multitrack\media\05\drum-parts `
  --sample-kit path\to\drum-kits\808\kit.json `
  --sample-kit path\to\drum-kits\ssli-lab\kit.json
```

The stable output name is `<album> - Multitrack Trainer.html`, so existing
launchers and bookmarks receive the integrated interface. Drum sequence and kit
files remain separately reproducible evidence; their verified contents are
embedded into the portable player at build time.

```powershell
karaokeizer-build-drum-sequencer `
  --events path\to\drumscript-events.json `
  --audio path\to\drums.flac `
  --output-dir path\to\multitrack `
  --title Heroes `
  --tempo 69.8374 `
  --sections path\to\reviewed-drum-sections.json
```

## Acceptance checks

- All six stems exist and have the source sample rate, channel count, and
  duration within 50 ms.
- Encoded outputs are hashed after creation.
- Voice is independently muteable and soloable.
- Seeking and playback-rate changes resynchronize every stem.
- The UI never calls Guitar/Keys/Other a proven lead or chord stem.
