# Clean-room verification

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
  -Policy ./config/cleanroom-policy.json
```

The script must refuse a non-empty work directory unless `-Resume` is supplied.
Resume may reuse only hash-matching atomic checkpoints. It may never read the
Heroes development `.tmp` directories or an existing generated player.

The default policy pins the draft, candidate, escalation, and terminal CTC
model identities and all thresholds. The run state records the policy SHA-256,
source and output identity, cycle history, blockers, and terminal disposition.
An interrupted run is continued by repeating the command with `-Resume`; a
source, output, or policy mismatch is rejected.

## Machine-verifiable stages

1. Inventory and hash every source track; reject ambiguous ordering or formats.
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
   Wav2Vec2 CTC terminal lane. Close a region without text only when at least
   three Whisper models and CTC provide no reproducible lyric evidence. Any
   cross-architecture lexical corroboration remains unresolved. Never fill gaps
   from web lyrics or semantic expectations.
9. Generate timing, pitch, key, meter, measure, section, drum, bass, and player
   artifacts only from hash-bound upstream evidence.
10. Run structural, sonic, waveform, browser, accessibility, synchronization,
    and regression tests against the served player.
11. Emit a signed-by-hash manifest containing every input, command policy,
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
  ordinary remediation loop is exhausted.

`audio_truth_passed` means the terminal coverage ledger passed with zero
unresolved acoustic regions. Generated media, purchased audio, model weights,
and work directories are deliberately excluded from Git.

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
- the generated player works through its local server launcher; and
- no output path references the Heroes development workspace or another album.

The repository regression suite covers state identity, resume behavior,
sanitization, model reconciliation, proposal gating, CTC queue execution, and
terminal-ledger failure modes. Run it before promotion:

```powershell
python -m pytest -q
```

Heroes is the first fixture, not a source of special-case transcript text,
timings, thresholds, or filenames.
