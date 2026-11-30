# Task 3.3 — Export and Delivery System Implementation Plan

**Status:** Implemented; offline CI passed. Hosted Worker/private-storage and Android acceptance remain deferred.
**Target:** `promiseoluo66-cmyk/northgate-realty-demo` / `video-editor-lab`
**Design:** `docs/superpowers/specs/2026-11-30-task-3-3-export-delivery-design.md`
**Baseline:** `7c9a44edf5f67b12520fa8f2126246255caba2db`

## Scope and constraints
Implement the approved design only. Reuse existing render, caption, Worker, runner, private-storage and job components. No main-branch edits, deployment, merge, release, production configuration, paid service, billing activation, new dependency, or secret changes.

## Step 0 — Reconfirm baseline and map execution path
- Re-read repository instructions, design, renderer signature and supported profile/codec settings, export tool handler, Worker job creation/callback/download routes, D1 schema, runner dispatch workflow, Studio markup and tests.
- Confirm the current branch head is still the stated baseline. If it moved, inspect and reconcile before editing.
- Document whether existing jobs can represent multiple exports safely. Prefer extending the existing lifecycle if it can; otherwise add a dedicated bounded export record/table and migration.
- Inspect workflow triggers and limits before using Actions. Do not trigger unnecessary runs.

**Verification:** exact current files and route contracts recorded; no code changes.

## Step 1 — Video export settings (test first)
- Add backend tests for supported dimensions/profile/frame rate/quality values, invalid values, unsupported codec combinations, and no project mutation on export.
- Extend the existing `render.export` schema and executor only with settings supported by the MLT renderer.
- Update renderer profile/quality configuration without changing default output behavior.
- Add Studio controls with accessible labels, safe defaults and clear validation.
- Ensure filenames remain safe MP4 basenames and existing files are never overwritten.

**Verification:** focused Python tests; renderer command/profile assertions; Studio DOM and interaction tests; real MLT/FFmpeg probe integration test when CI has the dependencies.

## Step 2 — Audio-only project export (test first)
- Inspect renderer output and existing audio extraction helpers to choose the safest reusable mix-export path.
- Add explicit export format allowlist (only formats verified in the current environment), bounded settings, and safe output naming.
- Add ffprobe validation for audio stream presence, duration and non-empty output.
- Store completed audio output through the existing private storage and authenticated delivery model.
- Reject missing audio, unsupported codecs, malformed settings and oversized/timeout outputs safely.

**Verification:** unit tests with mocked FFmpeg, invalid-input/failure cleanup tests, and a real short synthetic audio integration test where available. If safe end-to-end delivery cannot be supported by the current runner/Worker architecture, stop and report the exact blocker rather than introducing an unreviewed external service.

## Step 3 — Caption export workflow (test first)
- Reuse `VideoEditorCaptionIO.exportSubtitleTrack`; do not create a second serializer.
- Validate selected text track and supported SRT/VTT format.
- Improve safe filename construction, accessible success/error state and empty/invalid cue handling.
- Preserve local sidecar download semantics; captions remain separate from rendered video unless existing renderer explicitly supports burn-in.

**Verification:** expand caption I/O tests for edge cases and Studio UI tests for format, missing selection, safe filename and status feedback.

## Step 4 — Durable export queue/history (test first)
- Define the export lifecycle and identifiers; reuse existing job state/dispatch if it safely models each export independently.
- If not, add the smallest D1 migration/table for export records with owner/project association, type/settings, status, timestamps, bounded progress, safe output metadata and failure message.
- Add authenticated API endpoints to create/list/read exports and obtain completed downloads. Validate ownership on every endpoint.
- Add duplicate-submission protection and bounded history/retention. Never expose raw private asset URLs, tokens or filesystem paths.
- Connect Studio UI to server-confirmed states; provide queued/running/completed/failed states, refresh, completed download and safe retry only for terminal failures.
- Poll only while a visible active queue exists, with bounded intervals and cleanup when the view is left.

**Verification:** Worker tests for auth, ownership, invalid states, queue bounds, duplicate requests, missing outputs and download headers; Studio tests for all states and no false completion.

## Step 5 — End-to-end delivery and recovery hardening
- Confirm private repository visibility before output upload.
- Ensure output names, extensions and content types agree.
- Verify completed artifacts with ffprobe before marking complete.
- Ensure failed or partial outputs are not offered for download and temporary files are cleaned safely.
- Preserve saved project JSON, revision and history on render failure.
- Add bounded output-size and render-time safeguards; report accurate failure states.

**Verification:** runner tests for success/failure callbacks, artifact verification and cleanup; Worker download tests; regression tests for existing video job flow.

## Step 6 — Full regression, security and QA review
- Run focused tests first, then full Python and Node suites and D1 migration validation through the existing GitHub Actions workflow.
- Observe the TDD red phase before implementation for each independently testable feature.
- Review exact diff and branch head; read back every changed file.
- Perform architecture, implementation, debugging, testing, security/cost and final QA perspectives using `docs/superpowers/REVIEW_CHECKLIST.md`.
- Update Stage 3 ledger and `PROJECT_STATE.md` only after successful verification; mark deferred hosted/Android acceptance accurately.
- Record CI run ID, commit, test counts, findings and any deferred limitations.

**Acceptance:** all approved design criteria supported by test evidence; no Critical or Important findings; fresh CI pass tied to final application commit. If any essential criterion cannot be verified safely, report BLOCKED rather than claiming completion.

## Expected file boundaries (subject to baseline inspection)
- `video-editor/mlt_engine/renderer.py`
- `video-editor/project_tool_executor.py`
- `video-editor/tool_registry.py`
- `video-editor/tests/test_render_export_operation.py`
- `video-editor/tests/test_mlt_renderer.py`
- `video-editor/cloudflare/src/index.js`
- `video-editor/cloudflare/public/studio.js`
- `video-editor/cloudflare/public/index.html`
- `video-editor/cloudflare/public/caption_io.js` (only if an actual serializer defect is found; otherwise reuse unchanged)
- Relevant Worker, Studio, runner and migration tests.
- A new numbered SQL migration only if existing `jobs` schema cannot represent independent exports.
- `video-editor/architecture/STAGE_3_EXECUTION_PLAN.md`
- `video-editor/PROJECT_STATE.md`
- This plan's progress/evidence notes.

No other paths may be changed without stopping for approval.

## Approval gate
Implementation begins only after the user explicitly approves this exact plan. Approval does not authorise deployment, merge, publication, production changes, billing or paid services.


## Execution record — 2026-11-30

**Approval and baseline**
- The user approved this exact implementation plan before application code changes.
- The working branch was `video-editor-lab`; the pre-implementation branch head was `875d4d637ed95ece91e37eb2ad5987b450aca789`, containing the approved design and plan only.
- `main` was not modified.

**Test-first evidence**
- Red-phase Actions run [#342](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46397208957) observed the expected failure: the existing `render.export` contract rejected the new output settings while 459 existing Python tests passed.
- The final renderer integration tests exercise real MLT output settings and an audio-only M4A export produced from a synthetic project audio mix.

**Implemented**
- Video MP4 export now accepts only bounded dimensions, supported frame rates and renderer-supported quality presets. Default project profiles remain unchanged unless an export override is supplied.
- Audio-only export renders the saved project mix, encodes M4A/MP3/WAV through FFmpeg, verifies the audio-only stream with ffprobe, and rejects missing audio, unsafe names, timeouts and oversized output.
- Caption sidecar export reuses the existing SRT/VTT serializer and validates track state, output size, format and safe language-based filenames.
- Migration `0003_export_delivery.sql` extends the existing jobs lifecycle with separate export job records, parent-project association, idempotency keys, safe output metadata and stage-progress values.
- Studio provides export controls, durable history, authenticated downloads and retry of failed exports. Project APIs cannot treat export snapshots as editable project records.
- The runner bypasses AI providers for export jobs, uses the existing private GitHub release-asset path, verifies output before completion and removes an uploaded asset if the completion callback fails.

**Final verification**
- Final offline CI: [run #387](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46400996977).
- Result: **467 Python tests passed; 110 Node tests passed; all checked-in D1 migrations applied successfully to in-memory SQLite.**
- The CI tests mock GitHub dispatch, D1 request handling and release-asset upload; the real MLT/FFmpeg render and audio encoding paths are exercised locally within the CI runner.

**Review**
- Outcome: **PASS WITH DEFERRED MINORS**.
- No Critical or Important findings remain. Specialist perspectives were completed by this same ChatGPT session, not independent agents.
- Export records and downloads are scoped to their parent project and require the existing app token. The existing application still has a shared app-token identity, not separate per-user accounts; multi-user isolation remains a future collaboration concern.
- Progress values are stage estimates, not frame-accurate render percentages.

**Deferred acceptance and safety**
- No production Cloudflare Worker/D1 configuration or live GitHub release-asset upload was changed or tested. The repository has no authorised production deployment configuration for this task.
- Android-device interaction and download acceptance remain deferred.
- No deployment, merge, release, publication, billing activation, paid service, new dependency or secret change was performed.
- Stage 3 remains in progress; Task 3.4 is next.
