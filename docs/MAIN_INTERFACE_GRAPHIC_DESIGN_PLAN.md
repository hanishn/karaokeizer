# Karaokeizer Primary Karaoke Interface — Graphic Design Plan

## Purpose

Extend the existing karaoke/staff player—the primary Karaokeizer interface—with
multitrack mixing, drum sequencing, and later instrument trainers. The interface
should feel like a focused rehearsal tool, not several technical demos stacked
into a long page.

The Karaoke workspace remains the default and owns the canonical transport.
Mix and instrument workspaces augment it without replacing its staff, lyrics,
humming guide, or timing controls.

## Design goals

1. Keep playback and track selection obvious at all times.
2. Give the musical visualization most of the screen while practicing.
3. Make switching between vocal, drum, and general mixing tasks immediate.
4. Preserve independent stem and drum-layer controls without showing every
   advanced control at once.
5. Use one transport, one clock, and one definition of the current track.
6. Scale from Heroes to albums with different stem and analysis capabilities.

## Information architecture

The interface has four persistent regions and four task views.

### Persistent regions

- **Album rail:** compact track list with number, title, duration, and current
  state. Collapsible on narrow screens.
- **Now-playing header:** album/track identity, previous/next track, section,
  tempo, key, and time signature when known.
- **Primary stage:** the selected task view. This receives most vertical space.
- **Transport dock:** fixed to the bottom; play/pause, scrubber, timestamps,
  playback speed, loop range, metronome, and master volume.

### Task views

- **Karaoke:** default workspace containing the reviewed staff, lyric timeline,
  song key, humming guide, timing bias, and ADSR controls.
- **Voice:** staff, lyrics, vocal stem, humming guide, timing biases, and guide
  envelope controls.
- **Drums:** sequencer grid, section/pattern labels, original/replacement layer
  routing, and per-layer kit selection including SSLI kits.
- **Mix:** all source stems with mute, solo, gain, and optional balance controls.

The initial integration exposes Karaoke, Drums, and Mix. The navigation and
stage must treat Drums as an instance of an **instrument workspace**, not a
hard-coded one-off page. Bass, Keys, Guitar, and additional parts can then
appear when their feature manifests are available.

Views change the stage, not the transport or current track. A user must never
restart playback merely because they changed views.

## Extensible instrument workspaces

Every instrument workspace uses the same outer contract:

- shared transport, loop, tempo, section, and measure timeline;
- original stem, isolated stem, generated guide, and mute/solo/gain routing;
- a primary musical visualization appropriate to the instrument;
- timing and analysis confidence indicators;
- practice controls such as speed, count-in, metronome, and phrase looping;
- optional replacement sound or SSLI guide voice;
- a compact inspector for instrument-specific settings.

Likely modules are:

- **Bass:** pitch/rhythm lane, fretboard or keyboard mapping, chord-root
  context, fingering hints, and an SSLI bass guide.
- **Keys:** grand staff, chord voicings, left/right-hand separation, keyboard
  highlighting, and selectable SSLI piano/synth guides.
- **Guitar:** pitch/rhythm staff plus fretboard positions, chord shapes, and
  lead-versus-rhythm role selection where analysis supports it.
- **Drums:** sequencer lanes, kit-piece classification, pattern/section labels,
  and original/generated kit routing.
- **Voice:** staff, words, pitch segments, vocal stem, and humming guide.

The top-level navigation should not become an endless row as modules grow.
`Karaoke`, `Mix`, and the currently selected instrument remain primary; an
**Instrument** selector chooses Voice, Drums, Bass, Keys, Guitar, or another
available trainer. The last selected instrument is remembered per track when
appropriate.

## Desktop composition

```text
┌───────────────┬──────────────────────────────────────────────────────┐
│ HEROES        │  05  Heroes        Verse 1  69.84 BPM  E minor 4/4 │
│               ├──────────────────────────────────────────────────────┤
│ 01 Golden...  │  [ Karaoke ] [ Instrument: Drums ▾ ] [ Mix ]       │
│ 02 Brooklyn   ├──────────────────────────────────────────────────────┤
│ 03 Heartbeat  │                                                      │
│ 04 A Place... │                  PRIMARY STAGE                       │
│ 05 Heroes   ● │        staff / drum grid / mixer / overview         │
│ 06 Heart...   │                                                      │
│ ...           │                                                      │
├───────────────┴──────────────────────────────────────────────────────┤
│  ⏮   ▶   ⏭   2:05  ━━━━━●━━━━━━━━━━━━  4:18   Loop  1×   🔊      │
└──────────────────────────────────────────────────────────────────────┘
```

The album rail is 240–280 px wide. The header and task tabs remain compact.
The primary stage fills the remaining viewport; the page itself should not need
vertical scrolling during normal practice.

## Visual language

### Character

Use a dark studio-console foundation with restrained neon accents inherited
from the current tools. It should read as musical and modern without becoming a
1980s dashboard parody.

### Color roles

- Background: near-black indigo.
- Surfaces: two elevations of blue-gray, distinguished by luminance rather than
  heavy borders.
- Primary action/current time: violet.
- Current section/pattern: cyan.
- Safe/on/original: green.
- Replacement/synthesized: amber.
- Muted/off/error: desaturated gray or red, depending on meaning.
- Pitch-class colors retain the existing root-to-octave palette in Voice view.

Color must never be the only indicator. Active states also use icons, labels,
or shape changes.

### Type and density

- Use a highly legible system sans serif for controls and lyrics.
- Use tabular numerals for time, measure, tempo, and levels.
- Track title is the strongest typographic element; album title is secondary.
- Advanced mixer values may be dense, but the Karaoke view must
  remain readable from normal singing distance.

### Components

- Prefer flat panels and spacing over boxes around every item.
- Use segmented controls for mutually exclusive views and modes.
- Use faders for continuous gain; use explicit labeled buttons for mute/solo.
- Replacement selectors show both kit and routing, for example `SSLI Lab · Kick`.
- Tooltips explain analysis confidence and provisional labels without putting
  engineering prose in the main stage.

## Drum view integration

The existing drum sequencer becomes the Drums stage rather than an embedded
page or iframe.

- The sequencer canvas occupies the upper 65–75% of the stage.
- Section and repeating-pattern labels sit in a single timeline band above it.
- A compact routing strip sits below: Kick, Snare, Hats, Toms, Cymbals.
- Each strip item exposes `Original`, `Off`, and available generated kits.
- Whole-kit actions live in a kit menu, not as an expanding row of buttons.
- Original and replacement master levels remain visible; deeper per-layer gain
  opens in an inspector drawer.
- The current generated 808, 909, 707, Neutral, and SSLI Percussion Lab kits are
  represented identically. Provenance is accessible through kit details, not
  repeated in the performance surface.

## Voice view integration

- Staff is the main timeline and is capped at two measures of visible context.
- The now position remains left of center to provide look-ahead.
- Words are anchored once and never change lanes during their lifetime.
- Note-segment coloring inside words remains aligned with pitch changes.
- Key, meter, measure numbers, and current section are visible together.
- Vocal stem and synthetic humming guide are separate mixer channels.
- Independent lyric and humming timing bias controls are in a compact inspector.

## Mix view integration

- Rows: Voice, Percussion, Bass, Guitar, Keys, Other, plus any future semantic
  stems advertised by the album manifest.
- Every row has label, meter, mute, solo, fader, and numeric output.
- A focused stem can expose trainer-specific controls without widening all rows.
- Original combined audio is a deliberate selectable reference, not a hidden
  implementation detail.

## Interaction rules

1. The transport dock is the sole playback authority.
2. Track changes preserve sensible global preferences but reset track-specific
   loops and unavailable routing choices.
3. View changes preserve time, play state, loop, rate, and mix.
4. The Space bar controls playback unless focus is inside an editing control.
5. Arrow keys seek; modified arrows move by beat or measure when timing data is
   available.
6. Every destructive reset has an explicit label and undo or confirmation.
7. Loading/analysis gaps show a clear unavailable state rather than an empty
   visualization.

## Responsive behavior

- **Wide desktop:** persistent album rail and full inspector.
- **Laptop:** collapsible rail; inspector becomes a right-side drawer.
- **Tablet:** track list and inspector become overlays; stage stays primary.
- **Phone:** supported for playback and simple mixing, but dense staff and drum
  editing use a landscape-first presentation.

## Accessibility and human-factors requirements

- Minimum 44 px pointer targets for primary transport controls.
- Visible keyboard focus and complete keyboard operation.
- Text contrast meets WCAG AA; critical musical cues do not depend on color.
- Motion-reduction mode disables decorative animation while preserving the
  playhead and necessary timing feedback.
- No control moves when its value changes.
- Current time, current section, and play state are exposed through accessible
  live regions without announcing every animation frame.
- Status labels distinguish `Original`, `Separated`, `Generated`, and
  `Provisional analysis` so the user understands what they are hearing.

## Data and component boundary

The visual shell consumes one album manifest plus optional feature documents:

- stem inventory and media paths;
- lyric/note timeline;
- drum sequence, sections, and patterns;
- generated drum-kit manifests;
- tempo, key, and meter analysis;
- confidence and verification state.

Instrument features register through a common descriptor containing an ID,
label, icon, source stem roles, supported visualizations, guide voices, and
feature-document paths. The shell owns navigation and transport; an instrument
module owns only its stage and inspector. This boundary prevents future Bass or
Keys work from duplicating playback and layout code.

Missing feature documents remove or disable the relevant view cleanly. The
layout must not contain Heroes-specific assumptions.

## Implementation sequence

### Phase 1 — Shell and transport

Build the fixed album rail, now-playing header, stage tabs, and shared transport.
Port the existing multitrack playback into this shell without changing audio
behavior.

### Phase 2 — Mix and Drums

Port the mixer into Mix view. Move the drum sequencer rendering and routing into
Drums view, driven by the same transport clock. Validate original and replacement
mixes against the standalone artifact before retiring it.

### Phase 3 — Karaoke stabilization

Preserve and regression-test the staff, lyrics, humming guide, timing biases,
ADSR controls, key, and meter while instrument workspaces are added around it.

### Phase 4 — Instrument-module contract

Extract the common Voice/Drums lifecycle into the instrument descriptor and
stage API. Prove the boundary with a read-only Bass prototype that shares the
transport and loop but introduces its own visualization. Do this before full
Bass or Keys feature development so their requirements can still correct the
contract.

### Phase 5 — Responsive and accessibility pass

Test desktop, laptop, tablet, keyboard-only, zoom, reduced-motion, and screen
reader states. Resolve layout shifts, clipped controls, and focus-order issues.

### Phase 6 — Adversarial running-artifact review

Conduct design-focused review midway through several songs in every view. Test
track switching, seeking, loops, view changes, stem replacement, missing feature
data, and long titles. Review the actual running artifact at representative
viewport sizes rather than static markup alone.

## Design acceptance criteria

- A first-time user can select a song, play it, mute a stem, and open the drum
  trainer without instruction.
- Switching views never interrupts or audibly desynchronizes playback.
- The active song, time, section, and playback state are always visible.
- Normal practice fits within one viewport on a 1366×768 laptop.
- Advanced routing is reachable within two interactions but does not dominate
  the default screen.
- All existing drum-layer choices, SSLI kit support, staff/lyric behavior, and
  vocal-guide controls remain available.
- Adding an instrument trainer does not require modifying the shared transport,
  album rail, or mixer implementations.
- The interface handles tracks without lyrics, drum analysis, key, or separated
  parts without broken or blank panels.
- Automated visual and interaction tests cover all four views and core transport
  continuity before the standalone interfaces are retired.
