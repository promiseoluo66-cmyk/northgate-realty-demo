# Task 3.1 — Project and Media Management Implementation Plan

**Status:** Awaiting user approval of this exact implementation plan  
**Date:** 2026-11-29  
**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Branch:** `video-editor-lab`  
**Base commit inspected:** `e9a5dd270bf992d8097991b45df3793d69c4fc15`

## 1. Goal

Complete Task 3.1 without duplicating the project/media-management features already implemented during Stage 1 and Stage 2. Preserve the current architecture and all existing behavior.

## 2. Audit evidence and existing functionality to reuse

The current branch already provides:
- Project checkpoints and revisions persisted by the Worker after successful editing operations.
- Saved-project listing, opening by project ID, last-opened project restoration, revision-safe rename, and recovery of checkpoints from failed or in-progress jobs.
- Media import with per-file, asset-count, and project-storage limits.
- Media-bin search by filename, media type, folder, and tag; folder filtering; persisted folder/tag organisation.
- Media relinking with media-type and revision checks while preserving the original asset ID and timeline references.
- Existing UI/Worker tests for these behaviors.

Do not rebuild these systems or introduce a new storage layer, database migration, provider, or dependency.

## 3. Verified gap to address

The media bin has search and folder filtering, but the saved-project manager has no search or status filter. The Worker currently returns the newest 100 saved projects. Users therefore cannot quickly locate a project by its name/ID or narrow the displayed recovery list by status.

Implement a lightweight client-side filter over the existing saved-project response. Clearly communicate that filtering applies to the newest 100 projects returned by the existing endpoint; do not imply that it searches older records outside that response.

## 4. Exact implementation scope

### Application files
1. `video-editor/cloudflare/public/index.html`
   - Add an accessible saved-project search input.
   - Add an accessible saved-project status selector with All, Queued, Running, Completed, and Failed choices.
   - Keep the controls responsive on narrow mobile screens.
   - Preserve the existing saved-project list, open, rename, and refresh controls.

2. `video-editor/cloudflare/public/studio.js`
   - Retain the fetched saved-project array in memory.
   - Filter case-insensitively by project name or project ID.
   - Apply the selected status filter without mutating the source array.
   - Re-render immediately when either filter changes.
   - Preserve existing newest-first ordering from the API.
   - Display a useful no-match state distinct from the no-projects state.
   - State that the current list covers the newest 100 saved projects.
   - Keep project values rendered with safe text nodes/textContent; do not use HTML injection.

3. `video-editor/cloudflare/tests/studio-ui.test.mjs`
   - Add regression tests for the search/status controls and unique IDs.
   - Assert filtering by name/ID, status matching, case-insensitive matching, combined filters, empty results, and the newest-100 limitation.
   - Keep existing project recovery, media search, organisation, and relinking tests intact.

### Project records
4. `video-editor/architecture/STAGE_3_EXECUTION_PLAN.md` (new)
   - Create the Stage 3 task ledger using the approved 14-task roadmap.
   - Mark Task 3.1 as in progress until all implementation and verification evidence is recorded.
   - Keep Tasks 3.2–3.14 not started.
   - Record already-existing project/media functionality as reused rather than newly implemented.

5. `PROJECT_STATE.md`
   - Update the handoff after verification with Task 3.1 status, exact changed paths, commit, and CI evidence.
   - Keep hosted Worker and real Android-device acceptance explicitly outstanding.
   - Keep Stage 3 incomplete until the remaining tasks and acceptance requirements are met.

6. `video-editor/architecture/CAPCUT_PARITY_CAPABILITIES.json`
   - Change capability statuses only if the exact catalogue entry is directly supported by the completed implementation and tests.
   - Do not mark unrelated, optional, hosted, or Android-only capabilities complete.

## 5. Explicit exclusions

- No new autosave implementation: existing successful edit transactions already persist revisioned project state. Verify and retain that behavior.
- No changes to the Worker API, D1 schema/migrations, renderer, project model, or media storage.
- No media-search rewrite: existing media-bin search, folder/tag organisation, and relinking remain unchanged.
- No cloud sync, collaboration, deployment, paid APIs, billing, or new dependencies.
- No changes to `main`; no merge, release, or deployment.

## 6. Test-first implementation sequence

1. Add focused tests for the saved-project search/status behavior and observe the expected failure.
2. Add the HTML controls and minimal client-side filtering implementation.
3. Run focused Node tests:
   - `node --check public/studio.js`
   - `node --test tests/studio-ui.test.mjs tests/worker.test.mjs`
4. Run the full existing CI suite:
   - `/usr/bin/python3 -m pytest tests -q` in `video-editor/`
   - `node --check public/studio.js`
   - `node --check src/index.js`
   - `node --test tests/*.test.mjs` in `video-editor/cloudflare/`
   - Apply all checked-in D1 migrations to an in-memory SQLite database.
5. Review exact diff and run logs; check no secrets, duplicate functionality, unrelated paths, or regressions.
6. Update Stage 3 ledger and project handoff with observed results; read every changed file back from GitHub.
7. Confirm final CI run is successful on `video-editor-lab` and tied to the final commit.

## 7. Acceptance criteria

- Search locates saved projects by case-insensitive name or project ID.
- Status filter narrows the list to the selected status; combined filters work.
- Empty search/filter results are explained clearly.
- The UI does not claim to search beyond the newest 100 projects returned by the existing API.
- Existing project open, rename, refresh, recovery, media organisation/search, and relinking behavior remains intact.
- Focused tests and full CI pass with zero failures.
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

These are baseline results, not evidence that the Task 3.1 change has passed.
