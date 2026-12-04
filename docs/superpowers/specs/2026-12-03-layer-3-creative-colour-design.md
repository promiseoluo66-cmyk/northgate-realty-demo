# Layer 3 — Creative Colour Finishing: Design Specification

Date: 2026-12-03
Repository: promiseoluo66-cmyk/northgate-realty-demo
Branch: video-editor-lab
Parent capability: Stage 3, Task 3.8 — Professional Colour Editing
Status: Implemented on video-editor-lab; offline CI accepted. Browser-local custom preset persistence is project-scoped and does not sync across devices.

## Goal

Extend the existing non-destructive colour-effect system with four creative finishing effects and reusable colour presets, while adding safe project-managed 3D LUT support. Preserve the canonical effect stack, undo/redo, project validation, private media storage and MLT/FFmpeg render path.

## In scope

1. **3D LUTs (.cube)** — import a bounded, text-only IRIDAS/Adobe-style cube LUT, validate its header, dimensions, domain and finite RGB entries, store it as a registered private project asset, and apply it by asset ID. The renderer must resolve only a validated asset already present in the project and inside the render root. No remote URL, arbitrary path, shell fragment or inline unbounded LUT payload is accepted.
2. **Film grain** — deterministic, bounded FFmpeg noise effect parameters with neutral/off identity and documented temporal/spatial behaviour.
3. **Vignette** — bounded amount/angle controls with neutral identity.
4. **Sharpening** — bounded luma/chroma/detail controls mapped to a verified FFmpeg sharpening filter; neutral identity and oversharpening bounds.
5. **Reusable colour presets** — validated named collections of supported colour effects. Preset application expands into the existing effect stack and remains undoable. Presets do not introduce a second renderer or bypass effect validation.

## Existing architecture to preserve

- effect.add, effect.set_enabled, effect.remove, reset and history undo/redo remain the canonical effect lifecycle.
- Effect schemas remain strict and reject unknown parameters.
- Project model validation and renderer validation both fail closed.
- Effects compile in stack order into allowlisted MLT/FFmpeg filters.
- Project media remains private and is handled by the existing registered asset and private GitHub Release-asset pipeline.
- Generated and imported assets retain current project-size and per-file limits unless a documented, reviewed limit change is essential.
- Studio uses the existing colour section and selected-clip workflow.

## Security and correctness rules

- LUT files are text-only .cube files; reject binary/NUL data, unsupported directives, duplicate/missing headers, invalid dimensions, oversized files, wrong entry counts, non-finite values and values outside the accepted domain.
- LUT identity is an opaque project asset ID. Never accept a client-provided filesystem path, URL, GitHub asset ID or filter expression as an effect parameter.
- Resolve asset IDs against the validated project manifest, then enforce path containment under the renderer's private working directory. Reject symlinks/path traversal and missing assets.
- Use argument-safe process invocation and fixed filter service names; never interpolate user text into a command string or MLT service name.
- Keep import and project mutation transactional: failed validation or storage must not leave a partially registered asset or effect.
- Every numeric control has explicit finite bounds. Unknown fields fail closed.
- Disabled effects and neutral settings must not alter decoded pixels beyond codec tolerance.

## UI and user experience

- Add bounded controls for grain, vignette and sharpening in the existing colour workspace.
- Add a LUT import control that accepts only .cube, displays validation feedback, and applies the imported LUT by registered asset ID.
- Add built-in cinematic starting presets and support saving/reapplying validated custom presets. Preset application must be visible as ordinary effects in the applied stack and reversible with Undo.
- Preserve mobile-friendly layout and status messaging. Do not claim scopes, HDR grading or full professional colour-science workflows.

## Filter availability gate

Before implementation, inspect the actual CI FFmpeg/MLT build and probe the exact candidate filters and options: lut3d, noise, vignette and unsharp. Only implement options proven available in the pinned CI environment. If the MLT wrapper does not expose a verified option, use the existing trusted FFmpeg rendering path only if it preserves effect ordering and asset isolation; otherwise defer that sub-feature and document why rather than silently substituting behaviour.

## Acceptance criteria

- Valid LUT import succeeds and produces a private registered project asset.
- Malformed, oversized, binary, path-traversal and unsupported-directive LUTs are rejected without project mutation.
- LUT application resolves by asset ID only; arbitrary path/URL/asset IDs not in the project are rejected.
- Grain, vignette and sharpening validate, compile to verified filters and change real decoded pixels at non-neutral settings.
- Neutral values for each new effect preserve the baseline frame within codec tolerance.
- Presets contain only supported effect types and valid parameters; applying one creates ordinary undoable effects; invalid preset content is rejected.
- Existing colour effects and non-colour effects remain intact.
- Tests cover tool schema, project schema, executor lifecycle, render-plan compilation, real pixel output, private asset resolution and Studio controls.
- Full Python, Node/Studio/Worker, JS syntax, filter probes, Blender integration and D1 migration CI pass on the final branch head.
- No merge, deployment, release, publication, paid service, billing activation or change to main.

## Explicitly out of scope

Scopes/waveforms, HDR/10-bit colour pipeline, ACES/OCIO, GPU acceleration, third-party LUT marketplace/downloads, remote LUT URLs, cloud deployment and Android-device acceptance.


## Implementation verification — 2026-12-04

The implementation passed [GitHub Actions run #654](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/47244789425): 544 Python tests, 142 Node/Studio/Worker tests (0 failures, 0 skips), filter probes, Blender integration, JavaScript checks and D1 migrations. The Python suite includes a real MLT render comparison with a registered LUT, grain, vignette and sharpening. Custom presets are saved in browser-local storage under the project ID; cross-device sync and live Worker/Android acceptance remain outside the verified scope.
