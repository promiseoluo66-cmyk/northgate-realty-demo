# Task 3.5 — Advanced Transform and Animation Completion

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Working branch:** `video-editor-lab`  
**Design approval:** received from the user on 2026-12-01.  
**Implementation approval:** received from the user on 2026-12-01, including the approved split between 2D video camera motion and a separate true-3D camera-path system.

## Goal

Complete Task 3.5 as two explicitly separated deliverables. Part A extends the existing 2D video/image transform and keyframe system with cinematic camera-move presets, safe transform reset, faithful keyframe-curve display, playhead display, collision protection, and preset compatibility tests. Part B is a genuine 3D scene and camera-path system inspired by OpenKatana's workflow, with a 3D scene model, camera position/target/projection, spline paths, viewport/path editing, and an actual 3D export renderer. 2D scale/rotation/position effects must never be described as true 3D camera movement.

Preserve the existing project model and rendering pipeline where possible. Part A must reuse existing operations and renderer-supported properties. Part B may introduce an additive, versioned 3D scene schema only after the design and plan specify its compatibility, validation, render path, resource limits and failure behavior. No paid services or billing activation.

## Baseline findings

- `video-editor/project_tool_executor.py` already implements `clip.set_transform`, `clip.set_framing`, `clip.set_crop`, and `animation.set_keyframe` / remove operations.
- `video-editor/cloudflare/public/index.html` already exposes crop, framing, transform, interpolation, keyframe graph, zoom/pan, and motion-preset controls.
- `video-editor/cloudflare/public/studio.js` already renders and supports dragging keyframe graph points, graph zoom/pan, clipboard operations, and presets.
- The keyframe graph currently connects points with a straight SVG polyline, regardless of interpolation type.
- The Studio has a reset-manual-crop control, but no dedicated reset-transform control.
- Backend crop validation checks positive dimensions and frame bounds; transform/keyframe validation and Studio interactions need focused boundary/regression coverage.
- The current Studio preview is a source preview; Part A does not claim to add direct-manipulation preview overlays.
- The current canonical editor and MLT render adapter support 2D affine transforms/keyframes, but inspected files do not contain a 3D scene graph, 3D camera-path model, or Blender/WebGL render integration. Part B therefore needs its own scene representation and renderer integration; it cannot be simulated by adding more 2D keyframes.
- The Cloudflare runner's video export path invokes the existing MLT renderer. The separate MLT adapter documents itself as an isolated prototype; export-path integration and test coverage must be verified before describing 3D output as production-ready.

## Implementation steps

### 0. Preflight and trace existing behavior
- Reconfirm repository, `video-editor-lab`, current head and `main` separation.
- Re-read governance and all target files at the current branch head.
- Trace supported interpolation names and the renderer's interpolation implementation; do not approximate unsupported easing.
- Identify existing test harness helpers and test commands.
- No application-code changes in this step.

### 1. Test transform reset and input validation first
- Add backend tests proving a transform-reset operation restores the canonical defaults (position 0/0, scale 1/1, rotation 0, opacity 1, anchor 0.5/0.5, flips false) and does not alter crop/framing/keyframes.
- Add boundary tests for non-finite/out-of-range transform and crop inputs using existing validation conventions.
- Add Studio tests for reset control presence, disabled state without an eligible selected clip, and operation payload.
- Run focused tests and record the expected red phase before implementing.
- If a reset operation already exists, test/reuse it rather than duplicating it.

### 2. Implement the smallest safe transform reset and validation
- Extend `video-editor/project_tool_executor.py` only if existing operation support is insufficient.
- Reuse existing canonical transform defaults and project validation; reject NaN/infinity and invalid ranges instead of silently normalizing.
- Add the reset button/control in `video-editor/cloudflare/public/index.html` and wire it in `video-editor/cloudflare/public/studio.js`.
- Preserve unrelated crop/framing and animation data. Use the existing operation/history path so undo/redo remains consistent.
- Do not add a new dependency or change the project schema.

### 3. Test keyframe graph interpolation and playhead
- Add Studio tests for curve rendering across supported linear, hold, cubic/quadratic/quartic easing and smoothstep interpolation types.
- Add tests for playhead marker positioning and accessible label/state.
- Add tests proving keyframe dragging onto an occupied property/time pair is rejected or safely cancelled, never silently overwrites an unrelated keyframe.
- Add tests for previous/next keyframe navigation if existing controls are incomplete; reuse existing navigation where present.
- Observe focused red phase before UI implementation.

### 4. Implement faithful graph rendering and safe interaction
- Replace the straight polyline with sampled SVG path segments using the exact easing equations already used by the renderer. Keep hold interpolation as a step.
- Render a playhead indicator based on the selected clip and timeline playhead; update on existing render/selection/playhead refresh paths.
- Preserve SVG accessibility, zoom/pan, touch drag, and safe DOM APIs.
- Before committing a dragged point, check for a same-property keyframe collision at the proposed time. Surface a clear error and restore the graph if collision occurs.
- Do not add interpolation types or claim Bezier support where the renderer/backend does not support it.

### 5. Preset compatibility and regression tests
- Add/extend tests for existing presets on supported video, image, text, and audio clip kinds.
- Verify incompatible presets fail with clear user-facing errors and leave project state unchanged.
- Keep current preset definitions and timing semantics unless a test proves a defect within the approved scope.
- Do not introduce new presets or alter speed-ramp semantics.

### 6. Part B — genuine 3D camera-path system
- Create an additive, explicitly versioned 3D scene representation. Define supported objects, world units, camera position/target/up vector, projection mode, focal length/field of view, clipping planes, and bounded camera path keyframes.
- Implement validated camera path interpolation (at minimum linear and smooth spline/eased travel) with deterministic time-to-frame conversion and collision/degenerate-path handling.
- Add a mobile-usable 3D viewport and camera-path editor. Camera path controls must edit actual 3D position and look-at orientation, not CSS/2D transforms.
- Implement a free, offline renderer integration. Evaluate Blender as an optional free renderer; do not assume it exists. If the chosen renderer is unavailable, fail clearly and never silently produce a fake 3D render. No network/CDN runtime dependency.
- Integrate the rendered 3D output into the existing timeline/render/export pipeline as a generated private asset. Enforce render duration, resolution, frame count, file-size and execution-time limits; preserve private-storage and checksum rules.
- Add unit, integration, regression and rendered-frame tests. Verify camera movement changes actual rendered frames, camera orientation follows the path, and malformed/unsupported scenes fail without mutating the saved project.
- Part B must have its own red-phase evidence and must not be marked complete until a real 3D render/export test passes.

### 7. Full verification and specialist review
- Run focused Python project-model/tool-executor tests.
- Run focused Node Studio/Worker tests, including all new regression tests.
- Run full Python and Node test suites, JavaScript syntax checks, and D1 migration validation if applicable.
- Inspect exact test output; do not rely on historical CI.
- Review architecture, implementation, failure handling, test quality, security/cost, and final QA in this same ChatGPT session (not independent agents).
- Re-fetch every changed file from GitHub and inspect the exact diff.

### 8. Update project records and commit
- Update `video-editor/architecture/STAGE_3_EXECUTION_PLAN.md`, `video-editor/PROJECT_STATE.md`, and this plan's progress only after implementation and tests pass.
- Commit changes only to `video-editor-lab`.
- Run fresh GitHub Actions on the exact application commit when the existing workflow supports it; inspect job logs and report exact counts.
- Confirm `main` is unchanged and no unrelated paths were modified.

## Exact expected application paths

- `video-editor/project_tool_executor.py`
- `video-editor/project_model.py` (only if existing validation belongs here)
- `video-editor/cloudflare/public/index.html`
- `video-editor/cloudflare/public/studio.js`
- `video-editor/tests/test_project_tool_executor.py`
- `video-editor/tests/test_project_model.py`
- `video-editor/cloudflare/tests/studio-ui.test.mjs`
- `video-editor/mlt_engine/renderer.py` (Part A only if renderer behavior needs a tested correction)
- New 3D scene model/renderer modules and tests (Part B, exact paths determined after source audit)
- `video-editor/architecture/STAGE_3_EXECUTION_PLAN.md`
- `video-editor/PROJECT_STATE.md`

Do not modify every listed path automatically; change only paths required by traced behavior and tests. No migrations are expected.

## Acceptance criteria

- Transform reset restores documented defaults and preserves crop, framing, and keyframes.
- Part A exposes usable 2D dolly-style push/pull, pan/tilt-style movement, and bounded handheld-shake presets on supported video/image clips. These are explicitly 2D effects without parallax.
- Part B stores genuine 3D camera position/orientation/path data and exports actual 3D rendered frames; it is not satisfied by 2D transform effects.
- Invalid numeric values cannot enter a saved project or renderer operation.
- Keyframe graph depicts the same interpolation shape used by the renderer for every supported interpolation mode.
- Playhead position is visible and accessible on the graph.
- Keyframe drag collision cannot silently overwrite an existing keyframe.
- Existing crop/framing controls, keyframe editing, copy/paste, zoom/pan, touch operation, and presets continue working.
- Presets are verified against supported clip kinds; incompatible operations fail without partial project mutation.
- Focused red-phase evidence, focused green tests, full regression tests, exact commit and fresh CI evidence are recorded.
- No Critical or Important review findings remain.

## Explicit exclusions and safety

- No claim of true 3D camera movement from 2D transforms.
- No production-ready 3D acceptance without a real renderer and actual rendered-frame integration test.
- No new animation engine, project-schema migration, dependencies, AI service, external API, paid service, or billing activation.
- No deployment, merge, release, publication, production configuration/secrets changes, or modification of `main`.
- No destructive project edits outside the existing undo/redo/history workflow.
- Stage 2 Task 2.4 remains unstarted.

## Progress

- [x] Existing implementation and governance inspected.
- [x] Task 3.5 design approved.
- [x] Implementation plan created and read-back verification pending.
- [x] User approval of the split 2D/3D implementation approach.
- [ ] Part A test-first implementation and observed red phase.
- [ ] Part B 3D scene/renderer tests and observed red phase.
- [ ] Part A implementation and focused green tests.
- [ ] Part B 3D implementation and rendered-frame integration tests.
- [ ] Full regression, review, and fresh CI for both parts.
- [ ] Project records, exact diff/read-back, and final acceptance.
