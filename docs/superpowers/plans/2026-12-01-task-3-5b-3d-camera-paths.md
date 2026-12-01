# Task 3.5B — Genuine 3D Scene and Camera Paths

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Branch:** `video-editor-lab`  
**Parent task:** Stage 3 Task 3.5 — Advanced Transform and Animation  
**Approval:** User approved splitting 2D camera movement and genuine 3D camera paths on 2026-12-01.  
**Budget:** $0; free/offline components only; no billing activation.  
**Release:** No deployment, merge, publication or release.

## Goal
Add a real 3D scene and camera-path workflow inspired by the open-source OpenKatana project and its Higgsfield Katana inspiration. This is a separate capability from the existing 2D clip transform system.

## Required research and preflight
- Inspect OpenKatana's public architecture and documented workflow; learn from behavior and design, do not copy its source code.
- Audit the current canonical project schema, project validation, MLT renderer, Cloudflare runner, media asset lifecycle, export receipts, and mobile Studio UI.
- Verify free renderer availability, license, headless invocation, supported formats, security posture, memory/CPU footprint, and GitHub Actions installation route before choosing Blender or another renderer.
- Verify current CI limits and avoid unbounded rendering or large binary artifacts.
- No assumption that Blender or a 3D runtime is installed in production.

## Architecture
- Add a versioned 3D scene document that is independent from 2D clip transforms. Define explicit units, object transforms, camera position/target/up vector, projection, focal length/FOV, clipping planes, frame rate and duration.
- Add a camera path model with bounded time-stamped positions and orientation targets. Reject non-finite values, zero-length look vectors, invalid up vectors, duplicate timestamps, excessive points, and out-of-bounds scene values.
- Provide deterministic linear and smooth spline/eased camera travel. Define interpolation behavior and coordinate conventions in docs and tests.
- Add a mobile-friendly 3D viewport and camera-path editor with accessible controls. Preview must display real scene geometry and camera movement.
- Render through a verified free offline renderer. The renderer must produce real 3D frames, not a 2D zoom/rotation approximation. If unavailable, fail with an actionable error.
- Integrate the rendered output into the existing private generated-media asset lifecycle and timeline. Never expose private asset URLs or storage credentials.
- Keep the existing 2D project operations and render behavior backward-compatible. Schema changes must be additive and versioned.

## Resource and security limits
- Bound scene object count, path point count, duration, resolution, frame count, memory/time budget, output size and upload size.
- Reject external scripts, arbitrary file paths, remote assets and user-supplied renderer commands.
- Use fixed renderer templates and allowlisted primitives/material settings.
- Preserve private storage, authentication, revision checks, SHA-256 receipts, cleanup and fail-closed behavior.
- No paid service, external API, CDN runtime dependency, secret change, billing activation or production deployment.

## Test-first steps
1. Add failing schema/model tests for valid scene, camera path, coordinate conventions and invalid numeric/vector/path cases.
2. Add failing renderer tests proving camera position and look-at changes produce different, correctly oriented rendered frames.
3. Add failing Worker/runner tests for bounded render requests, unavailable renderer, invalid scenes, failed output, cleanup and private asset persistence.
4. Add failing Studio tests for 3D scene creation, camera path editing, preview controls, accessibility and mobile layout.
5. Implement the smallest versioned model and validation layer.
6. Implement renderer integration only after the free renderer and runner environment are verified.
7. Implement Studio viewport and camera path editor.
8. Integrate generated output with the existing timeline/export lifecycle.
9. Run focused red/green tests, full Python/Node suites, JS syntax, D1 migrations if changed, and a fresh Actions run. Inspect real rendered frames and output receipts.
10. Perform architecture, implementation, debugging, testing, security/cost and final QA reviews in this same ChatGPT session (not independent agents).

## Acceptance criteria
- A saved 3D scene contains validated actual 3D geometry and camera path data.
- Camera movement changes real rendered 3D output frames, including position and orientation.
- Camera path can be created and edited on mobile Studio.
- Rendered output is usable as a normal private timeline asset.
- Renderer absence/failure is clear and does not create a false completed export.
- Project schema remains backward-compatible; legacy 2D projects load unchanged.
- All resource limits and private-storage safeguards are tested.
- Fresh CI and real rendered-frame integration evidence are recorded.

## Explicit exclusions
- Do not claim 3D support from 2D pan/zoom/rotation.
- No paid/cloud renderer, external API, CDN dependency, arbitrary code execution or production deployment.
- No merge, release, billing, secrets or changes to `main`.
- Do not start Stage 2 Task 2.4.


## Implementation and verification record — 2026-12-01

**Outcome:** Offline implementation and regression checks passed with the following explicitly deferred enhancements.

- Actual implementation: `video-editor/scene3d.py`, `video-editor/blender_scene_renderer.py`, registered `scene3d.create_clip` operation, project-tool executor integration, and Studio JSON scene authoring/render-to-timeline controls.
- The Studio scene editor accepts a validated scene document and camera-path points; rendered output is inserted as a normal generated video clip and can be previewed/scrubbed in the existing timeline preview.
- Blender 4.0.2 was installed on the free GitHub Actions runner. CI [#481](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46621805680) passed 481 Python tests, 133 Node tests, zero skips, JavaScript syntax checks and all offline D1 migrations.
- The Blender integration test rendered all 12 requested frames, observed distinct frame hashes, encoded an MP4 and verified its dimensions/frame rate/duration.
- Deferred: dedicated draggable real-time 3D viewport, spline/eased 3D camera interpolation, live hosted Worker/private-storage acceptance and physical Android-device acceptance. These are not claimed as implemented or tested.
- No deployment, merge, release, publication, paid service, billing activation, secret change or modification to `main`.

