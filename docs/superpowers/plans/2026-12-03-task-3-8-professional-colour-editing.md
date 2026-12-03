# Task 3.8 — Professional Colour Editing

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Branch:** `video-editor-lab`  
**Status:** Approved 2026-12-03; Layer 1 implemented and offline-CI accepted; remaining advanced slices deferred  
**Budget:** $0; reuse the installed MLT/FFmpeg stack.  
**Release boundary:** No merge, deployment, publication, release, billing or changes to `main`.

## 1. Existing implementation inspected

- The canonical project model already stores per-clip effects as ordered `{id, type, enabled, parameters}` records. No separate colour pipeline or parallel model is needed.
- The registered `effect.add`, `effect.remove` and `effect.set_enabled` operations already provide a safe edit lifecycle. `effect.add` currently allows brightness, contrast, saturation and chroma for visual clips.
- The MLT renderer currently maps brightness to the native MLT brightness filter and contrast/saturation to FFmpeg's `avfilter.eq` adapter. It validates each effect and rejects unknown types and invalid parameters.
- Studio now exposes a mobile-friendly Layer 1 Colour panel with effect-stack enable/disable/remove and reset controls, using the canonical effect operations.
- The capability ledger already identifies exposure, temperature, tint, gamma/white balance, HSL, curves, wheels, LUTs, selective colour, highlights/shadows, grain, vignette and sharpening as incomplete.
- CI uses the Ubuntu 24.04 hosted runner with the repository's installed MLT/FFmpeg packages. The plan must verify the actual filter inventory there rather than assume a filter exists.

## 2. Proposed user-facing scope

Build a mobile-friendly **Colour** panel for the selected video/image clip. It will use the existing effect stack and project revision/history lifecycle.

### Core correction controls
- Exposure / brightness compensation, with neutral value and bounded stops.
- Contrast.
- Temperature and tint / white-balance correction, but only through a filter whose semantics and supported ranges are verified. Do not label a generic RGB shift as Kelvin temperature.
- Saturation and vibrance, only if a distinct vibrance filter is available and pixel-tested.
- Highlights, shadows and gamma only where the installed renderer exposes stable controls.

### Colour shaping
- HSL controls by colour range, only if the installed FFmpeg/MLT filter provides predictable per-range controls.
- Curves with a bounded, versioned curve representation and safe interpolation. Begin with master/RGB curves; per-channel curves are conditional on renderer proof.
- Colour wheels for shadows, midtones and highlights only if a verified filter can express them without silently ignoring parameters.

### LUTs and creative finish
- LUT support is conditional on a safe asset path for validated `.cube` files, bounded dimensions/size, path containment, and an installed 3D LUT filter. Do not accept arbitrary paths or remote URLs.
- Grain, vignette and sharpening are optional only if the exact filters are installed and real-rendered. They must not be advertised if only simulated in the UI.
- Built-in presets, if included, must be deterministic parameter sets over the same verified effects—not a second renderer or opaque baked filter.

The approved Layer 1 implementation exposes brightness, contrast, saturation, exposure, Kelvin temperature, hue and shadow/midtone/highlight RGB colour balance. It uses the existing clip effect stack and renderer. Gamma, vibrance, curves, HSL ranges, LUT import, grain, vignette and sharpening remain deferred; no unsupported or no-op controls are exposed.

## 3. Architecture and safety decisions

1. Reuse the canonical clip effect list and existing effect CRUD/undo lifecycle. Do not introduce a second colour state store, new renderer, arbitrary FFmpeg command input, or AI-controlled raw filter graph.
2. Extend the existing registered effect contract only with named, allowlisted effect types and strict nested schemas. Reject unknown fields, non-finite values, booleans passed as numbers, out-of-range values and unsupported filter options.
3. Validate at all existing boundaries: tool schema, executor, project validation where applicable, render-plan compilation, and actual MLT filter availability.
4. Compile effects in a stable, documented order. Preserve the existing order for old projects and ensure neutral values are identity operations.
5. Keep edits non-destructive: source assets remain unchanged; effect disable/remove/undo/redo must restore the exact prior project state.
6. Do not add runtime dependencies, paid services, API keys, billing or external network requirements.
7. Maintain compatibility with old project JSON and existing brightness/contrast/saturation/chroma behavior.
8. Keep final export pixel format and alpha/compositing behavior unchanged unless a test proves a necessary scoped change.

## 4. Test-first implementation slices

### Slice A — Renderer capability probe — complete
- CI runner verified Ubuntu 24.04, FFmpeg 6.1.1, MLT 7.22.0 and the MLT Python binding.
- Installed filters/options were inspected before implementation. The selected Layer 1 paths are FFmpeg exposure, colortemperature, hue, colorbalance, existing MLT brightness and existing FFmpeg eq contrast/saturation.
- MLT adapter properties were verified against the runner and exercised through real MLT renders. Temperature lightness uses av.pl; colour-balance uses av.rs/av.gs/av.bs, av.rm/av.gm/av.bm, av.rh/av.gh/av.bh and av.pl.
- Probe evidence: CI run #611; implementation acceptance: run #617.
- Probe candidate filters such as `eq`, `colorbalance`, `curves`, `hue`, `lut3d`, `vignette`, `unsharp`, and any temperature/vibrance filters actually present.
- Verify the MLT `avfilter` adapter accepts the required options and fails closed when a required filter is missing.
- Do not select a filter based only on upstream documentation; confirm the pinned runner.

### Slice B — Core corrections — Layer 1 complete
- Added test-first schema, executor, project-model and renderer coverage for brightness, contrast, saturation, exposure, temperature, hue and colour balance.
- New effects use strict bounded values; unknown fields, non-finite values, booleans-as-numbers and out-of-range values are rejected.
- Deterministic MLT integration tests compare decoded pixels for each control and confirm neutral values preserve the baseline within a small codec tolerance.
- The existing canonical effect lifecycle remains authoritative: effect.add, effect.set_enabled, effect.remove, history undo and the Studio reset action. No second colour state or renderer was introduced.
- Test neutral identity, min/max bounds, invalid values, unknown parameters, disabled effects and effect ordering.
- Add real MLT renders from deterministic generated colour charts and sample decoded pixels to prove each control changes the intended channels/direction.
- Confirm existing brightness/contrast/saturation/chroma tests remain unchanged and pass.

### Slice C — Curves, wheels and HSL
- Add only the controls whose exact renderer semantics were proven in Slice A.
- Use a small, versioned curve representation with strict point count/order/range bounds; reject malformed, duplicate, non-monotonic or excessive control points.
- Pixel tests must cover neutral identity, channel-specific changes, endpoints, clipping and deterministic repeat renders.
- If curves/wheels/HSL cannot be implemented reliably with installed filters, defer them explicitly.

### Slice D — LUT and creative finishing
- First prove safe `.cube` asset import, metadata, storage limits and path containment. If that requires a new media type/schema or storage migration beyond the task's safe scope, stop and propose it separately.
- Validate LUT title, size, 3D dimension, entries and numeric values; never execute or fetch LUT content.
- Add vignette/grain/sharpen only if filter availability and pixel-level behaviour are demonstrated.
- Do not expose user-uploaded LUT controls until import and render paths both pass.

### Slice E — Studio and regression — Layer 1 complete
- Added touch-friendly numeric controls for the selected visual clip, an applied-effect list with enable/disable/remove, and a confirmed reset action that removes only Layer 1 effects while preserving other effects.
- Safe DOM creation/textContent and accessible live status are used; existing operation/revision/history handling is reused.
- Final offline regression: run #617 on branch head d1cbea6cca73faa4b50583c8f1202249c84c92aa — 520 Python tests passed; 136 Node/Studio/Worker tests passed (0 failures, 0 skips); JavaScript syntax and all D1 migrations passed. Blender 4.0.2 was available. Real MLT pixel tests exercised all seven controls and neutral identity.
- Use safe DOM APIs and accessible labels; provide visible success/error feedback.
- Keep controls compact on Android and avoid blocking timeline interactions.
- Run focused Python tests, the full Python suite, Node/Studio/Worker tests, JS syntax checks, D1 migration validation and fresh Actions on the final branch head.
- Verify old projects load and render unchanged, and that undo/redo and disable/remove preserve project state.

## 5. Acceptance criteria

- Every exposed control is connected to a registered operation and a real renderer path.
- Each effect has documented neutral values, ranges, ordering and unsupported combinations.
- Pixel-level integration tests prove the expected colour change using deterministic generated footage; no UI-only or compile-plan-only claims.
- Existing effect and transition behaviour remains green.
- Studio controls are usable on a narrow mobile viewport and use safe DOM text APIs.
- No new paid service, billing activation, runtime dependency, secret, deployment, merge or release.
- CI is green on the exact final branch head; task ledger records commit and run evidence.
- Hosted Worker/private-media and physical Android acceptance remain separate gates.

## 6. Explicit exclusions / deferred items

- No AI-generated grading or cloud model calls.
- No arbitrary FFmpeg filter expressions, shell commands, user-supplied paths or remote LUT URLs.
- No claims of professional colour-science accuracy unless the selected filter's actual behaviour is verified.
- No automatic colour matching between shots unless separately designed and tested.
- No skin-tone detection, semantic masks or subject-aware grading without a separately approved design.
- Any filter or control not proven on the installed runner is deferred.

## 7. Approval and current implementation status

The user explicitly approved this Task 3.8 plan and authorized implementation on 2026-12-03. Layer 1 is implemented and offline-CI accepted on video-editor-lab. This does not close all of Task 3.8: Layer 2/3 features remain deferred until separately scoped and proven. No merge, deployment, publication, release, billing activation or change to main was performed.