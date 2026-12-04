# Audio-only lyric recovery process

## Contract

The isolated vocal waveform is the sole source of truth. Published lyrics are
not required and are not silently imported. ASR output is a fallible hypothesis
about the waveform; agreement between models prioritizes remediation but does
not itself finish remediation.

The non-negotiable invariant is:

> Every acoustically detected vocal interval has timed, acoustically supported
> text or an explicit unresolved disposition.

An album with an unresolved interval cannot be promoted.

## Repeatable stages

1. **Separate and fingerprint** the vocal stem. Preserve source and stem hashes.
2. **Draft transcription** over the full stem to preserve linguistic context.
   Before coverage analysis, sanitize malformed word timing: preserve valid
   neighbors, quarantine only collapsed/duplicate/overlapping words, and let
   the resulting acoustic holes enter the normal recovery loop.
3. **Acoustic coverage detection** finds sustained vocal energy not represented
   by timed words. Candidate silence never clears a detected interval.
4. **Overlapping targeted ASR** transcribes every uncovered interval with fresh
   context padding and `condition_on_previous_text=False`.
5. **Independent confirmation** runs a different model or backend on intervals
   where the first targeted pass finds speech.
6. **Audio-truth ledger** records all hypotheses, lexical disagreement, hashes,
   and one fail-closed disposition per acoustic interval.
7. **Remediation** replaces only bounded regions, validates the merged monotonic
   timeline, then re-runs acoustic coverage detection from scratch.
8. **Pitch/rhythm binding** derives note attacks and sustains independently from
   the vocal signal and binds them to the repaired word timeline.
9. **Album and browser audits** verify sonic coverage, transcript structure,
   note binding, layout, and known high-risk timestamps.
10. **Promotion** requires zero unresolved audio-truth regions and all existing
    hash-bound gates. Generated files are never promoted by manual copying.

## Region states

| State | Meaning | Next action |
| --- | --- | --- |
| `confirmed_missing_lyric` | Two independent hypotheses agree in an acoustic gap | Targeted retranscription and alignment |
| `disputed_transcription` | Speech is hypothesized but readings disagree | Higher-tier targeted ASR or bounded listening review |
| `untranscribed_vocal_activity` | Acoustic activity exists but ASR returned no words | Targeted ASR is mandatory |
| no region | Rebuilt transcript covers the acoustic interval | Continue to pitch and visual gates |

No state above is considered resolved merely because it has plausible text.
Resolution occurs only after the text is merged, structurally validated, and a
fresh coverage audit no longer finds the interval.

## Reusable commands

```powershell
# 1. Detect acoustic holes in the current draft.
karaokeizer-build-coverage `
  --album-manifest <album>/pipeline-manifest.json `
  --stem-root <stem-root> `
  --transcripts <draft-transcripts> `
  --output <run>/coverage.json

# 2. Produce independent, region-targeted candidates.
karaokeizer-remediate ... --model base.en --output-dir <run>/candidate-base
karaokeizer-remediate ... --model small.en --output-dir <run>/candidate-small

# 3. Materialize the fail-closed audio truth ledger.
karaokeizer-audit-audio-truth `
  --coverage-ledger <run>/coverage.json `
  --transcripts <draft-transcripts> `
  --candidate-dir <run>/candidate-base `
  --candidate-dir <run>/candidate-small `
  --output <run>/audio-truth.json

# 4. Expand every unresolved region into overlapping, hash-bound jobs.
karaokeizer-build-audio-truth-queue `
  --audio-truth-ledger <run>/audio-truth.json `
  --album-manifest <album>/pipeline-manifest.json `
  --stem-root <stem-root> `
  --models base.en,small.en `
  --output <run>/targeted-asr-queue.json

# 5. Run or resume the queue. Each window commits independently.
karaokeizer-run-audio-truth-queue `
  --queue <run>/targeted-asr-queue.json `
  --output-dir <run>/targeted-asr-results `
  --resume

# 6. Reconcile model hypotheses; silence and disagreement remain unresolved.
karaokeizer-adjudicate-audio-truth `
  --queue <run>/targeted-asr-queue.json `
  --results-dir <run>/targeted-asr-results `
  --audio-truth-ledger <run>/audio-truth.json `
  --output <run>/targeted-asr-adjudication.json

# 7. Escalate only disputes and silence; confirmed and hallucination-heavy
# tracks follow their separate remediation/review paths.
karaokeizer-build-audio-truth-escalation `
  --queue <run>/targeted-asr-queue.json `
  --adjudication <run>/targeted-asr-adjudication.json `
  --model large-v3 `
  --output <run>/large-v3-escalation-queue.json

# Run the escalation queue with the same resumable runner, then reconcile its
# evidence with the first two models. Incomplete escalation remains unresolved.
karaokeizer-run-audio-truth-queue `
  --queue <run>/large-v3-escalation-queue.json `
  --output-dir <run>/large-v3-escalation-results `
  --resume

karaokeizer-reconcile-audio-truth-models `
  --adjudication <run>/targeted-asr-adjudication.json `
  --queue <run>/large-v3-escalation-queue.json `
  --results-dir <run>/large-v3-escalation-results `
  --audio-truth-ledger <run>/audio-truth.json `
  --output <run>/three-model-adjudication.json

# 8. Build hash-bound replacement proposals for independently confirmed gaps.
karaokeizer-build-audio-truth-remediation `
  --adjudication <run>/three-model-adjudication.json `
  --results-dir <run>/targeted-asr-results `
  --results-dir <run>/large-v3-escalation-results `
  --transcripts <draft-transcripts> `
  --output <run>/remediation-proposals.json

# 9. Apply only quality-gated proposals into a fresh quarantined candidate.
karaokeizer-apply-audio-truth-remediation `
  --proposals <run>/remediation-proposals.json `
  --transcripts <draft-transcripts> `
  --output-dir <run>/candidate-remediated
```

The third command intentionally exits nonzero while any acoustic hole remains.
Its output is the bounded remediation queue, not a transcript to promote.

## Album automation policy

- Work is content-addressed and resumable per region.
- A changed source, stem, transcript, detector setting, or model invalidates the
  affected downstream evidence.
- Targeted windows overlap their neighbors so phrase-boundary omissions are
  observable in at least one pass.
- Language identification is evidence, not a license to translate or invent.
- Ambiguous words remain disputed. They never become confident text through
  majority vote alone.
- Human listening is limited to the bounded dispute queue and is recorded as an
  explicit disposition with the audio interval and reviewer evidence.

## Test-case acceptance for Heroes

Heroes is a proving album, not a special-case implementation. The same commands
and schemas must run on any manifest-compatible album. Its canonical player is
not considered repaired until a fresh full-album coverage run reports zero
unresolved regions and the transcript, album, pitch/rhythm, and browser audits
all pass.
