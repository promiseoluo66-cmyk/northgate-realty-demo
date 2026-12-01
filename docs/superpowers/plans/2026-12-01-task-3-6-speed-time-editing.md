# Task 3.6 — Speed and Time Editing

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`
**Branch:** `video-editor-lab`
**Approval:** User explicitly directed implementation, tests and completion on 2026-12-01.
**Budget:** $0; existing Python, MLT, FFmpeg and browser code only.
**Release boundary:** No merge, deployment, publication, release, billing or changes to `main`.

## Goal
Complete the existing speed/time workflow by extending its current keyframe graph, constant-speed operation, freeze-frame operation and MLT timewarp renderer. Do not create duplicate editors or renderers.

## Current implementation findings
- Constant speed and keyframed video speed ramps already exist.
- The generic touch keyframe graph already displays and edits `playback_rate`.
- Freeze-frame extraction already creates a generated still-image hold and has a real MLT render integration test.
- MLT timewarp already renders constant speed and video speed ramps, but audio speed curves are rejected.
- Constant-speed edits currently change only `playback_rate`, not the clip's timeline duration.
- The UI does not expose a pitch-compensation control or a direct freeze-hold workflow.
- MLT's documented `warp_pitch` option enables pitch compensation and defaults off; this will be explicit and opt-in so existing projects retain their current sound.

## Design decisions
- Reuse the existing canonical clip model, linked clip groups, keyframe graph, `timeline.create_freeze_frame` operation and MLT renderer.
- Pitch preservation defaults on for video/audio speed edits, matching the existing pitch-preserving integration acceptance test. Users can explicitly disable it to hear the natural speed-related pitch shift.
- Constant speed edits preserve the selected source range and recompute a frame-aligned timeline duration. The tool returns the closest representable playback rate when frame quantization prevents the exact requested rate. When linked AV sync is selected, all linked video/audio clips are updated atomically; incompatible groups, locked tracks and timeline collisions are rejected.
- Speed-curve keyframes can be synchronized to linked audio clips. The same clip-local curve drives the video and audio timewarp. Unsupported mixed combinations remain rejected rather than silently ignored.
- Pitch compensation is a per-clip boolean implemented with MLT's optional `warp_pitch`/ `rbpitch` service. It is validated for speeds of 0.1x or higher; rendering fails clearly if the filter is unavailable.
- Expose a direct freeze-frame hold action in Studio using the selected video clip, playhead source time, selected overlay track and an explicit hold duration.
- Existing source media remains unchanged; all edits remain undoable project-model operations.

## Implementation and test sequence
1. Add failing project-executor tests for duration recalculation, linked AV constant-speed synchronization, atomic rejection, pitch preference and linked speed-curve propagation.
2. Add failing MLT compiler/integration tests for audio speed curves and actual pitch-compensated versus pitch-shifted output.
3. Add failing Studio tests for pitch controls, linked-speed toggle, dedicated speed-curve graph context and freeze-frame hold controls.
4. Implement model validation and executor behavior, preserving existing defaults and revision/undo semantics.
5. Extend MLT compilation to allow audio speed curves and set `warp_pitch` only when pitch preservation is requested. Keep unsupported speed-plus-volume automation combinations explicit.
6. Wire mobile-friendly Studio controls to existing registered operations; use safe DOM text APIs.
7. Run focused tests, full Python and Node suites, JavaScript syntax checks, D1 migrations and fresh GitHub Actions. Inspect actual generated audio/video evidence.
8. Update project state and Stage 3 ledger with verified results and any remaining limitations.

## Acceptance criteria
- Constant-speed edits keep the source in/out range and produce the correct new timeline duration.
- Optional linked AV sync updates compatible linked video/audio clips together or rejects the whole edit without partial mutation.
- Video and linked audio speed curves use the same keyframes and remain time-aligned in actual MLT output.
- Pitch compensation is an explicit, validated per-clip choice and defaults on for AV clips; opting out produces the expected speed-related pitch shift.
- Freeze-frame holds can be created directly from Studio and remain ordinary generated timeline assets.
- Speed graph remains touch- and keyboard-operable.
- Real generated-media tests, all regression tests, JavaScript checks and D1 migrations pass.
- No paid service, new runtime dependency, secret change, merge or deployment.

## Known scope limits
- Reverse playback, optical-flow frame interpolation and extreme slow-motion synthesis are not part of this task.
- Speed curves combined with volume automation, animated visual transforms or clip effects remain disabled unless separately proven safe.
- Hosted Worker/private-storage and physical Android-device acceptance remain separate from offline CI.
