# Stage 3 Execution Plan — Complete Editing Workspace

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Working branch:** `video-editor-lab`  
**Stage status:** Stage A offline/code acceptance passed; later stages remain in progress  
**Started:** 2026-11-29  
**Budget boundary:** $0; no billing activation or paid services without separate explicit approval  
**Release boundary:** No deployment, merge, publication, or release is authorised by this plan.

## Stage 3 purpose

Complete the next set of professional editing workflows by extending the existing canonical project model, Worker, browser Studio, renderer, media storage and tests. Preserve existing functionality and avoid duplicate implementations. Each task requires its own inspected design/plan and explicit user approval before application code changes.

## Completion roadmap — remaining work grouped into delivery stages

This grouping preserves the existing Task 3.6–3.14 IDs and approved scopes. It does not replace the task-level design and approval gate.

| Delivery stage | Existing tasks | Goal and exit gate |
|---|---|---|
| **Stage A — Finish and verify the current foundation** | Task 3.6, plus regression of 3.1–3.5 | Complete speed/time audio rendering; verify constant speed, pitch modes, linked AV curves, freeze holds and the full existing regression suite. Task 3.6 is not accepted until the final branch head has a fresh green full-suite run. |
| **Stage B — Core professional editing** | 3.7 Transitions and Compositing; 3.8 Professional Colour Editing; 3.9 Advanced Audio Studio | Finish core picture and sound editing using the existing project model and renderer. Each task gets its own approved design, focused real-render tests and full regression CI. |
| **Stage C — Creative assets and image tools** | 3.10 Graphics and Asset Library; 3.11 Image and Thumbnail Studio | Complete reusable graphics/brand assets and image/thumbnail editing. Validate formats, dimensions, private asset handling, export output and save/reopen behaviour. |
| **Stage D — Intelligent and connected workflows** | 3.12 AI Editing Assistant; 3.13 Cloud Projects and Collaboration | Add assistive editing and cross-device collaboration only after free-tier, privacy, permission, conflict and reliability limits are proven. Paid model APIs, billing and paid storage are excluded unless separately approved. |
| **Stage E — Final integration and acceptance** | 3.14 Final Stage 3 Integration and Acceptance | Run cross-feature regression, generated-media verification, persistence/recovery tests, security and cost review, capability-ledger reconciliation and final documentation. No task is closed from code presence alone. |

**Separate acceptance gate after the offline stages:** hosted Worker/D1/private-media lifecycle tests and actual Android-device tests remain outstanding. They require a user-approved test/deployment environment. Production deployment, merge to `main`, publication and release are not included in these stages and still require explicit approval.

**Current position:** Stage A (Tasks 3.1–3.6) and Task 3.7 have passed their recorded offline/code acceptance gates. Task 3.8 is offline-CI accepted with its documented advanced-colour deferrals. Task 3.9 is now **in progress**: deterministic waveform display, read-only beat candidates with individually accepted markers, and browser voiceover recording/private import are implemented. Final-head Actions [#694](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/47558914785) passed 562 Python and 163 Node/Studio/Worker tests, JavaScript checks and D1 migrations. Audio/video sync and real-render verification of new voice effects remain open. Tasks 3.10–3.14 remain unstarted.

---

## Task ledger

| Task | Scope | Status | Notes |
|---|---|---|---|
| 3.1 | Project and Media Management | **offline_ci_passed** | Existing project checkpoints/revision persistence, autosave-after-successful-edit, project recovery/open/rename, media import, media-bin search, folder/tag organisation and relinking were reused. Added saved-project name/ID search and status filtering. |
| 3.2 | Timeline Editing Completion | **offline_ci_passed** | Added confirmed ripple delete using existing locked-track protection, edit navigation, fit-to-timeline, track-label selection and scoped keyboard navigation. Run #336 passed: 459 Python, 98 Node, JS syntax and D1 migration checks. Hosted/Android acceptance remains deferred. |
| 3.3 | Export and Delivery System | **offline_ci_passed** | Added supported MP4 export profile/quality settings, real MLT video verification, project audio-mix M4A/MP3/WAV delivery, safe SRT/VTT sidecars, durable parent-scoped export jobs/history/retry/downloads, bounded progress and private-storage safeguards. Final CI run #387 passed 467 Python tests, 110 Node tests and D1 migration validation. Hosted/Android acceptance remains deferred. |
| 3.4 | Project Quality and Recovery | **offline_ci_passed** | Added bounded authenticated video/audio technical receipts, SHA-256 project/history checkpoint integrity, one-time legacy baselines, fail-closed reads/edit/recovery, revision-safe project/media updates and Studio quality/recovery status. CI #463 passed 468 Python tests, 127 Node/Studio/Worker tests, JavaScript syntax and all D1 migrations. Hosted/Android acceptance remains deferred. |
| 3.5 | Advanced Transform and Animation | **offline_ci_passed_with_deferred_enhancements** | 2D cinematic transform controls plus genuine Blender 3D scene/camera-path rendering and timeline clip insertion. CI #481: 481 Python, 133 Node, 0 skipped; JS checks and D1 migrations passed. Dedicated draggable 3D viewport and spline/eased 3D camera interpolation deferred; hosted/Android acceptance also deferred. |
| 3.6 | Speed and Time Editing | **offline_ci_passed** | Constant-speed duration recalculation, linked AV speed curves, pitch preservation/shift control and Studio freeze-frame hold; final-head CI #46946810034 passed (503 Python, 134 Node, 0 skipped/failures, Blender integration available, JS/D1 checks green) |
| 3.7 | Transitions and Compositing | **offline_ci_passed_with_deferred_scope** | Transition add/update/remove, mobile controls and advanced RGB `avfilter.colorkey` chroma path with conditional RGBA frame negotiation. Run #605 passed on final head `d4f4aac1`: 512 Python, 135 Node, real wipe/chroma render tests, Blender, JS and D1 checks. Blend modes, geometric masks and spill suppression deferred; hosted/Android acceptance remains open. |
| 3.8 | Professional Colour Editing | `layer_1_offline_ci_passed` | Layer 1: brightness, contrast, saturation, exposure, temperature, hue and RGB colour balance; canonical effect stack, enable/disable/remove/reset and real decoded-pixel tests. Run #617 passed 520 Python, 136 Node, JS and D1 checks. Curves, vibrance, HSL, gamma, LUT and creative finishing remain deferred. |
| 3.9 | Advanced Audio Studio | **in_progress** | Waveform and beat suggestions/markers are CI-verified; browser voiceover recording and private import are implemented. Audio/video sync and real-render verification of voice effects remain open. See the approved Task 3.9 plan. |
| 3.10 | Graphics and Asset Library | not_started | Editable graphics, reusable templates, licensed assets and brand kits |
| 3.11 | Image and Thumbnail Studio | not_started | Image editing, thumbnail canvas and image export |
| 3.12 | AI Editing Assistant | not_started | Natural-language editing improvements, scene detection, smart media search and suggestions |
| 3.13 | Cloud Projects and Collaboration | not_started | Cross-device synchronisation, review links, version conflicts and shared workspaces |
| 3.14 | Final Stage 3 Integration and Acceptance | not_started | Cross-feature testing, security audit, generated-media verification and final records |

## Task 3.7 — Transitions and Compositing

**Status:** `offline_ci_passed_with_deferred_scope`  
**Verified branch head:** `d4f4aac1cce99af4568410798b4d5a4182426255`  
**Verification:** [GitHub Actions run #605](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/47053688734) — success on the exact branch head.

- User approved the design and test-first implementation plan on 2026-12-02. Plan: `docs/superpowers/plans/2026-12-02-task-3-7-transitions-compositing.md`.
- Added registered `timeline.update_transition` and `timeline.remove_transition` operations with fail-closed validation and undoable mutations; added phone-sized Studio controls for transition add/update/remove.
- Advanced chroma exposes bounded `similarity` and `blend` controls. The verified advanced path uses RGB `avfilter.colorkey` and requests RGBA MLT frames only when that effect is present; normal output encoding remains `yuv420p`. The previous YUV `avfilter.chromakey` path discarded alpha before compositing and is not used for the advanced path.
- Real-render coverage verifies horizontal wipe output and advanced chroma transparency over a lower video track using pixel-level assertions. CI runs the MLT suite under Xvfb to provide the display required by the installed composite fallback.
- Final run #605 passed **512 Python tests** and **135 Node/Studio/Worker tests**, with zero failures. Blender 4.0.2 integration was available; JavaScript checks and all D1 migration validations passed.
- **Deferred scope:** blend modes, geometric shape masks and chroma spill suppression are not implemented or exposed. They require separate supported-filter investigation and real-render acceptance before being added.
- **Separate acceptance gates:** hosted Worker/D1/private-media lifecycle and real Android-device interaction/download remain untested and deferred. This status is offline/code acceptance only.
- No merge, deployment, release or changes to `main`.

## Task 3.1 — Project and Media Management

**Status:** `offline_ci_passed`  
**Implementation commit:** `db4b3e0a95a83807ea4755ed77abea8d9c94cbd8`  
**Final test-hardening commit:** `e606dab99e4c591a7d3d22e87117aa9f9e97a782`  
**Verification run:** [GitHub Actions run #332](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46276025345)  
**Observed result:** 458 Python tests passed; 97 Node/Studio/Worker tests passed; 0 Node failures; both existing JavaScript syntax checks passed; inline application script syntax test passed; all checked-in D1 migrations applied successfully to in-memory SQLite.

### Implemented change

- Added accessible saved-project search by project name or ID, case-insensitive.
- Added status filtering for All, Queued, Running, Completed and Failed.
- Combined search and status filters while preserving server-provided newest-first order.
- Added distinct no-project and no-match messages.
- Disclosed that filtering covers only the newest 100 projects returned by the existing endpoint.
- Preserved existing project open, revision-safe rename, refresh and recovery behavior.
- Used text nodes/textContent for project names and details; no new HTML injection path.
- No Worker API, D1 migration, renderer, project model, media storage or runtime dependency was added.

### Existing functionality explicitly reused

- Revisioned project checkpoints persisted after successful edits.
- Recovery checkpoints, including failed/in-progress job recovery.
- Saved-project open, last-opened restoration and revision-safe rename.
- Media import and upload limits.
- Media-bin filename/type/folder/tag search and organisation.
- Media relinking with type and revision checks.

### Deferred acceptance

- Hosted Worker/private-media lifecycle acceptance remains outstanding.
- Real Android-device acceptance remains outstanding.
- No deployment, merge, release, or production infrastructure change was performed.

## Task 3.2 — Timeline Editing Completion

**Status:** `offline_ci_passed`  
**Final implementation commit:** `934513c836c26c586b78fd05e7abcc90f4b074a0`  
**Verification:** [GitHub Actions run #338](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46367888478) — success.

### Implemented

- Added a distinct, confirmation-gated **Ripple delete — close gap** action; ordinary Delete remains separate.
- Disabled ripple delete when the selected clip belongs to a locked track. The handler also checks the lock before submitting.
- Reused the existing `timeline.ripple_delete_clip` operation and its existing confirmation metadata.
- Added Previous Edit / Next Edit navigation across clip boundaries and markers.
- Added Fit Timeline using the visible viewport and the existing 50–200 zoom range.
- Made track labels keyboard-operable and synchronised them with the existing track manager selector in both directions, including accessible pressed state.
- Added timeline-focused Left/Right frame stepping and Home/End navigation, with a safe 30 fps fallback and guards against intercepting focused controls.
- Extended timeline end/seek calculations to include marker positions.

### Safety finding and reuse

- The initial audit suspected that ripple delete did not reject locked tracks. Inspection and the new regression test proved the existing `ProjectToolExecutor._find_clip` guard already rejects all edits targeting a locked track before mutation.
- The backend regression test passed immediately and verified that the project remains unchanged. No duplicate guard was added; `video-editor/project_tool_executor.py` was not modified.
- Existing overlap rejection, same-track-only shifting, transition cleanup and group cleanup remain unchanged.

### Changed application/test files

- `video-editor/cloudflare/public/index.html`
- `video-editor/cloudflare/public/studio.js`
- `video-editor/cloudflare/tests/studio-ui.test.mjs`
- `video-editor/tests/test_project_tool_extensions.py`

The approved plan is `docs/superpowers/plans/2026-11-29-task-3-2-timeline-editing-completion.md`. No new API, operation, schema, D1 migration, runtime dependency, paid service or billing requirement was introduced.

### Verification and review

- Actions run #334 observed the expected UI red phase: the new Task 3.2 UI test failed because the controls were absent; 97 other Node tests passed. The backend locked-track regression passed immediately because the existing guard already provided the behavior.
- Final Actions run #336 passed on the final implementation commit: **459 Python tests**, **98 Node tests**, **0 failures**, JavaScript syntax checks and all checked-in D1 migrations applied to in-memory SQLite.
- Review outcome: **PASS** for offline/code acceptance. Specialist perspectives were completed by this same ChatGPT session, not independent agents. No Critical or Important findings remain.
- Hosted Worker/private-media lifecycle and real Android-device acceptance remain outstanding. No merge, deployment, publication or release occurred; `main` remains untouched.

## Task 3.4 — Project Quality and Recovery

**Status:** `offline_ci_passed`  
**Implementation commit:** `3a59da28403abc74eabf141a9511c1d6b930863a`  
**Verification:** [GitHub Actions run #463](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46541507534) — success.

### Implemented

- Added additive D1 migration `0004_quality_recovery.sql` for bounded output receipts and project/history SHA-256 digests.
- Video render and video/audio export receipts are accepted only on authenticated successful-output callbacks with a stored output asset. The Worker validates strict receipt fields, bounds, checksums, stream metadata, review intervals and explicit semantic-not-evaluated declarations.
- Video receipts include codec, dimensions, available frame rate, duration, file size, SHA-256, technical-analysis coverage, black/freeze/silence review intervals and limitations.
- Audio-only receipts include codec, sample rate, channels, duration, file size and SHA-256. The receipt and Studio explicitly disclose that waveform/silence and semantic audio analysis were not performed.
- Receipts are exposed only through existing authenticated job and export-history APIs and displayed in Studio with safe text nodes.
- Project and undo/redo JSON snapshots are SHA-256 hashed over the exact persisted UTF-8 text. The Worker verifies digests and project revision before authenticated checkpoint reads, runner internal reads, media mutations, rename, AI/manual edits, export creation and export retry.
- Legacy rows without digests receive a conditional one-time baseline labelled `baseline_established`; this is not represented as historical verification.
- Corrupt, partial or mismatched checkpoints fail closed. No automatic rollback or destructive repair is performed.
- Failed jobs with valid checkpoints retain the existing reopen/continue workflow. Active jobs remain read-only. Studio displays checkpoint status and saved timestamp.

### Verification and review

- Final Actions run #463 passed **468 Python tests**, **127 Node/Studio/Worker tests**, JavaScript syntax checks and all checked-in D1 migrations applied to in-memory SQLite.
- Regression coverage includes receipt schema/bounds, video/audio callback persistence, failed-output rejection, callback revision mismatch, digest creation, legacy baselining, tampered checkpoint rejection on authenticated and runner reads, export snapshot digests, media/rename digest updates and Studio status/receipt rendering.
- Security and recovery review: callback-secret/app-token boundaries retained; receipts contain no signed URLs or storage paths; checkpoint mismatch blocks edits/recovery; output review flags are disclosed as heuristics; semantic content quality is not claimed.
- Review outcome: **PASS WITH DEFERRED MINORS**. Specialist perspectives were completed by this same ChatGPT session, not independent agents. No Critical or Important findings remain.
- Process note: focused regression tests and full green CI were captured, but a separate pre-implementation red-phase run was not recorded for every behavior. This is recorded as a TDD evidence gap rather than claiming otherwise.
- Hosted Cloudflare Worker/D1/private-storage acceptance and real Android-device acceptance remain outstanding. No deployment, merge, publication or release occurred.

## Completion rules

1. Do not mark a task complete from a draft or plan alone.
2. Record implementation commit, exact paths, focused tests, full CI evidence and review outcome.
3. Keep hosted/Android acceptance distinct from offline/code acceptance.
4. Do not begin the next task until its own design and implementation plan are approved.
5. Stage 3 is not complete until Task 3.14 and all required acceptance checks are supported by evidence.


## Task 3.5 — Advanced Transform and Animation

**Status:** `offline_ci_passed_with_deferred_enhancements`  
**Verified implementation head:** `96d1a95e1ecc50e970874f09145ba330a2a4a52c`  
**Verification:** [GitHub Actions run #481](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46621805680) — success.

### Implemented
- 2D camera-movement presets are explicitly 2D image transforms: Dolly in/out, Tilt up/down and bounded handheld shake. Existing crop, framing, keyframe graph and animation controls remain integrated.
- Added `video-editor/scene3d.py` for versioned scene validation, bounded resources and Blender/FFmpeg/FFprobe orchestration.
- Added `video-editor/blender_scene_renderer.py` as a fixed trusted Blender script that creates real mesh geometry, a perspective camera, camera-path keyframes, lighting and rendered frames.
- Added the registered `scene3d.create_clip` operation in `video-editor/tool_registry.py` and `video-editor/project_tool_executor.py`. It validates target tracks and asset limits, removes failed output and returns a generated video clip for the existing timeline/private-media lifecycle.
- Added Studio scene JSON authoring and render-to-timeline controls in `video-editor/cloudflare/public/index.html` and `video-editor/cloudflare/public/studio.js`.

### Regression and real-render evidence
- Workflow [#481](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46621805680) ran on the free GitHub-hosted runner with Blender 4.0.2, FFmpeg and FFprobe installed.
- 481 Python tests passed; the Blender integration test did not skip and rendered 12 PNG frames. The test verified 12 frame hashes with more than one distinct hash, an MP4 output, Blender as renderer and expected duration.
- 133 Node/Studio/Worker tests passed with zero skipped; JavaScript syntax checks passed; all D1 migrations applied to in-memory SQLite.
- Scene validation and renderer bounds were reviewed; no arbitrary scripts or user-supplied renderer commands are executed.

### Deferred limitations
- No dedicated draggable real-time 3D viewport: users author the validated scene/camera path in the JSON editor and preview the rendered clip in the existing timeline preview.
- 3D camera interpolation is linear; spline/eased camera interpolation is deferred.
- Live Worker/D1/private GitHub asset-upload acceptance and Android-device acceptance remain outstanding. No production configuration was changed.



## Task 3.6 — Speed and Time Editing

**Status:** `offline_ci_passed`  
**Current implementation branch:** `video-editor-lab`  
**Verified final code/test head:** `4dbafa98e517f6d080c396f9a225a28976ad869e`  
**Verification:** [GitHub Actions run #46946810034](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46946810034) — success on the exact branch head. Python: **503 passed** in 50.95s. Node/Studio/Worker: **134 passed, 0 failed, 0 skipped**. Blender 4.0.2 was available, so the existing real 3D integration test ran rather than skipped. MLT `7.22.0-1build6`; FFmpeg/FFprobe `6.1.1-3ubuntu5`. JavaScript syntax checks passed; all checked-in D1 migrations applied successfully to in-memory SQLite. This final run includes the corrected speed-volume guard and tempo-filter unit tests. Task 3.6 and Stage A offline/code acceptance are now closed. Hosted Worker/private-storage and actual Android-device acceptance remain separate future gates.

### Implemented

- Constant-speed edits retain the source range and calculate a frame-aligned timeline duration. If the requested rate cannot fit the project frame grid, the tool returns the closest representable rate. Linked AV clips can be updated atomically; incompatible groups, locked tracks and timeline collisions are rejected.
- Playback-rate keyframes are supported on audio and video. Linked curves synchronize keyframes and base rate, and add/remove/clear operations recalculate source out-points.
- Studio reuses the existing keyframe graph and adds linked speed/pitch controls. The existing freeze-frame operation is exposed through an overlay-track selector, with overlap preflight before still extraction.
- **Audio speed implementation changed after real MLT failures:** MLT 7.22.0's timewarp producer is retained for video, but speed-edited audio is rebuilt with FFmpeg. The MLT runner also uses FFmpeg 6.1.1. Speed-edited MLT producers have their audio stream disabled; the same sampled speed segments, source in/out range and timeline frame positions drive the FFmpeg audio stems.
- Pitch preservation defaults on for AV speed edits and uses chained FFmpeg `atempo` filters (each factor kept within 0.5x–2x). Turning preservation off uses `asetrate` followed by resampling to create the natural pitch shift. The resulting stems are mixed with the MLT base audio at 48 kHz. Unchanged, normal-speed audio remains on the existing MLT path.
- Overlapping AV audio stems are mixed in the same output pass. Linked curves are tested with both audio from the video source and a separate audio-track source. Audio/video output durations are checked against each other.
- Speed ramps combined with volume automation remain explicitly rejected until separately proven safe. Reverse playback, optical-flow synthesis, animated visual transforms and clip-effect combinations remain outside the supported scope.

### Regression coverage

- `video-editor/tests/test_project_tool_extensions.py`: duration recalculation, linked constant speed, linked curve/pitch propagation, curve clearing, sub-0.1x pitch-shift opt-out, timeline-overlap rejection and freeze-hold overlap rejection.
- `video-editor/tests/test_mlt_renderer.py`: audio speed-curve compilation and pitch-mode plan output.
- `video-editor/tests/test_pitch_preserving_speed_integration.py`: normal-speed baseline, natural 2x pitch shift, 48 kHz-source speed, pitch-preserved 2x output, linked AV source-frequency checks, audio/video duration equality, unsupported speed/volume guard and FFmpeg tempo-factor unit tests.
- `video-editor/cloudflare/tests/studio-ui.test.mjs`: speed, pitch and freeze-hold Studio controls.

### Verified evidence so far

- Runner versions from Actions: MLT `7.22.0-1build6`; FFmpeg/FFprobe `6.1.1-3ubuntu5`.
- [Actions run #46935409327](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46935409327), commit `d370a1032f72e01ce77114e3b4bd34a990b194a9`: 500 Python tests and 134 Node tests passed; D1 migrations passed.
- [Actions run #46935636225](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46935636225), commit `4cb619ba3bed8185c82b45576e8ca65390c94b65`: 500 Python tests and 134 Node tests passed; JavaScript checks and D1 migrations passed. This run included the linked test with embedded video audio, a separate audio track, frequency-band checks and stream-duration equality.
- Later commits `264680666ef612ff682cf6b12c51d45ecd8768a0`, `a144f2c46f0817a94b72f87f3569f1c2ba6fe79a`, `c31f275d61c6d59709ab9cc6008cf05576cbb97c` and `901950832b41e31a9e2b2a93591942a9c70fd1af` added the explicit unsupported-combination regression, clarified its guard, added a manual workflow trigger and added two FFmpeg tempo-filter unit tests. They did not yet have a fresh green run when the follow-up commits landed; a new full CI run #46937520711 has now started on the latest code/test head and remains in progress.
- Manual GitHub Actions dispatch was checked using the signed-in repository owner account, but the workflow page showed no `Run workflow` control. The container could not reach GitHub to clone/run the suite locally. This is a verification blocker, not a test pass.

### Acceptance still required

- Final-head full Actions run #46946810034 was inspected; its pytest, Node, JavaScript syntax and D1 migration steps passed.
- Frequency-based pitch checks, linked video-source plus separate-audio tests, output stream-duration equality, unsupported speed/volume guard and tempo-filter tests are included in the passing Python suite.
- No Python or Node tests failed or skipped; Blender was available for the real 3D regression.
- Hosted Worker/private-storage and physical Android-device acceptance remain separate from offline CI acceptance.
- No merge, deployment, release or change to `main` has been performed.
