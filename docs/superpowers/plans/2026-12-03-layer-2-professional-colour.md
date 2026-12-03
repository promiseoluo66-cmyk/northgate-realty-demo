# Layer 2 Professional Colour Editing — Implementation Plan

**Branch:** `video-editor-lab`  
**Base:** Layer 1 accepted at `c682606b`  
**Status:** Implementation in progress; final acceptance depends on fresh CI.

## Scope

Extend the existing canonical `effect.add` / `effect.remove` / `effect.set_enabled` lifecycle. Do not add a second effect system.

- Curves: master, red, green and blue channels; 2–8 validated points per channel, normalized to 0–1, strictly increasing x values, endpoints at 0 and 1.
- Vibrance: separate FFmpeg vibrance correction, intensity -2 to +2.
- Three-way colour balance: preserve the existing nine shadow/midtone/highlight RGB controls and their lightness option.
- Colour-range correction: red, yellow, green, cyan, blue and magenta using FFmpeg `huesaturation`; per-range hue (-180 to +180 degrees), saturation (-1 to +1), and intensity (-1 to +1). This is accurately described as hue/saturation/intensity per colour range, not a full HSL editor.

Out of scope: LUT import, film emulation presets, scopes, auto colour, creative finishing, and deployment.

## Implementation tasks

### 1. Define contracts and regression tests
- Add allowlisted effect types and bounded parameter schemas.
- Add tests for accepted and rejected tool calls.
- Add project-model and executor validation tests.
- Add canonical lifecycle/undo test.
- Add renderer compilation order tests.
- Add neutral-identity and rendered-pixel-change tests.

### 2. Implement render pipeline
- Compile curves to `avfilter.curves`.
- Compile vibrance to `avfilter.vibrance`.
- Compile colour-range adjustments to `avfilter.huesaturation`.
- Preserve effect order and reject malformed/unsupported parameters.
- Set MLT filter properties explicitly; fail if required filters are unavailable.

### 3. Implement Studio controls
- Add curve point-string inputs for master/R/G/B.
- Add vibrance intensity input.
- Add a six-colour range selector and hue/saturation/intensity inputs.
- Reuse canonical add/toggle/remove/reset operations.
- Keep the existing nine RGB colour-balance controls.
- Ensure reset removes only colour effects and undo can restore them.

### 4. Verify
- Run the complete Python pytest suite on the CI Ubuntu/MLT/FFmpeg environment.
- Run Studio/Worker Node checks and tests.
- Apply all D1 migrations to in-memory SQLite.
- Inspect the actual decoded output pixels for identity and non-neutral changes.
- Review the final branch diff and update project state only after all checks pass.

## Safety and release boundaries

- Work only on `video-editor-lab`.
- Do not modify `main`, merge, deploy, publish, or expose generated media.
- No paid services or billing activation.
