# Task 3.9 Implementation Plan — Advanced Audio Studio

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Working branch:** `video-editor-lab`  
**Design approval:** 2026-12-05 — user approved the Advanced Audio Studio design  
**Plan status:** Approved by the user; Steps 0–3 implemented and offline-CI verified; Steps 4–6 remain open  
**Budget:** $0; no paid APIs, billing activation, or metered external services  
**Release boundary:** No merge, deployment, publication, or release is authorised.

## 1. Objective and scope

Extend the existing editor audio architecture to deliver five connected capabilities:

1. Useful waveform analysis and display.
2. Beat-grid analysis and editable beat markers.
3. Browser voiceover recording and safe import into the existing private media/project workflow.
4. Audio/video synchronisation suggestions with preview and explicit confirmation.
5. Non-destructive voice effects implemented through locally available, allowlisted FFmpeg/MLT processing.

This task must reuse the canonical project model, registered audio operations, revision-safe executor, existing audio track controls, media import/storage and renderer. It must not introduce a second audio engine or duplicate existing waveform, gain, pan, fade, mixing or export functionality.

## 2. Verified starting points

The following files were inspected on `video-editor-lab`:

- `video-editor/project_model.py`: canonical media/project validation; audio assets can already carry a bounded waveform object with 1–128 peak samples.
- `video-editor/tool_registry.py`: registered audio contracts already include `audio.analyze_media`, `audio.set_gain` and `audio.set_fade`.
- `video-editor/project_tool_executor.py`: revision-aware, atomic project mutation and confirmation boundaries.
- `video-editor/mlt_engine/renderer.py`: existing audio mixing, gain/fades, clip-level volume keyframes and speed handling; this is explicitly an isolated engine prototype, so preserve its current boundary.
- `video-editor/cloudflare/src/index.js`: existing Worker media/project routes and bounded upload handling.
- `video-editor/cloudflare/public/index.html` and `video-editor/cloudflare/public/studio.js`: existing mobile Studio and timeline.
- `video-editor/tests/test_project_model.py`, `video-editor/tests/test_tool_registry.py`, and `video-editor/cloudflare/tests/studio-ui.test.mjs`: confirmed existing test locations.

Before implementation, inspect the actual branch head and the relevant audio-analysis, media-import, renderer, and test modules again. Discover the exact audio renderer/Worker test file paths rather than assuming filenames. Read each target file before editing. Do not use files from `main`.

## 3. Architecture decisions

### 3.1 Waveform analysis and display

- Extend the existing waveform contract rather than adding a parallel field or endpoint.
- Keep persisted peak samples bounded to the existing 1–128 sample validation unless a separately justified, backwards-compatible schema change is approved.
- Reuse the existing media-analysis operation and media-bin/timeline waveform UI.
- Generate deterministic peaks from local media processing; handle silent, very short, corrupt, and unsupported inputs.
- Ensure waveform display is a visual aid only and never changes audio content or timeline timing.

### 3.2 Beat grids

- Use local signal analysis only; no cloud beat-detection service.
- Return bounded beat candidates with confidence/strength and source-relative timestamps.
- Treat detected beats as suggestions, not guaranteed musical truth.
- Convert accepted candidates to the existing marker model where possible; avoid a new marker subsystem.
- Preserve manual marker editing and snapping behavior. Beat detection must not silently move clips or markers.

### 3.3 Voiceover recording

- Record in the browser using standard media capture APIs after a direct user action and explicit browser microphone permission.
- Provide visible recording state, elapsed-time/size limits, stop/cancel controls, and clear microphone-denied/error handling.
- Do not request microphone permission on page load; do not record in the background.
- Import completed recordings through the existing authenticated media-import/private-storage path. No public object URLs or external upload destinations.
- Revoke temporary browser object URLs and clean up media tracks after stop/cancel/error.
- Recording must never overwrite an existing source asset.

### 3.4 Audio synchronisation

- Analyse selected local media only and return a proposed offset with confidence and bounded diagnostics.
- Support explicit source/target selection and reject incompatible, missing, or ambiguous inputs.
- Present a preview/delta before any project mutation.
- Require explicit user confirmation and current project revision before applying the offset through the existing atomic/revision-safe edit path.
- Do not auto-sync or overwrite manual edits.

### 3.5 Voice effects

- Add only effects supported by the installed local FFmpeg/MLT toolchain and verified by real renders.
- Represent effects non-destructively in the canonical project/effect structure; retain original source media.
- Allowlist filter names and bound all numeric parameters; never accept arbitrary filter expressions or shell fragments.
- Include bypass/remove/reset and safe fallback when a filter is unavailable.
- Do not claim studio-grade noise removal, source separation, or voice cloning unless independently proven; these are out of scope.

## 4. Implementation sequence (test-first)

Each step is a separate small commit on `video-editor-lab`. For code changes, add the focused failing test first, observe the expected failure, implement the smallest change, and rerun the focused test.

### Step 0 — Reconcile interfaces and test locations

- Re-read the branch head, project state, Stage 3 ledger, and all affected files.
- Trace the existing `audio.analyze_media` implementation end to end: schema, executor, media resolver, analysis output, Worker/API boundary, and Studio consumer.
- Trace current media upload/import and audio render paths.
- Identify the exact test modules and available local binaries/filters.
- Record any unsupported assumptions before changing code.

**Acceptance:** a path/interface map exists in this plan's implementation notes or task commit; no duplicate analysis or media-import path is proposed.

### Step 1 — Waveform correctness and Studio display

Likely files (confirm before editing):
- `video-editor/project_model.py`
- `video-editor/project_tool_executor.py`
- `video-editor/cloudflare/src/index.js` only if an existing API response needs a compatible extension
- `video-editor/cloudflare/public/index.html`
- `video-editor/cloudflare/public/studio.js`
- Existing Python model/audio-analysis tests and `video-editor/cloudflare/tests/studio-ui.test.mjs`

Tests first:
- deterministic waveform for known synthetic signals;
- silence produces bounded zero/near-zero peaks;
- malformed, empty, oversized, and unsupported media fail safely;
- persisted sample count and values remain within schema bounds;
- UI renders waveform data without HTML injection and remains usable at narrow/mobile widths;
- existing audio analysis contract remains backward compatible.

**Acceptance:** waveform samples are stable, bounded and derived from source media; existing projects still validate; UI displays available waveforms and degrades cleanly when absent.

### Step 2 — Beat candidate analysis and markers

Likely files: existing audio-analysis/executor modules, existing marker operations and Studio marker UI; add to existing test modules.

Tests first:
- synthetic click/metronome signals produce expected candidate timing within a documented tolerance;
- silence/noisy/very short signals produce no misleading high-confidence beat list;
- output count, timestamps, confidence and processing time are bounded;
- accepting candidates uses existing marker operations and is undoable/revision-safe;
- analysis alone does not mutate the project or move clips.

**Acceptance:** local analysis returns suggestions only; user-selected marker creation is explicit, bounded and undoable.

### Step 3 — Browser voiceover recording and private import

Likely files:
- `video-editor/cloudflare/public/index.html`
- `video-editor/cloudflare/public/studio.js`
- `video-editor/cloudflare/src/index.js` only if the existing authenticated upload contract requires a minimal extension
- existing Worker/media-upload and Studio UI tests

Tests first:
- recording controls are accessible and disabled when capture APIs are unavailable;
- permission denial, unsupported MIME type, recorder error, cancel and stop paths clean up tracks and object URLs;
- duration and byte limits are enforced before upload;
- completed recording uses the existing authenticated private-media path;
- unauthenticated or oversized upload is rejected;
- no background capture, public storage, overwrite or secret exposure.

**Acceptance:** user-initiated recording can be imported as a new private audio asset; all failure paths leave the project consistent.

### Step 4 — Audio synchronisation preview and apply

Likely files: existing audio analysis, project tool registry/executor, Studio UI and relevant tests.

Tests first:
- synthetic paired audio with known offsets yields bounded, directionally correct estimates within a documented tolerance;
- silence, low-confidence, mismatched-duration and ambiguous inputs are rejected or clearly marked uncertain;
- preview is read-only and leaves revision/project unchanged;
- applying requires explicit confirmation and current revision;
- stale revision, locked track, or unsupported linked edit fails without partial mutation;
- accepted edit is atomic, undoable and redoable.

**Acceptance:** sync is a suggestion until the user confirms; no silent or stale-revision edits.

### Step 5 — Non-destructive voice effects

Likely files:
- `video-editor/project_model.py`
- `video-editor/tool_registry.py`
- `video-editor/project_tool_executor.py`
- `video-editor/mlt_engine/renderer.py`
- existing effect/render tests and Studio controls

Tests first:
- allowlisted effect schemas reject unknown filters, shell fragments, invalid ranges and excessive parameters;
- effect add/enable/disable/remove/reset uses canonical effect operations and is undoable;
- source asset remains unchanged;
- real MLT/FFmpeg renders verify audible/decoded output properties for each supported effect;
- missing filter/toolchain capability fails clearly without corrupting export;
- existing mix, gain, pan, fade, keyframe, speed and export tests remain green.

**Acceptance:** only locally supported, bounded effects are exposed; all edits remain non-destructive and render-verified.

### Step 6 — Regression, security and final QA

- Run focused Python tests after each relevant step.
- Run Node/Studio/Worker tests and JavaScript syntax checks for browser/Worker changes.
- Run the existing complete video-editor CI workflow once the implementation is ready; inspect triggers and recent history first.
- Verify real generated audio output (not only string/command assertions) using synthetic fixtures.
- Review privacy, microphone permissions, upload limits, private storage, effect allowlists, resource limits, revision safety and $0 cost.
- Re-read every changed file and inspect the exact branch diff.
- Reconcile `video-editor/architecture/STAGE_3_EXECUTION_PLAN.md` and `PROJECT_STATE.md` only after evidence supports the status.

**Acceptance:** all relevant tests pass on the final branch head; no critical/important review findings; deferred capabilities and hosted/Android acceptance are accurately recorded.

## 5. Security, privacy, reliability and cost controls

- No external audio/AI APIs, paid packages, billing activation or new recurring services.
- No shell command, filter expression, path or storage key derived unsafely from user input.
- Use existing authentication, ownership checks, private object storage and size/duration limits.
- Microphone capture is user initiated, visibly active, permission-gated and stopped on all exit paths.
- No microphone data is transmitted until the user chooses to save/import the recording.
- Bound CPU, memory, duration, peak count, beat count and analysis output; handle cancellation and corrupt inputs.
- Keep source assets immutable; use revision-safe atomic mutations and undo/redo.
- Do not add dependencies unless the existing toolchain cannot meet a required acceptance criterion; any dependency proposal requires a separate cost/licence/security assessment and approval.

## 6. Explicit exclusions

- No voice cloning, voice imitation, or synthetic identity impersonation.
- No cloud transcription, paid AI audio processing, SaaS beat detection, or paid storage.
- No automatic syncing, automatic clip movement, or destructive source replacement.
- No arbitrary FFmpeg filters, shell access, or user-supplied filter graphs.
- No deployment, production infrastructure changes, merge to `main`, publication or release.
- No claims of hosted Worker or real Android-device acceptance; those remain separate acceptance gates.
- No changes to unrelated repositories or the Stickman benchmark repository.

## 7. Completion report requirements

Report exact repository, branch, changed files, commit SHAs and links; focused and full test results; whether Actions ran; real-render evidence; specialist review findings; deferred limitations; and confirmation that `main`, production infrastructure, unrelated repositories and paid services were untouched.

## 8. Approval gate

This plan is not implementation permission by itself. After the user approves this exact plan, begin with Step 0 and then implement each small test-first slice. Do not begin code changes before that approval.


## Step 0 implementation notes — 2026-12-05

### Branch and repository reconciliation
- Confirmed repository: `promiseoluo66-cmyk/northgate-realty-demo`.
- Confirmed working branch: `video-editor-lab`.
- Confirmed branch head before these notes: `f0e59840e7e1841e1338ab1bef42640e3b6c0e67` (the plan-creation commit).
- The branch head is on the approved working branch; no checkout, merge, deployment, or Actions run was performed.
- `AGENTS.md`, `docs/superpowers/WORKFLOW.md`, and `docs/superpowers/REVIEW_CHECKLIST.md` were read. Their phone-only, $0, test-first, branch-isolation, no-secrets, no-unapproved-external-action and honest-verification requirements remain controlling.

### Verified existing interfaces and reuse map
| Concern | Existing implementation | Reuse boundary |
|---|---|---|
| Canonical asset/project validation | `video-editor/project_model.py` | Existing audio/video asset types and waveform validation (1–128 numeric peaks in [0,1]); do not add a parallel waveform field. |
| Audio analysis contract | `video-editor/tool_registry.py` → `audio.analyze_media` | Existing read-only schema is bounded to 1–600 analysis seconds and -80 to -10 dB threshold. Its description explicitly excludes beats and semantic audio recognition. |
| Audio analysis execution | `video-editor/project_tool_executor.py::_analyze_audio_media` | Uses local `ffprobe`/`ffmpeg` for stream metadata, silence and loudness. It checks storage-root containment and does not mutate the project. Extend this path only where appropriate. |
| Media import | `video-editor/cloudflare/public/index.html::importStudioMedia` → `POST /api/v1/jobs/{id}/assets` → `video-editor/cloudflare/src/index.js::importMediaAsset` | Existing authenticated private import already accepts MP3/WAV/M4A/AAC/OGG/FLAC, caps each file at 50 MB and project media at 200 MB, and persists a new asset/revision. Reuse it for completed voice recordings; do not create another upload route. |
| Existing waveform creation | `index.html` media preview helper (Web Audio decode/peak extraction) | Waveform samples are currently generated client-side during import and persisted with the asset; this is not the same as `audio.analyze_media`. Verify helper bounds and failure behavior before changing it. |
| Waveform display | `video-editor/cloudflare/public/studio.js::renderMediaBin` | Existing media-bin waveform bars render `asset.waveform.samples`; timeline waveform/zoom work should extend existing media/timeline presentation rather than duplicate it. |
| Timeline markers | Canonical `project.markers`, existing marker render/edit controls in `studio.js`, and registered `timeline.*marker` operations | Reuse the marker model and revision-safe executor for accepted beat suggestions; do not add a second marker collection. |
| Revision-safe edits/history | `video-editor/project_tool_executor.py` | All accepted marker/sync/effect edits must use existing atomic edit and undo/redo path. |
| Audio rendering/effects | `video-editor/mlt_engine/renderer.py` | Renderer already supports audio gain and fade effects and validates their parameters. It is explicitly an isolated prototype, not the production renderer. Any new effect must be allowlisted and verified against actual installed filters and real renders. |
| Browser/Worker tests | `video-editor/cloudflare/tests/studio-ui.test.mjs`, `video-editor/cloudflare/tests/worker.test.mjs` | Existing tests cover Studio controls and authenticated private media import. Extend these rather than creating duplicate test harnesses. |

### Exact existing test targets
- `video-editor/tests/test_quality_inspection.py`: existing `audio.analyze_media` contract, measured/missing-stream behavior, read-only revision guarantee and FFmpeg command construction.
- `video-editor/tests/test_project_model.py`: canonical project/asset/waveform validation.
- `video-editor/tests/test_project_tool_extensions.py`: executor operation and undo/redo extensions, including existing audio extraction tests. There is no `test_project_tool_executor.py` at the previously assumed path.
- `video-editor/tests/test_mlt_renderer.py`: audio track rendering, gain/fade allowlist and rejection tests.
- `video-editor/tests/test_pitch_preserving_speed_integration.py`: generated-media audio integration coverage and existing audio speed behavior.
- `video-editor/cloudflare/tests/studio-ui.test.mjs`: media-bin waveform, timeline/marker and UI wiring checks.
- `video-editor/cloudflare/tests/worker.test.mjs`: authenticated media import, private storage, size limits and project revision/checkpoint behavior.

### Unsupported assumptions and implementation cautions
- No beat-grid analysis operation or beat-specific UI was found in the inspected registry/executor/Studio interfaces. Beat candidates must be a new bounded read-only analysis result, while accepted beats should use existing marker operations.
- No browser voiceover recording controls or MediaRecorder workflow were found. The existing audio media import route is reusable, but browser recording, permission handling, cancellation and cleanup still need new UI behavior.
- No audio/video waveform-correlation synchronisation operation was found. Existing linked AV playback-speed synchronization is not source alignment and must not be represented as such.
- Existing audio effect support is limited to gain/fade in the inspected renderer path. The `effect.add` schema currently exposes gain/fade alongside colour effects, but this does not prove additional voice filters are installed or render correctly.
- Waveform samples are currently attached during browser import, whereas `audio.analyze_media` measures silence/loudness. Keep these responsibilities clear and avoid silently changing the read-only analysis contract.
- Local tool availability and actual filter support have not yet been established by a fresh execution environment; verify before exposing effects. Do not infer installed binaries from historical CI logs.

### Step 0 outcome
The interface and test map is established. The implementation sequence can proceed using the existing project model, analysis executor, private media import, marker model, atomic history, and renderer boundaries. No application code was changed in Step 0. No tests or GitHub Actions were run because this step was repository/interface inspection only.


## Step 3 implementation notes — Browser voiceover and private import

**Status:** Implemented and offline-CI verified on 2026-12-05.  
**Verified branch head:** `bc4b84197477f8d7c6f48aaebcbe25fe7b152e81`.  
**Verification:** [GitHub Actions run #694](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/47558914785) — success; 562 Python tests passed, 163 Node/Studio/Worker tests passed, JavaScript syntax checks and D1 migration validation passed. Blender was available and the real 3D integration test ran.

### Implementation
- Added `video-editor/cloudflare/public/voiceover.js` as a browser MediaRecorder controller with permission requested only from the explicit Start action.
- Studio controls now provide Start, Stop, Cancel and explicit Save. The recording UI shows elapsed time against a 10-minute cap and enforces a 45 MB client-side safety limit (below the Worker 50 MB upload cap).
- Finished recordings can be played in a local preview before saving. Temporary object URLs are revoked on discard, successful save and page exit. Media tracks are stopped on stop, cancel, permission failure, recorder error and page exit.
- Save creates a new audio asset through the existing authenticated `POST /api/v1/jobs/{id}/assets` route. WebM audio is accepted as audio, not misclassified as video. The Worker verifies the configured storage repository is private and rejects stale `X-Expected-Revision` values.
- Recordings remain in browser memory until the user explicitly saves them. No external audio API, public upload destination, new dependency, paid service or deployment was added.
- Added deterministic lifecycle tests for permission denial, successful stop, stream cleanup, cancellation, byte-limit rejection and unsupported capture APIs; added Studio and Worker contract tests.
- Added bounded, allowlisted high-pass and compressor filter compilation contracts. Their actual rendered audio quality still needs dedicated real-render verification before claiming the voice-effects acceptance gate is complete.

### Remaining Task 3.9 work
- Audio/video synchronisation suggestions, preview and revision-safe apply are not implemented yet.
- Real MLT/FFmpeg audio render tests for the high-pass and compressor effects remain required.
- Physical Android microphone, playback and save acceptance remains outstanding; offline CI does not prove device/browser permission behavior or hosted Worker configuration.
- Task 3.9 remains `in_progress`; this note closes only the voiceover implementation slice, not the full Advanced Audio Studio task.
