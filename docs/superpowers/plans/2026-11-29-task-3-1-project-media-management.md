# Task 3.1 — Project and Media Management Implementation Plan

**Status:** Approved and implemented — offline/code acceptance passed  
**Date:** 2026-11-29  
**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Branch:** `video-editor-lab`  
**Base commit inspected:** `e9a5dd270bf992d8097991b45df3793d69c4fc15`

## 1. Goal

Complete Task 3.1 without duplicating project/media-management features already implemented during Stage 1 and Stage 2. Preserve the current architecture and all existing behavior.

## 2. Audit evidence and existing functionality to reuse

The current branch already provides:
- Project checkpoints and revisions persisted by the Worker after successful editing operations.
- Saved-project listing, opening by project ID, last-opened project restoration, revision-safe rename, and recovery of checkpoints from failed or in-progress jobs.
- Media import with per-file, asset-count, and project-storage limits.
- Media-bin search by filename, media type, folder, and tag; folder filtering; persisted folder/tag organisation.
- Media relinking with media-type and revision checks while preserving the original asset ID and timeline references.
- Existing UI/Worker tests for these behaviors.

Do not rebuild these systems or introduce a new storage layer, database migration, provider, or dependency.

## 3. Verified gap and corrected source location

The saved-project manager has no search or status filter. The Worker returns the newest 100 saved projects. Users cannot quickly locate a project by name/ID or narrow the displayed recovery list by status.

**Source-location correction:** The saved-project manager markup and its `renderSavedProjects` / `loadSavedProjects` functions are in the inline application script in `video-editor/cloudflare/public/index.html`. They are not in `video-editor/cloudflare/public/studio.js`. The original plan named the wrong JavaScript file; this revision corrects that after inspecting the actual implementation.

Implement a lightweight client-side filter over the existing saved-project response. Clearly communicate that filtering applies to the newest 100 projects returned by the existing endpoint; do not imply that it searches older records outside that response.

## 4. Exact implementation scope

### Application and tests
1. `video-editor/cloudflare/public/index.html`
   - Add an accessible saved-project search input.
   - Add an accessible saved-project status selector with All, Queued, Running, Completed, and Failed choices.
   - Keep controls responsive on narrow mobile screens using the existing layout styles.
   - Retain the fetched saved-project array in memory in the existing inline script.
   - Filter case-insensitively by project name or project ID.
   - Apply the selected status filter without mutating the source array.
   - Re-render immediately when either filter changes.
   - Preserve existing newest-first API order, project open, rename, and refresh behavior.
   - Display a useful no-match state distinct from the no-projects state.
   - State that the current list covers the newest 100 saved projects.
   - Keep project values rendered with safe text nodes/textContent; do not introduce HTML injection.

2. `video-editor/cloudflare/tests/studio-ui.test.mjs`
   - Add regression checks for the search/status controls and unique IDs.
   - Verify source-level wiring for name/ID search, case-insensitive matching, status matching, combined filters, empty results, and the newest-100 limitation.
   - Keep existing project recovery, media search, organisation, and relinking tests intact.

### Project records
3. `video-editor/architecture/STAGE_3_EXECUTION_PLAN.md` (new)
   - Create the Stage 3 task ledger using the approved 14-task roadmap.
   - Mark Task 3.1 in progress until implementation and verification evidence is recorded.
   - Keep Tasks 3.2–3.14 not started.
   - Record already-existing project/media functionality as reused rather than newly implemented.

4. `PROJECT_STATE.md` (repository root)
   - Update the handoff after verification with Task 3.1 status, exact changed paths, commit, and CI evidence.
   - Keep hosted Worker and real Android-device acceptance explicitly outstanding.
   - Keep Stage 3 incomplete until remaining tasks and acceptance requirements are met.

5. `video-editor/architecture/CAPCUT_PARITY_CAPABILITIES.json`
   - Change capability statuses only if an exact catalogue entry is directly supported by the completed implementation and tests.
   - Do not mark unrelated, optional, hosted, or Android-only capabilities complete.

## 5. Explicit exclusions

- No new autosave implementation: existing successful edit transactions already persist revisioned project state. Retain that behavior.
- No changes to the Worker API, D1 schema/migrations, renderer, project model, media storage, or `studio.js`.
- No media-search rewrite: existing media-bin search, folder/tag organisation, and relinking remain unchanged.
- No cloud sync, collaboration, deployment, paid APIs, billing, or new dependencies.
- No changes to `main`; no merge, release, or deployment.

## 6. Test-first implementation sequence

1. Add focused regression checks to `studio-ui.test.mjs` and observe the expected failure against the current UI.
2. Add the HTML controls and minimal filtering implementation in the existing inline script in `index.html`.
3. Run focused Node tests:
   - `node --check` on the extracted inline application script (or equivalent syntax validation of the script content).
   - `node --test tests/studio-ui.test.mjs tests/worker.test.mjs`
4. Run the full existing CI suite:
   - `/usr/bin/python3 -m pytest tests -q` in `video-editor/`
   - `node --check public/studio.js`
   - `node --check src/index.js`
   - `node --test tests/*.test.mjs` in `video-editor/cloudflare/`
   - Apply all checked-in D1 migrations to an in-memory SQLite database.
5. Review exact diff and run logs; check no secrets, duplicate functionality, unrelated paths, or regressions.
6. Update Stage 3 ledger and project handoff with observed results; read every changed file back from GitHub.
7. Confirm final CI run is successful on `video-editor-lab` and tied to the final commit. If existing workflow path filters or unavailable execution prevent a fresh run, state that and do not substitute historical results.

## 7. Acceptance criteria

- Search locates saved projects by case-insensitive name or project ID.
- Status filter narrows the list to the selected status; combined filters work.
- Empty search/filter results are explained clearly.
- The UI does not claim to search beyond the newest 100 projects returned by the existing API.
- Existing project open, rename, refresh, recovery, media organisation/search, and relinking behavior remains intact.
- Focused tests and the full available CI suite pass with zero failures.
- Only approved paths on `video-editor-lab` are changed; `main` remains untouched.
- No deployment, merge, release, paid service, or billing change occurs.

## 8. Baseline verification before implementation

The latest observed workflow run before this plan:
- Run: [46254662101](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46254662101)
- Branch: `video-editor-lab`
- Commit: `e9a5dd270bf992d8097991b45df3793d69c4fc15`
- Result: success
- Python tests: 458 passed
- Node tests: 93 passed, 0 failed, 0 skipped
- D1 migration validation: passed

These are baseline results, not evidence that Task 3.1 changes have passed.


## 9. Implementation and verification record — 2026-11-29

- User explicitly approved the corrected plan before application-code changes.
- Implemented in `video-editor/cloudflare/public/index.html`, the actual file containing the saved-project manager markup and inline application script.
- Added regression coverage in `video-editor/cloudflare/tests/studio-ui.test.mjs`, including unique IDs, accessible controls, search by name/ID, case-insensitive matching, status and combined filters, no-match messaging, newest-100 disclosure, and inline-script syntax validation.
- Implementation commit: `db4b3e0a95a83807ea4755ed77abea8d9c94cbd8`.
- Final test-hardening commit: `e606dab99e4c591a7d3d22e87117aa9f9e97a782`.
- Verification: [GitHub Actions run #332](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46276025345) passed on `e606dab99e4c591a7d3d22e87117aa9f9e97a782`: 458 Python tests, 97 Node tests, 0 Node failures, both existing JavaScript syntax checks, inline application script syntax validation, and in-memory D1 migration validation.
- TDD process note: tests were committed before application code. The initial test-only CI run (#329) was superseded and cancelled before its Node test step ran, so a red test result was not observed in CI. The final suite passed after implementation.
- Existing project recovery, revision persistence, project open/rename, media search/organisation and relinking were reused without rebuilding them.
- Hosted Worker/private-media and actual Android-device acceptance remain outstanding. No deployment, merge, release, paid service, billing or production infrastructure change occurred.
