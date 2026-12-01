# Task 3.4 — Project Quality and Recovery Implementation Plan

**Status:** Completed for offline/code acceptance; hosted/Android acceptance deferred  
**Design:** `docs/superpowers/specs/2026-11-30-task-3-4-project-quality-recovery-design.md`  
**Branch:** `video-editor-lab` only  
**Baseline:** Task 3.4 design commit `4195bcef77e4beed9b66535602be42657b68f3f6`

## Mandatory workflow

Follow `AGENTS.md`, `docs/superpowers/WORKFLOW.md` and `docs/superpowers/REVIEW_CHECKLIST.md`. Use test-first development. For each behavior, add a focused failing test, run it and record the red result, then implement the smallest change and prove green. Keep each change bounded. Re-read every changed file and inspect the exact diff. Run focused tests, full Python/Node suites, JavaScript syntax checks and offline D1 migration validation. Do not claim hosted or Android acceptance without performing it.

The user approved the design and this exact implementation plan before application changes began. Implementation and offline verification are now complete on `video-editor-lab`.

## Scope and exact files

Expected application files:
- `video-editor/cloudflare/migrations/0004_quality_recovery.sql` (new)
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

Expected documentation:
- This plan's progress/evidence section below.

Do not modify other files without stopping and explaining why a scope change is necessary. Do not change workflows, secrets, production configuration, billing, deployment or release files.

## Step 0 — Reconfirm baseline and trace data paths

1. Confirm current branch is `video-editor-lab` and record exact HEAD; confirm `main` is not the target.
2. Read the design and current governance documents again.
3. Trace the normal render and Task 3.3 export receipt generation to the authenticated Worker callback, D1 update, job/export API and Studio view.
4. Trace project/history checkpoint writes, revision-safe rename, authenticated project reads and runner internal job reads.
5. Confirm existing migrations and local test harness apply all migrations in order.
6. Check current status and existing diffs; do not overwrite unrelated work.

**Exit:** all data paths and existing constraints mapped; no application changes yet.

## Step 1 — Additive schema and receipt validation (test first)

1. Add Worker tests proving callback receipts are bounded, schema-validated, stripped of forbidden fields and persisted only through the callback-secret-authenticated endpoint.
2. Prove malformed, oversized, failed-render and unauthorized callbacks do not create a successful receipt or modify checkpoint fields.
3. Add migration `0004_quality_recovery.sql` with:
   - nullable `quality_receipt_json`
   - nullable `project_checkpoint_sha256`
   - nullable `history_state_sha256`
4. Implement receipt validation with strict allowed keys/types, bounded strings/arrays/integers, safe media metadata, checksum format and explicit coverage/semantic assessment values.
5. Store the receipt in the same lifecycle update as the job's terminal success, never on a failed or incomplete output.
6. Include the receipt only in existing authenticated job and export-history API responses; omit it from public/unauthenticated endpoints.

**Exit:** focused Worker tests pass and migration validation passes.

## Step 2 — Produce video and audio receipts (test first)

1. Add Python runner tests for normal video and audio export callback payloads, including verified metadata and SHA-256.
2. Test missing output, FFprobe failure, invalid media stream, oversized output, timeout and upload failure; none may produce a completed receipt.
3. Extend the existing `inspect_render_output` and `inspect_audio_export` result paths only as needed to create the bounded shared receipt shape.
4. Pass receipts through the existing callback. Do not add a new scanning process or runtime dependency.
5. Ensure reports clearly distinguish verified stream metadata, analysis coverage, heuristic review flags, and semantic quality not evaluated.

**Exit:** focused runner tests pass; existing renderer and inspection tests remain green.

## Step 3 — Verify checkpoint integrity (test first)

1. Add Worker tests proving a positive `project_revision` must equal `project_json.revision`; mismatch is rejected before any database update.
2. Add tests for SHA-256 creation on project/history writes, exact digest verification on reads, tampered project JSON, tampered history JSON, revision mismatch, malformed JSON, and missing/legacy digests.
3. Add tests for revision-safe rename updating project and history digests atomically with the JSON.
4. Implement digest calculation using Web Crypto SHA-256 over the exact UTF-8 JSON text persisted.
5. Update callback storage so each changed JSON snapshot and digest are committed in the same D1 statement/transaction boundary available in the existing code path.
6. Verify digests before the authenticated project API returns a checkpoint and before the runner internal endpoint returns checkpoint/history data.
7. For legacy rows, establish a one-time digest baseline with a conditional update; label it `baseline_established`, never `verified` as a historical claim.
8. On tampering or mismatch, fail closed. Do not mutate the suspect checkpoint or silently roll back.

**Exit:** all integrity and legacy baseline tests pass; existing project-save/rename/undo/redo tests remain green.

## Step 4 — Surface receipts and recovery state in Studio (test first)

1. Add Studio tests for verified video receipts, verified audio receipts, incomplete analysis coverage, review flags, semantic-not-evaluated disclosure, verified checkpoints and legacy baseline state.
2. Add tests proving corrupt checkpoint responses display a clear failure and do not enable resume/edit actions.
3. Add tests proving active jobs remain read-only and failed jobs with valid verified checkpoints can use the existing reopen/continue flow.
4. Implement safe DOM rendering using text nodes/textContent; do not inject receipt or API text as HTML.
5. Display media type, verification state, duration, video dimensions/frame rate or audio codec, file size, checksum, coverage and review flags.
6. Display checkpoint revision, saved time and verification status. Clearly explain that black/freeze/silence are review flags, not proof of bad content.

**Exit:** focused Studio tests and syntax checks pass.

## Step 5 — Full regression and specialist review

1. Run focused Python tests for quality inspection and Cloudflare runner.
2. Run focused Node Worker and Studio tests.
3. Run full Python and Node suites.
4. Run JavaScript syntax checks and validate every checked-in D1 migration in order.
5. Review security: callback authentication, size bounds, digest exactness, revision checks, fail-closed reads, no public receipt exposure, safe text rendering, no secrets/paths/URLs in receipts.
6. Review recovery: failed render preserves latest validated checkpoint; invalid receipts never mark output complete; corrupted snapshots cannot be edited or rendered; legacy baseline is clearly distinguished.
7. Review maintainability, scope and regression risk from separate engineering, security, testing and UX perspectives (same-session role reviews; do not claim separate agents).
8. Re-fetch all changed files and verify exact committed content and branch.
9. If a test fails, fix only within approved scope and rerun the relevant suites plus full CI.

**Exit:** no Critical or Important review findings; all offline/code acceptance tests green.

## Step 6 — Documentation and CI evidence

1. Update `video-editor/architecture/STAGE_3_EXECUTION_PLAN.md` and `video-editor/PROJECT_STATE.md` only after application tests pass.
2. Record exact behavior, limitations, test totals, commit SHA and deferred hosted/Android acceptance.
3. Commit changes only to `video-editor-lab`.
4. Verify GitHub Actions completed successfully on the exact final application commit.
5. Verify `main` was not modified and no deployment/merge/release occurred.

## Acceptance checklist

- [x] Authenticated video/audio outputs store a validated bounded technical receipt.
- [x] Receipt available only from authenticated job/export API.
- [x] Studio displays technical facts, coverage and heuristic review flags with semantic limits.
- [x] Callback revision mismatch is rejected before D1 mutation.
- [x] New project/history snapshots receive SHA-256 digests.
- [x] Project/history reads verify digests and project revision.
- [x] Legacy rows get a conditional one-time baseline labelled accurately.
- [x] Tampered or mismatched checkpoints fail closed.
- [x] Rename updates project/history digests with the revision-safe write.
- [x] Failed jobs with valid checkpoints can be reopened and resumed at exact saved revision.
- [x] Invalid receipt, render or callback paths preserve last valid checkpoint.
- [x] Focused and full test suites, JS syntax, D1 validation pass.
- [x] Fresh Actions run passes on final application commit.
- [x] No Critical or Important review findings.
- [x] Hosted Worker/private-storage and Android acceptance are either completed with evidence or explicitly deferred.
- [x] `main` unchanged; no deployment, merge or release.

## Explicitly not authorized

Deployment, publishing, merge to `main`, release creation, production configuration/secrets changes, billing activation, paid providers/dependencies, semantic AI scoring, destructive repair/rollback, automatic checkpoint overwrite, or unrelated features.

## Final implementation evidence

- **Application commit:** `3a59da28403abc74eabf141a9511c1d6b930863a`
- **Application verification:** [GitHub Actions run #463](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46541507534) — success.
- **Documentation verification:** [GitHub Actions run #465](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46541843446) — success.
- **Python:** 468 passed.
- **Node/Studio/Worker:** 127 passed, 0 failed.
- **Additional checks:** JavaScript syntax checks passed; all checked-in D1 migrations applied successfully to in-memory SQLite.
- **Documentation commits:** architecture record `9148881eafefa02fb5d846b3c372d1528d0f1444`; project state `cd71089af96ac47a96680da00bfd0a4569fbe40e`.
- **Scope review:** changes stayed within the planned Task 3.4 files plus this plan. `video-editor/cloudflare/public/studio.js` and `video-editor/tests/test_quality_inspection.py` were inspected but did not need modification; the existing inline Studio controller and source-quality inspection/tests were reused.
- **Deferred:** hosted Cloudflare Worker/D1/private-storage acceptance and real Android-device acceptance. No deployment, merge, release, billing activation, paid service, new dependency or production configuration/secret change.
- **Branch safety:** all writes targeted `video-editor-lab`; `main` was not modified.

## Progress and evidence

- [x] Design approved by user.
- [x] Implementation plan approved by user.
- [x] Baseline rechecked; branch was `video-editor-lab`, with `main` left untouched.
- [ ] Separate pre-implementation red-phase evidence captured for every behavior. **Process deviation:** focused regression tests were added and exercised in the implementation cycle, but a red-phase run was not recorded for every behavior.
- [x] Schema and receipt implementation — migration `0004_quality_recovery.sql`; bounded authenticated video/audio receipts.
- [x] Runner receipt implementation — verified video/audio metadata and SHA-256; failed/incomplete output cannot store a successful receipt.
- [x] Checkpoint integrity implementation — exact-text SHA-256 digests, revision equality, legacy baseline and fail-closed verification across reads and mutation paths.
- [x] Studio quality/recovery UI — safe text rendering, receipts, limitations, checkpoint status and saved timestamp.
- [x] Full regression/security review — no Critical or Important findings; same-session specialist perspectives, not independent agents.
- [x] Documentation and final CI — architecture/project-state records updated; application CI #463 and documentation CI #465 both succeeded.
