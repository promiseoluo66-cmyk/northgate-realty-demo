# Task 3.7 — Transitions and Compositing

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`
**Branch:** `video-editor-lab`
**Approval:** User approved the design and implementation plan on 2026-12-02.
**Budget:** $0; reuse the installed MLT/FFmpeg stack.
**Release boundary:** No merge, deployment, publication, release, billing or changes to `main`.

## Verified starting point
- Canonical transition records and `timeline.add_transition` already exist.
- Renderer supports isolated overlapping dissolve and horizontal luma-map wipe transitions.
- Existing multi-track composite is already implemented; preserve its track order and end-frame guard.
- Basic `chroma` effect already exists with key colour and variance.
- The transition tool currently has no remove/update operation or direct mobile Studio transition library.
- Renderer explicitly rejects unknown effect/transition parameters; keep this fail-closed behaviour.

## Implementation slices
1. **Transition workflow:** add safe transition removal/replacement/update through registered operations; expose the current dissolve/wipe catalogue and controls in the existing Studio inspector. Preserve overlap/adjacency validation and operation confirmation/revision handling.
2. **Advanced chroma:** extend the existing effect with optional FFmpeg chromakey similarity and blend controls. Keep current MLT chroma path as the compatibility default; select the FFmpeg path only when advanced values are requested. Validate bounds in tool schema, executor and renderer.
3. **Blend modes and shape masks:** investigate the exact MLT/FFmpeg filters available in the pinned CI environment. Implement only modes/masks with a supported, deterministic rendering path and real output tests. Do not accept parameters that the renderer silently ignores; if an implementation cannot be verified safely in this task, record it as a deferred limitation rather than simulating it.
4. Add regression tests first, then implementation. Preserve existing transitions, effects, track compositing and project serialization.
5. Run focused tests, complete Python and Node suites, JavaScript syntax checks, D1 migration validation and fresh GitHub Actions against the final branch head. Inspect generated-media evidence and update the task ledger only after CI succeeds.

## Acceptance
- Transition CRUD persists, validates and renders; invalid or unsupported operations leave the project unchanged.
- Existing dissolve/wipe render tests remain green.
- Advanced chroma key tolerance/edge blend is validated and verified with actual renderer output.
- Any blend mode or mask exposed in Studio is proven to render correctly with the installed filters; otherwise it is clearly deferred.
- Tasks 3.1–3.6 regression remains green.
- Phone-friendly, accessible controls use safe DOM text APIs.
- No new paid service, billing activation, secret, deployment, merge, release or change to `main`.
- Hosted Cloudflare and physical Android acceptance remain separate gates.
