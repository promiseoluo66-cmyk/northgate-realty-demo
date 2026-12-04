# Layer 3 — Creative Colour Finishing: Implementation Plan

Date: 2026-12-03
Branch: video-editor-lab
Design: docs/superpowers/specs/2026-12-03-layer-3-creative-colour-design.md

## Baseline

The accepted Layer 1/2 colour effects use the canonical effect stack and MLT renderer. Current accepted CI baseline is 524 Python tests and 137 Node tests. The branch head at planning start is 0a5cad082fe75b666e1842c2b5922a44efb7ba30. No production code is changed in this planning commit.

## Execution rules

- Follow test-first red/green/refactor for each behaviour. Record the failing test output before implementation.
- Work in small commits on video-editor-lab only.
- Before changing renderer code, probe filter availability and supported options in the same pinned CI environment.
- Preserve existing effect ordering, undo/redo, private media limits and project revision/checkpoint rules.
- Do not add a new dependency or paid service.
- Run targeted tests after each task; run the complete repository CI at the final head.
- Do not merge, deploy, release, publish or modify main.

## Task sequence

### 3.8-L3.1 — LUT validation and private asset lifecycle

**Status:** complete  
**Implementation head:** e911449d0a39205f5e84fc7514b3fecf8ab618cf  
**Verification:** [GitHub Actions run #635](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/47147008130) — 536 Python tests, 141 Node/Studio/Worker tests, filter probes, Blender integration, JavaScript checks and D1 migrations passed.

1. Inspect existing upload/import routes, project asset registration, private storage and asset download code.
2. Add tests first for valid .cube parsing and malformed, oversized, binary, NUL, duplicate-header, missing-header, invalid-size, non-finite, wrong-entry-count and unsupported-directive cases.
3. Implement a strict parser with explicit byte, line, dimension and entry limits.
4. Add a dedicated import operation/route only where existing asset APIs do not already provide the required safe path. Register the LUT as a project asset; persist through the existing private asset mechanism.
5. Add tests proving transaction rollback and path containment; no path or URL is accepted from effect parameters.

**Delivered:** video-editor/cube_lut.py parses the bounded 3D .cube subset (UTF-8, no NUL/BOM, 16 MiB cap, 512-byte line cap, dimensions 2–65, exact RGB rows, finite values in [-16,16], valid domain). The existing authenticated /api/v1/jobs/{id}/assets route now accepts .cube LUTs, validates the bounded request stream before upload, stores the asset in the existing private GitHub Release storage, and adds it to the project with the normal revision/checkpoint/undo transaction. project_model.py recognizes only .cube LUT assets up to 16 MiB and rejects media duration metadata. The runner revalidates downloaded LUT bytes and rejects symlink/path escapes. No effect parameter accepts a path, URL or release asset ID.

### 3.8-L3.2 — LUT effect and renderer

**Status:** complete — covered by final CI run #654.
1. Add failing tool/project/executor tests for an effect referencing a project LUT asset ID.
2. Probe lut3d support and MLT option names in CI.
3. Resolve the asset ID through the project manifest into the private render root, validate containment and compile the fixed filter.
4. Test missing/unregistered IDs, traversal attempts, disabled state, ordering, and a real decoded-pixel change.
5. Wire a .cube import/apply UI in the existing colour section.

### 3.8-L3.3 — Film grain

**Status:** complete — covered by final CI run #654.
1. Probe FFmpeg noise filter options in CI.
2. Add failing schema/model/executor/renderer tests.
3. Implement bounded intensity, temporal behaviour and neutral/off identity.
4. Add real decoded-pixel and render-order tests; wire Studio controls.

### 3.8-L3.4 — Vignette

**Status:** complete — covered by final CI run #654.
1. Probe FFmpeg vignette options in CI.
2. Add failing schema/model/executor/renderer tests.
3. Implement bounded angle/strength controls and neutral identity.
4. Verify centre/edge pixel behaviour on a generated test frame; wire Studio controls.

### 3.8-L3.5 — Sharpening

**Status:** complete — covered by final CI run #654.
1. Probe FFmpeg unsharp options in CI.
2. Add failing schema/model/executor/renderer tests.
3. Implement bounded luma/chroma size and amount controls with safe maximums.
4. Verify real decoded-pixel changes and neutral identity; wire Studio controls.

### 3.8-L3.6 — Reusable colour presets

**Status:** complete — project-scoped browser persistence verified; cross-device sync is not in scope.
1. Define strict preset schema and test unknown effects, invalid names, oversized lists and invalid parameters.
2. Add tests for applying a preset through the existing effect lifecycle, including one-step undo and redo.
3. Implement a small built-in set and project-local custom preset save/reapply only using validated effect definitions.
4. Wire preset selection/save/apply controls and verify mobile layout and status feedback.

### 3.8-L3.7 — Reconciliation and final verification

**Status:** complete — final CI run #654 passed on implementation head `eb23071`.
1. Update capability ledger, PROJECT_STATE.md, task plan and design notes with actual implementation and deferred items.
2. Run full Python, Node/Studio/Worker, JavaScript syntax, filter availability, Blender integration and D1 migration checks.
3. Inspect final-head CI logs and confirm the run SHA matches the branch head.
4. Report exact commit, changed files, test counts, deferred gates and confirm main/deployment state unchanged.

## Stop conditions

Stop and report before implementing any path that requires public storage, a new paid service, new dependencies, a schema migration with destructive data impact, or a renderer filter that is not available in the pinned environment. Do not silently weaken validation or substitute a different effect.


## Final verification record — 2026-12-04

- Implementation head: `eb23071aa369f0c0127c832f9beadc83fe756edc`.
- CI run [#654](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/47244789425) completed successfully.
- Python: 544 passed, including the real MLT editor-render pixel integration test.
- Node/Studio/Worker: 142 passed, 0 failed, 0 skipped.
- FFmpeg/MLT filter probes, Blender integration, JavaScript syntax checks and D1 migrations passed.
- The real render test compares decoded pixels from an unmodified render and a render containing a registered LUT plus grain, vignette and sharpening.
- Custom presets use project-ID-scoped browser storage; they persist on the same browser, not across devices.
- Live Worker/D1/private media and physical Android acceptance remain deferred. No merge, deploy, release or main-branch change occurred.
