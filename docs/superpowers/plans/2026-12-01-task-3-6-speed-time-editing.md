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
- The first MLT `warp_pitch`/`rbpitch` approach was replaced after real-frequency acceptance failed; speed-edited audio now uses FFmpeg `atempo` or `asetrate` + resampling.

## Design decisions
- Reuse the existing canonical clip model, linked clip groups, keyframe graph, `timeline.create_freeze_frame` operation and MLT renderer.
- Pitch preservation defaults on for video/audio speed edits, matching the existing pitch-preserving integration acceptance test. Users can explicitly disable it to hear the natural speed-related pitch shift.
- Constant speed edits preserve the selected source range and recompute a frame-aligned timeline duration. The tool returns the closest representable playback rate when frame quantization prevents the exact requested rate. When linked AV sync is selected, all linked video/audio clips are updated atomically; incompatible groups, locked tracks and timeline collisions are rejected.
- Speed-curve keyframes can be synchronized to linked audio clips. The same clip-local curve drives the video and audio timewarp. Unsupported mixed combinations remain rejected rather than silently ignored.
- Pitch preservation is a per-clip boolean and defaults on for AV speed edits. The implementation uses FFmpeg `atempo` for pitch-preserving audio and `asetrate` + resampling for natural pitch shift; rates below 0.1x remain rejected when pitch preservation is on.
- Expose a direct freeze-frame hold action in Studio using the selected video clip, playhead source time, selected overlay track and an explicit hold duration.
- Existing source media remains unchanged; all edits remain undoable project-model operations.

## Implementation and test sequence
1. Add failing project-executor tests for duration recalculation, linked AV constant-speed synchronization, atomic rejection, pitch preference and linked speed-curve propagation.
2. Add failing MLT compiler/integration tests for audio speed curves and actual pitch-compensated versus pitch-shifted output.
3. Add failing Studio tests for pitch controls, linked-speed toggle, dedicated speed-curve graph context and freeze-frame hold controls.
4. Implement model validation and executor behavior, preserving existing defaults and revision/undo semantics.
5. Keep MLT responsible for video time-remapping. For speed-edited AV clips, disable MLT producer audio and process source audio with FFmpeg from the exact same sampled speed segments. Use chained `atempo` for preserved pitch and `asetrate` + resampling for natural pitch shift; keep unsupported speed-plus-volume automation combinations explicit.
6. Wire mobile-friendly Studio controls to existing registered operations; use safe DOM text APIs.
7. Run focused tests, full Python and Node suites, JavaScript syntax checks, D1 migrations and fresh GitHub Actions. Inspect actual generated audio/video evidence.
8. Update project state and Stage 3 ledger with verified results and any remaining limitations.

## Acceptance criteria
- Constant-speed edits keep the source in/out range and produce the correct new timeline duration.
- Optional linked AV sync updates compatible linked video/audio clips together or rejects the whole edit without partial mutation.
- Video and linked audio speed curves use the same keyframes/source progression; actual rendered video and FFmpeg audio streams have matching durations and verified source-tone output.
- Pitch compensation is an explicit, validated per-clip choice and defaults on for AV clips; opting out produces the expected speed-related pitch shift.
- Freeze-frame holds can be created directly from Studio and remain ordinary generated timeline assets.
- Speed graph remains touch- and keyboard-operable.
- Real generated-media tests, all regression tests, JavaScript checks and D1 migrations pass.
- No paid service, new runtime dependency, secret change, merge or deployment.

## Known scope limits
- Reverse playback, optical-flow frame interpolation and extreme slow-motion synthesis are not part of this task.
- Speed curves combined with volume automation, animated visual transforms or clip effects remain disabled unless separately proven safe.
- Hosted Worker/private-storage and physical Android-device acceptance remain separate from offline CI.

## Implementation update — FFmpeg audio speed path (2026-12-02)

- Renderer/test implementation head: `901950832b41e31a9e2b2a93591942a9c70fd1af` on `video-editor-lab`.
- MLT timewarp audio was observed to fail frequency acceptance in the runner (2x output measured about 478.9 Hz rather than 880 Hz; pitch-preserved output about 239.9 Hz rather than 440 Hz; linked curve about 121.1 Hz rather than 440 Hz). MLT 7.22.0 and FFmpeg 6.1.1 versions were confirmed from the runner.
- New path uses MLT for video and FFmpeg for speed-edited audio. `atempo` preserves pitch; `asetrate` followed by resampling intentionally shifts pitch; linked AV sources use the same sampled speed segments and are mixed at timeline positions.
- Earlier successful full-suite evidence: runs #46935409327 and #46935636225, each 500 Python + 134 Node tests, with D1 migrations passing. Run #46935636225 included the linked dual-source AV frequency and duration assertions.
- Final guard/unit-test changes after #46935636225 are being tested in fresh push run #46937520711 on code/test head `901950832b41e31a9e2b2a93591942a9c70fd1af`. At the last check, core dependency installation was still in progress; test results were not yet available. Keep Task 3.6 verification-pending until the run completes successfully.

