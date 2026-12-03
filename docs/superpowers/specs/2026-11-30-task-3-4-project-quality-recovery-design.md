# Task 3.4 — Project Quality and Recovery Design

**Status:** Draft pending user approval  
**Target:** `promiseoluo66-cmyk/northgate-realty-demo` / `video-editor-lab`  
**Baseline:** `2aff9322541423791c91725f1cf0cb93a3a36f7b`

## Goal

Make the editor's existing technical quality checks useful after a render, and make saved project checkpoints verifiably safe to reopen or resume after a failed workflow. Reuse the current FFprobe/FFmpeg inspection, MLT render receipts, D1 job records, Worker callback boundary, project validator and undo/redo implementation.

This is an engineering-quality and recovery task, not an AI semantic review feature. Black frames, freeze intervals and silence are review flags; they must never be presented as proof that a video is artistically or semantically wrong.

## Baseline findings

### Existing quality capabilities

- `ProjectToolExecutor._inspect_media_quality` already measures source-video streams, dimensions, frame rate, black intervals and silence with bounded FFprobe/FFmpeg calls. It is read-only and reports semantic assessment as `not_evaluated`.
- `cloudflare/runner.py::inspect_render_output` already verifies the rendered video stream, duration and size, computes SHA-256, and reports black/freeze/silence intervals with explicit semantic non-assessment.
- `inspect_audio_export` verifies standalone audio stream, duration and output size.
- The normal render path writes a local `report.json` containing the render receipt. The completion callback currently does not persist that receipt into D1 or expose it through the authenticated job API.
- Export execution also creates a receipt, but export history does not currently provide a durable quality-inspection view.

### Existing recovery capabilities

- The runner checkpoints a validated base project before planning, saves the edited project and bounded undo/redo state before rendering, and reports the latest checkpoint on render failure.
- Worker callbacks persist `project_json`, `project_revision` and `history_state_json`; saved-project listing includes recoverable in-progress and failed jobs.
- Studio can reopen a failed job and continue from its saved checkpoint. The manual-edit route already allows completed or failed projects when their revision matches.
- `ProjectToolExecutor` validates the canonical project and each undo/redo snapshot when the runner reconstructs the editor.
- The Worker checks the size and basic shape of callback snapshots, but does not currently require `project_json.revision` to equal `project_revision`, or verify that stored project/history JSON still matches an integrity digest when it is read back.

## Approved design proposal

### 1. Persist technical quality receipts

- Add a narrowly scoped D1 field, `quality_receipt_json`, to the existing `jobs` table. Do not create a second job or receipt queue.
- Extend the trusted internal callback to accept a bounded, validated `quality_receipt` object (maximum 100 KB). Reject malformed or oversized receipts; do not store filesystem paths, signed URLs, credentials or raw FFmpeg logs.
- Pass the actual receipt from both normal video renders and Task 3.3 video/audio export jobs. Audio receipts should include a SHA-256 digest and verified stream/duration/size metadata, matching the video receipt's provenance.
- Expose receipts only through existing authenticated job and export-history responses.
- Show a readable Studio summary: media type, technical verification status, duration, dimensions or audio codec, file size, checksum, analysis coverage and review flags. Explain that black/freeze/silence flags require human review and that semantic visual/audio quality was not evaluated.
- Keep the existing source-media inspection tool read-only and distinct from the final-output receipt. Reuse its measurement conventions; do not add another serializer or duplicate FFmpeg scanner.

### 2. Add checkpoint integrity verification

- Add two nullable D1 fields: `project_checkpoint_sha256` and `history_state_sha256`.
- When the trusted Worker callback stores a project checkpoint or history snapshot, compute SHA-256 over the exact JSON text being persisted and save the matching digest in the same D1 update.
- Require a supplied `project_revision` to be a positive integer equal to `project_json.revision`. Reject a mismatch before modifying the row.
- Before the authenticated project API returns a checkpoint, and before the runner's internal job endpoint returns a project/history snapshot, recompute and compare the corresponding digests. Also confirm the database revision equals the project document revision.
- If a legacy row has no digest, establish an integrity baseline once from its currently stored JSON using a conditional update. Report that state as `baseline_established`, not as a prior verification. New checkpoints must be marked `verified`.
- If a digest or revision check fails, fail closed: do not open, edit, render, overwrite, or silently roll back the affected checkpoint. Return a clear error and preserve the stored evidence for investigation.
- Update both digests when the existing revision-safe project rename changes the project and undo history. Reuse the existing optimistic revision check.
- Continue validating undo/redo snapshots with the existing Python `validate_project` path when the runner reconstructs a `ProjectToolExecutor`.

### 3. Make recovery state visible and testable

- Show whether an opened checkpoint is verified or has only had a legacy integrity baseline established, with its revision and saved timestamp.
- For a failed job with a verified checkpoint, clearly identify the saved revision as recoverable and retain the existing reopen-and-continue flow.
- Do not add a destructive "repair" or automatic rollback action. Recovery means reopening the last validated canonical checkpoint and continuing through the existing revision-safe manual-edit path.
- On a corrupt checkpoint, Studio must display the verification failure and must not imply that recovery succeeded.
- Preserve the existing rule that active jobs are read-only until the Worker reports a completed or failed state with a valid checkpoint.

## Architecture and file boundaries

- D1: one additive migration for the quality receipt and checkpoint digest fields.
- Worker: trusted callback validation/storage, digest verification, authenticated job/export response fields, and revision-safe rename digest updates.
- Python runner: attach the measured video/audio receipt to completion callbacks; preserve existing checkpoint-before-render and failure-checkpoint behavior.
- Studio: render the quality summary and checkpoint verification/recovery state using text-safe DOM updates.
- Tests: Python runner/receipt tests, Worker callback and integrity tests, Studio rendering tests, and full existing regression suites.

Expected paths (subject to implementation-plan confirmation):

- `video-editor/cloudflare/migrations/0004_quality_recovery.sql`
- `video-editor/cloudflare/src/index.js`
- `video-editor/cloudflare/runner.py`
- `video-editor/cloudflare/public/index.html`
- `video-editor/cloudflare/public/studio.js`
- `video-editor/cloudflare/tests/worker.test.mjs`
- `video-editor/cloudflare/tests/studio-ui.test.mjs`
- `video-editor/tests/test_cloudflare_runner.py`
- `video-editor/tests/test_quality_inspection.py`
- `video-editor/architecture/STAGE_3_EXECUTION_PLAN.md`
- `video-editor/PROJECT_STATE.md`

No workflow file, production secret, deployment configuration or unrelated project path should be changed.

## Security, cost and failure handling

- Remain within the current $0 budget. No new dependency, provider, paid service or billing activation.
- Keep write access to `video-editor-lab` only; `main` remains untouched.
- Only callback-secret-authenticated Worker requests may persist render receipts or checkpoint digests.
- Continue enforcing existing JSON size limits, bounded FFmpeg timeouts/output size, private asset storage and authenticated downloads.
- Do not expose internal filesystem paths, FFmpeg logs, tokens or private asset URLs in quality receipts or public API responses.
- A failed render must not create a successful quality receipt. The latest successfully saved project/history checkpoint must remain recoverable even when rendering, quality inspection or upload fails.
- If a quality scan is incomplete or a tool is unavailable, report the measured coverage or explicit inspection failure; never manufacture a pass.

## Acceptance criteria

1. Successful video renders and audio/video exports persist a bounded technical receipt and expose it only through authenticated job/history APIs.
2. Studio displays measured technical information and review flags without making semantic or artistic quality claims.
3. Callback revision mismatch is rejected before any D1 mutation.
4. Project and history digests are created and verified; tampered JSON or revision mismatch is blocked from API open and runner execution.
5. Legacy rows without digests can be opened only after a clearly labelled one-time baseline is established.
6. A failed job with a valid checkpoint can be reopened and resumed at the exact saved revision; stale revisions and corrupt history are rejected.
7. Failed render, receipt-validation and callback paths preserve the last valid checkpoint and never label an incomplete output as complete.
8. TDD red-phase evidence, focused tests, full Python/Node suites, JavaScript syntax checks and offline D1 migration validation all pass in a fresh Actions run tied to the final application commit.
9. Review finds no Critical or Important issue. Hosted Worker/private-storage and Android-device acceptance remain separately labelled if not performed.

## Explicit exclusions

- Semantic scene understanding, aesthetic scoring, automated keep/delete decisions, AI grading or claims that black/silence detection proves bad content.
- Automatic repair, destructive rollback, overwriting checkpoints or discarding undo/redo history.
- Per-user account/tenant redesign; the existing shared app-token model remains unchanged.
- New services, paid infrastructure, new runtime dependencies or production account configuration.
- Deployment, merge to `main`, release or publication.

## Approval gate

This is a design proposal only. Do not create the implementation plan or change application code until the user explicitly approves this design. After design approval, create a separate exact-path, test-first implementation plan and obtain approval of that plan before code changes.
