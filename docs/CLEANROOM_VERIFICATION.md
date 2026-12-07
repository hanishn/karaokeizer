# Clean-room verification

## Unified album validation launcher

Use the established loopback-only Karaokeizer server rooted at Downloads:

```powershell
karaokeizer-serve --root "<path-to-album-output-parent>" --port 8003
```

Open `http://127.0.0.1:8003/Karaoke%20Validation.html`. The launcher only
selects an album; each link opens that album's real `<Album> - Karaoke.html`
player in big-screen Party mode. The persistent Album / Mixer control reveals the established
Karaoke, Drums, Bass, and Mix workspaces for track selection, multitrack
playback, timing, and setup; Karaoke View swaps back to presentation. Party mode is a presentation layer over the same
canonical player and master clock, not a parallel player or media server.
Albums without a rendered full player remain unavailable for validation.

Party mode is policy-bound and must provide:

- a no-scroll viewport at 1280x720, 1920x1080, and 3840x2160;
- bounded current and next lyric chunks with active-word highlighting;
- explicit Start, Pause/Resume, Restart, Stop, Back 10 Seconds, Fullscreen, and
  a persistent Album / Mixer view switch plus guarded keyboard equivalents;
- staged track selection that cannot interrupt an active singer;
- a visible count-in and deliberate end-of-song handoff with no automatic
  album-order playback; and
- local recovery of track, position, lyric timing, pending track, and mode,
  without autoplay after refresh.

The server owns the launcher from the checked-in
`src/karaokeizer/karaoke_validation_index.html` template. A stale copied file
under the served album parent cannot override it.

`audio_truth_passed` is an intermediate evidence checkpoint, **not** a ready
album. After it passes, the policy-bound full-interface stage renders the base
player, builds all-track instrument artifacts, audits the exact candidate, and
publishes it only after the audit passes:

```powershell
python -m karaokeizer.finish_cleanroom_interface `
  --state ".tmp\cleanroom-album\cleanroom-state.json" `
  --album-config ".tmp\cleanroom-album\album-config.json" `
  --policy "config\full-interface-policy.json" `
  --ssli-root ".tmp\ssli-built-release" `
  --drum-python ".tmp\drum-env\Scripts\python.exe" `
  --drumscript ".tmp\drum-env\Scripts\drumscript.exe"
```

The command is resumable and is also the canonical backfill path for older
albums. It never accepts a selected demonstration track: every album track must
have the complete artifact set. A failure records `blocked_full_interface`; a
pass records `full_interface_ready_for_validation` and writes
`full-interface-verification.json`.

The Karaokeizer is not release-ready until a fresh machine-style run can rebuild
an album from immutable audio inputs without agent judgment, hand-edited JSON,
copied intermediate artifacts, or acceptance by visual inspection alone.

"Without inference" here means without undocumented **agent or human inference**.
Pinned audio models still perform declared ASR, separation, pitch, beat, and
instrument-classification inference. Their identities, parameters, input hashes,
and outputs must be recorded.

## Clean-room command

The checked-in entry point is:

```powershell
./scripts/cleanroom-album.ps1 `
  -SourceAlbum <purchased-audio-directory> `
  -WorkDirectory <new-empty-directory> `
  -OutputDirectory <new-empty-output-directory> `
  -Artist <artist-name> `
  -Album <album-title> `
  -Python <path-to-project-python> `
  -Policy ./config/cleanroom-policy.json `
  -FullInterfacePolicy ./config/full-interface-policy.json `
  -SsliRoot <path-to-super-synth-lab> `
  -DrumPython <path-to-pinned-drum-environment-python> `
  -Drumscript <path-to-pinned-drumscript-executable>
```

The script must refuse a non-empty work directory unless `-Resume` is supplied.
Resume may reuse only hash-matching atomic checkpoints. It may never read the
Heroes development `.tmp` directories or an existing generated player.

The default policy pins the draft, candidate, escalation, and terminal CTC
model identities and all thresholds. The run state records the policy SHA-256,
source and output identity, cycle history, blockers, and terminal disposition.
An interrupted run is continued by repeating the command with `-Resume`; a
source, output, or policy mismatch is rejected.

Resume treats every materialized evidence ledger and queue as an immutable
checkpoint input. It must not regenerate them merely to continue, because
nondeterministic audit metadata such as creation timestamps would change their
hashes and invalidate otherwise valid downstream ASR evidence. If an older
per-job result must be rebound after a queue was already regenerated, the
runner permits that recovery only when the complete job object and vocal
SHA-256 match, and archives the original checkpoint before recording the new
queue binding.

## Machine-verifiable stages

1. Inventory and hash every source track; reject ambiguous ordering or formats.
   Discover exactly one root cover image named `cover` with a supported
   `.jpg`, `.jpeg`, `.png`, or `.webp` extension; reject missing or ambiguous
   cover inputs.
2. Record tool, package, model, preset, and policy versions.
3. Separate stems and verify duration, sample rate, channels, finite samples,
   nonzero energy, and reconstruction error.
4. Generate independent ASR hypotheses from the vocal stem.
5. Detect acoustic vocal activity independently of ASR text.
6. Materialize the audio-truth ledger. Shared silence, disagreement, suspicious
   language, and uncovered vocal activity remain unresolved.
7. Run targeted overlapping windows, third-model escalation, proposal quality
   review, sanitization, and fresh coverage analysis.
8. If quality-gated Whisper proposals are exhausted, run the independent
   Wav2Vec2 CTC terminal lane across **every reconciled region**, including
   regions suspected to be non-lexical or separation artifacts. Close a region
   without text only when at least three Whisper models and CTC provide no
   reproducible lyric evidence. Any
   cross-architecture lexical corroboration remains unresolved. Never fill gaps
   from web lyrics or semantic expectations.
9. Treat `audio_truth_passed` as an intermediate checkpoint. Under the separate
   versioned full-interface policy, generate six stems, bass transcription,
   drum transcription, separated drum parts, residual, sequence, and
   deterministic 707/808/909/neutral kits for **every track**.
10. Inject the established Heroes Karaoke/Drums/Bass/Mix interface without
    redesigning it, then audit the candidate's exact controls, track sets,
    schemas, files, and hashes before publishing anything.
11. Run structural, sonic, waveform, browser, accessibility, synchronization,
    and regression tests against the served player.
12. Emit a signed-by-hash manifest containing every input, command policy,
    checkpoint, output, test result, warning, and failure.

## No hidden decisions

Every branch must be one of:

- a threshold or rule in a versioned policy file;
- a deterministic transform with a regression test;
- a pinned model invocation with recorded identity and parameters; or
- an explicit unresolved failure that stops promotion.

There is no `best judgment`, silent fallback, automatic web lookup, or manual
correction step in a passing clean-room run. Optional human adjudication creates
a separate signed evidence artifact and makes the run non-clean-room.

## Audio-truth terminal disposition

`closed_no_reproducible_lyric_evidence` is not a guess that a region is silent.
It is a hash-bound record that all of the following were true:

- at least three independent Whisper model results were materialized;
- the independent CTC result was materialized;
- no candidate passed the transcript quality gate; and
- CTC did not lexically corroborate a Whisper hypothesis.

The terminal ledger retains the acoustic interval, model outputs, failures, and
input hashes. If any cross-architecture evidence supports a lyric, the run
fails closed and leaves the interval unresolved.

## Materialized artifacts

The work directory contains the evidence needed to reproduce or audit a run:

- `cleanroom-state.json`: current stage, immutable run identity, cycles, and
  final status;
- `album-config.json`: generated album pipeline configuration;
- `draft-raw/` and `draft-sanitized/`: original and structurally sanitized ASR;
- `cycle-NN/coverage.json`: acoustically detected transcript coverage gaps;
- per-model queues and result directories: content-addressed regional evidence;
- `remediation-proposals.json`: only proposals that reached the bounded quality
  gate;
- `candidate-next/`: the next fully audited transcript candidate; and
- `terminal-coverage.json`: cross-architecture terminal dispositions, when the
  ordinary remediation loop is exhausted;
- `full-interface-candidate-v1/`: resumable unpublished candidate containing
  the exact full player and all-track instrument assets;
- `full-interface-verification.json`: publication receipt binding policy,
  evidence and player hashes, pinned tool versions, strict audit counts,
  whole-stage timings, and per-track instrument timings;
- `timing-observations.jsonl`: live state, artifact-completion, model, track,
  CPU, and memory observations for performance benchmarking; and
- `timing-summary.json`: cumulative wall time, sequential per-track separation
  and packaging durations, model throughput, artifact counts, and resource
  peaks.

`audio_truth_passed` only means the terminal coverage ledger passed with zero
unresolved acoustic regions. The album is not selectable for validation until
the state is `full_interface_ready_for_validation` and its strict receipt says
`pass: true`. Generated media, purchased audio, model weights, and work
directories are deliberately excluded from Git.

## Verified clean-room fixture

The process has been exercised from a new work directory against the six-track
*Days of Thunder* fixture. The run completed as `audio_truth_passed` with 53
underlying acoustic regions closed by recorded evidence, zero unresolved
regions, six audited transcript files, and no hand-authored remediation. This
fixture result is evidence for the generic process, not album-specific logic;
no title, lyric, timestamp, or expected phrase is encoded in the driver.

## Acceptance

A clean-room run passes only when:

- it starts from a newly created directory;
- source hashes match the run manifest;
- a second `-Resume` invocation is idempotent;
- deleting generated outputs and rerunning reproduces identical semantic JSON
  and audio within declared deterministic tolerances;
- all required tests pass with zero unresolved audio-truth regions;
- all album tracks have the six required stems, bass evidence, drum evidence,
  and the established four-workspace player;
- `full-interface-verification.json` passes and binds the published player;
- the generated player works through its local server launcher; and
- no output path references the Heroes development workspace or another album.

The repository regression suite covers state identity, resume behavior,
immutable ledgers/queues, exact-job checkpoint rebinding, cover discovery,
sanitization, model reconciliation, proposal gating, CTC queue execution, and
terminal-ledger failure modes. Run it before promotion:

```powershell
python -m pytest -q
```

Run the album-generic live browser contract against the exact published player
before declaring it ready for validation:

```powershell
$env:KARAOKEIZER_KARAOKE_URL = "http://127.0.0.1:8003/<album-folder>/<album>-Karaoke.html"
python -m pytest -q tests/browser/test_karaoke_instruments_live.py
```

The contract must derive its track count and demonstration track from the live
album. It may not encode Heroes track numbers, note counts, timestamps, or kit
names that are outside the pinned full-interface policy.

Heroes is the first fixture, not a source of special-case transcript text,
timings, thresholds, or filenames.

## Full-interface validation baseline (2026-12-06)

The same policy-bound finisher and verification gates have been applied to four
receipt-backed albums. These are measured wall-clock instrument/interface
times from `full-interface-verification.json`; audio-truth time is separate.

| Album | Tracks | Multistem | Bass | Drums | Kits | Measured time | Average/track |
|---|---:|---:|---:|---:|---:|---:|---:|
| Timecop1983 - Night Drive | 11 | 11 | 11 | 11 | 4 | 2,294.853 s | 208.623 s |
| FM-84 - Atlas | 11 | 11 | 11 | 11 | 4 | 1,879.510 s | 170.865 s |
| Ollie Wride - Thanks in Advance | 9 | 9 | 9 | 9 | 4 | 1,604.611 s | 178.290 s |
| The Midnight - Days of Thunder | 6 | 6 | 6 | 6 | 4 | 1,535.962 s | 255.994 s |

Across the 37 receipt-backed tracks, the finisher measured 7,314.936 seconds
(2:01:55), averaging 197.701 seconds (3:18) per track. Each album also passed
the album-generic live browser contract (3/3), the complete suite (153 passed,
five environment-gated skips), independent policy/player hash checks, HTTP
player/receipt checks, launcher readiness, and a hash/mtime-preserving no-op
resume. The historical Heroes interface remains selectable in the same unified
launcher and is used as an interface fixture, but it predates this receipt
timing schema and is not included in the aggregate above.
