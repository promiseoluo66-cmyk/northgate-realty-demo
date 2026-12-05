# Task 3.9 Implementation Plan — Advanced Audio Studio

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Working branch:** `video-editor-lab`  
**Design approval:** 2026-12-05 — user approved the Advanced Audio Studio design  
**Plan status:** Awaiting user approval before application-code changes  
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
