# Karaokeizer regression matrix

Every incident below is a permanent build requirement. A regression may not be
closed with a manual screenshot alone; it needs a deterministic test or an
explicit audited-album gate where synthetic testing cannot establish truth.

| Failure previously observed | Permanent gate |
|---|---|
| Player omitted lyrics, notes, track list, or key | `test_visual_audit_browser.py`, `test_overlay.py`, `test_key_detection.py` |
| Autoplay/next-track clock was flaky or stuck | rendered-player browser audit and transport checks |
| YouTube/embed configuration failures | local-media-only player contract; server and browser tests |
| Lyrics were white, Russian/hallucinated, dropped, duplicated, or frozen | transcript structure/script audit, album lyric audit, visual audit, consensus and remediation tests |
| Words overlapped, changed lanes, or stacked at high-risk timestamps | visual collision audit plus retained timestamp screenshots |
| Word/note/rhythm timing diverged over time | one canonical media clock, alignment audit, note-event and rendered-browser tests |
| Hum omitted notes, was inaudible, or ignored bias/ADSR/volume | real SSLI worklet scheduling and audibility test |
| Staff key/time signature or measures were absent/wrong | overlay rhythm/key tests plus build-gating musical-position assertions |
| Drum replacements lost vocals or changing modes changed the mix | `test_instrument_regression_build.py` and live artifact test |
| Original/replacement drum mixing sounded wrong | reconstruction tests and residual reconstruction evidence |
| Instrument workspace changes silently changed audio mode | `test_instrument_regression_build.py` |
| Stem mute/solo/faders destroyed active Drum/Bass mixes | `test_instrument_regression_build.py` |
| SSLI bass choices appeared available but produced no notes | delayed-engine retry and actual `playNoteOnInstrument` assertion |
| SSLI iframe failed under direct `file://` playback | generated redirect contract; served-player browser tests |
| Bass existed on only one album track | live all-track inventory test; album transcription package verification |
| Bass lacked measures | global measure/beat/meter assertion and Bass timeline rendering check |
| Rebuilding duplicated workspace controls | idempotent integration unit test |
| A generated artifact passed without being inspected | browser audit retains screenshots and fails on page exceptions/overflow/collisions |

## Build policy

GitHub Actions runs unit tests on Windows and Linux and runs the complete
Playwright browser directory with Chromium and the pinned SSLI distribution.
The synthetic instrument regression fixture contains no purchased audio and is
therefore safe and mandatory on every push and pull request.

Album-specific sonic and lyrical correctness still requires the immutable QA
ledgers described in `QA_PIPELINE.md`; those checks cannot honestly be replaced
by synthetic fixtures.
