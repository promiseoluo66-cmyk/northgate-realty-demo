# Task 3.7 Deferred Scope Completion — Design and Test Plan

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`
**Branch:** `video-editor-lab`
**Starting branch head inspected:** `875790dd19db74acc9830191a88926caa95e7753`
**Approval:** User approved implementation of all three deferred Task 3.7 features on 2026-12-04.
**Budget:** $0. Reuse the existing MLT/FFmpeg stack; no paid service or new runtime dependency.
**Release boundary:** No merge, deployment, publication, release, billing activation or changes to `main`.

## Existing implementation to preserve

- Task 3.7 already provides transition add/update/remove, dissolve/wipe rendering, phone-sized transition controls and advanced RGB chroma key.
- Existing advanced chroma requests RGBA frame negotiation to preserve transparency through MLT compositing.
- Existing project effect validation is fail-closed; the renderer allowlists effect types and parameters.
- Existing track compositing and clip ordering must remain unchanged unless an explicit blend mode is selected.
- Hosted Worker/D1/private-media and physical Android acceptance remain separate gates.

## Filter and compositor investigation

The local verification environment has FFmpeg 7.1.5. Direct one-frame smoke tests succeeded for:
- `geq` with an alpha expression (shape-mask prototype).
- `despill` (green-screen spill-reduction prototype).
- `blend=all_mode=multiply` (FFmpeg two-input blend prototype).

The installed local environment does not include the MLT `melt` executable, so these smoke tests do **not** prove integration with the project's MLT renderer.

Official MLT documentation identifies `qtblend`'s `compositing` property as supporting SVG blend modes, including multiply (13), screen (14), overlay (15), darken (16), lighten (17), color dodge (18), color burn (19), hard light (20), soft light (21), difference (22) and exclusion (23). The project must verify that the pinned CI MLT build exposes and renders the selected values before exposing them in Studio.

References:
- MLT qtblend transition: https://www.mltframework.org/plugins/TransitionQtblend/
- MLT transition plugin inventory: https://www.mltframework.org/plugins/PluginsTransitions/
- FFmpeg geq/despill/blend filters: https://ffmpeg.org/ffmpeg-all.html

## Implementation slices — test first

### 1. Blend modes
- Define a small explicit allowlist of useful modes supported by the installed `qtblend` transition.
- Add project-model and renderer validation for mode names; reject unknown values and unsupported track combinations.
- Carry the selected mode into the existing per-track compositor transition. Do not add an unrelated second compositor or use an FFmpeg single-clip effect to fake a two-track blend.
- Add real MLT render fixtures with known base/overlay pixel values. Assert expected pixel outputs for Multiply, Screen and Overlay (minimum acceptance); expand to the other verified modes only if deterministic output is demonstrated.
- Keep normal source-over as the default and preserve all existing renders.

### 2. Geometric alpha masks
- Start with circle and rectangle masks; use generated, bounded expressions only. Never accept user-supplied FFmpeg expressions.
- Validate mask type, normalized center/position, dimensions, feather/softness and inversion bounds in the canonical project model and renderer.
- Use FFmpeg `geq` alpha expressions on RGBA frames, preserving RGB and alpha semantics required by the existing MLT composite path.
- Add real decoded-pixel tests for transparent exterior, opaque interior, feathered edge and inverted mask. Confirm masks work on video and image clips, and reject unsupported combinations.
- If `geq` changes the frame format or drops alpha in the pinned MLT adapter, stop and revise the design rather than exposing a non-working control.

### 3. Chroma spill suppression
- Extend the existing chroma effect with a bounded optional spill-suppression configuration (green/blue screen type and bounded mix/expand controls).
- Validate values in both project model and renderer. Keep legacy chroma defaults unchanged.
- Apply the FFmpeg `despill` filter in a documented order relative to the existing color-key filter; verify the key alpha channel survives.
- Add real render tests with synthetic green/blue spill samples and assert that edge RGB contamination is reduced while alpha and foreground colours remain within tolerances.
- Do not claim semantic hair/edge quality; this is measurable colour-spill reduction only.

## Required workflow and acceptance

1. Inspect the current renderer, model, registry, executor, Studio UI, tests and pinned CI environment again before editing.
2. For each feature, add a focused failing test, run it and confirm the expected failure, then implement the smallest change.
3. Run focused Python tests under the same Xvfb/MLT configuration as CI; run the full Python and Node suites, JS syntax checks and D1 migration validation.
4. Update the CI filter probe to report the exact `qtblend` and FFmpeg filter availability/options used by the tests.
5. Verify real rendered pixels, not just compiled plan dictionaries or UI controls.
6. Reconcile `PROJECT_STATE.md`, `video-editor/PROJECT_STATE.md`, the Stage 3 execution plan and capability coverage only after final verification.
7. Do not trigger Actions until the implementation and local tests are ready; the workflow is configured to run on pushes to `video-editor/**`.
8. Do not mark Task 3.7 complete if any approved feature lacks deterministic real-render evidence. Clearly list any platform-specific limitation instead.

## Current status

Design investigation is underway. No application code has been changed by this supplementary plan. The local FFmpeg smoke tests passed, but MLT integration and CI acceptance have not yet been run.