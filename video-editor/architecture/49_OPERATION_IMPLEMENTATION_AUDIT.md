# 52-Operation Implementation Audit — Stage 1 Lab

**Repository:** promiseoluo66-cmyk/northgate-realty-demo  
**Branch:** video-editor-lab  
**Audit basis:** registered tool definitions, executor dispatch source, test-file references and current Studio UI references.

## Summary

- 52 unique registered operations found.
- Executor dispatch reference found for all 52.
- 49 operations have feature/subsystem test-file references; the remaining operations are covered by shared controller and registry-contract tests.
- `render.export` now has direct executor tests for confirmation, valid export dispatch, unsafe filenames, missing configuration, overwrite protection and failure isolation. A generated-video integration test exercises the real MLT renderer and probes the MP4 output.
- 34 operations are referenced by direct Studio UI code. The remaining operations are available through the AI/backend tool path rather than dedicated direct controls.
- This is a source-and-test-reference audit, not a claim that every edge case or live render outcome has been independently proven. All entries remain subject to the edge-case review below.

## Operation-by-operation inventory

Status meaning:
- **PASS (first-pass):** an executor dispatch reference and at least one feature/subsystem test-file reference were found. This does not mean every edge case is covered.
- **PARTIAL:** an executor dispatch reference exists, but only contract/registry evidence was found; dedicated end-to-end tool execution evidence remains to be added.
- **MISSING:** no executor dispatch reference was found.
- Studio **Yes** means direct Studio source references the operation. **AI/backend** means the tool is available through the registered AI/backend pathway, not a dedicated Studio button.

| # | Operation | Executor | Test references | Studio path | First-pass status |
|---:|---|---|---|---|---|
| 1 | `project.inspect` | Found | test_ai_tool_controller.py; test_tool_registry.py | AI/backend | PASS |
| 2 | `media.list` | Found | test_project_tool_extensions.py; test_tool_registry.py | AI/backend | PASS |
| 3 | `media.organize_asset` | Found | test_project_tool_extensions.py; test_capability_catalogue.py; test_tool_registry.py | Yes | PASS |
| 4 | `quality.inspect_media` | Found | test_quality_inspection.py; test_tool_registry.py | AI/backend | PASS |
| 5 | `audio.analyze_media` | Found | test_quality_inspection.py; test_tool_registry.py | AI/backend | PASS |
| 6 | `media.detect_scenes` | Found | test_quality_inspection.py; test_tool_registry.py | AI/backend | PASS |
| 7 | `project.set_profile` | Found | test_stage1_tasks_4_5.py | Yes | PASS |
| 8 | `timeline.add_track` | Found | test_stage1_tasks_4_5.py; test_tool_registry.py | Yes | PASS |
| 9 | `timeline.remove_track` | Found | test_stage1_tasks_4_5.py; test_tool_registry.py | Yes | PASS |
| 10 | `timeline.replace_clip_media` | Found | test_project_tool_extensions.py; test_capability_catalogue.py; test_tool_registry.py | Yes | PASS |
| 11 | `timeline.ripple_insert_clip` | Found | test_stage1_tasks_2_3.py; test_project_tool_extensions.py; test_capability_catalogue.py; test_tool_registry.py | Yes | PASS |
| 12 | `timeline.ripple_overwrite_clip` | Found | test_stage1_tasks_2_3.py; test_capability_catalogue.py | Yes | PASS |
| 13 | `timeline.add_clip` | Found | test_ai_tool_controller.py; test_tool_registry.py | Yes | PASS |
| 14 | `timeline.add_text_clip` | Found | test_ai_tool_controller.py; test_dual_ai_controller.py; test_tool_registry.py | AI/backend | PASS |
| 15 | `captions.import_subtitles` | Found | test_stage1_tasks_2_3.py; test_capability_catalogue.py | Yes | PASS |
| 16 | `captions.add_word_timed` | Found | test_project_tool_extensions.py | AI/backend | PASS |
| 17 | `text.update_clip` | Found | test_project_tool_extensions.py | AI/backend | PASS |
| 18 | `timeline.move_clip` | Found | test_stage1_tasks_2_3.py; test_tool_registry.py | Yes | PASS |
| 19 | `timeline.group_clips` | Found | test_stage1_tasks_2_3.py; test_capability_catalogue.py | Yes | PASS |
| 20 | `timeline.ungroup_clips` | Found | test_stage1_tasks_2_3.py; test_capability_catalogue.py | Yes | PASS |
| 21 | `timeline.add_marker` | Found | test_stage1_tasks_2_3.py; test_capability_catalogue.py | Yes | PASS |
| 22 | `timeline.move_marker` | Found | test_stage1_tasks_2_3.py; test_capability_catalogue.py | Yes | PASS |
| 23 | `timeline.remove_marker` | Found | test_stage1_tasks_2_3.py; test_capability_catalogue.py | Yes | PASS |
| 24 | `timeline.duplicate_clip` | Found | test_project_tool_extensions.py | Yes | PASS |
| 25 | `timeline.slip_clip` | Found | test_project_tool_extensions.py; test_capability_catalogue.py; test_tool_registry.py | Yes | PASS |
| 26 | `timeline.trim_clip` | Found | test_stage1_tasks_4_5.py; test_tool_registry.py | Yes | PASS |
| 27 | `timeline.split_clip` | Found | test_ai_tool_controller.py; test_stage1_tasks_2_3.py; test_tool_registry.py | Yes | PASS |
| 28 | `timeline.delete_clip` | Found | test_ai_tool_controller.py; test_stage1_tasks_2_3.py; test_tool_registry.py | Yes | PASS |
| 29 | `timeline.ripple_delete_clip` | Found | test_project_tool_extensions.py | AI/backend | PASS |
| 30 | `track.set_state` | Found | test_project_tool_extensions.py; test_stage1_tasks_4_5.py; test_tool_registry.py | Yes | PASS |
| 31 | `track.reorder` | Found | test_project_tool_extensions.py; test_capability_catalogue.py; test_tool_registry.py | Yes | PASS |
| 32 | `track.rename` | Found | test_project_tool_extensions.py | Yes | PASS |
| 33 | `track.set_locked` | Found | test_project_tool_extensions.py; test_stage1_tasks_2_3.py | Yes | PASS |
| 34 | `clip.set_speed` | Found | test_project_tool_extensions.py; test_ai_tool_controller.py; test_cloudflare_runner.py; test_dual_ai_controller.py | Yes | PASS |
| 35 | `clip.set_transform` | Found | test_project_tool_extensions.py; test_ai_tool_controller.py; test_tool_registry.py | Yes | PASS |
| 36 | `clip.set_framing` | Found | test_project_tool_extensions.py; test_tool_registry.py | Yes | PASS |
| 37 | `clip.set_crop` | Found | test_project_tool_extensions.py; test_capability_catalogue.py; test_tool_registry.py | Yes | PASS |
| 38 | `animation.set_keyframe` | Found | test_project_tool_extensions.py; test_ai_tool_controller.py; test_stage1_tasks_4_5.py; test_tool_registry.py | Yes | PASS |
| 39 | `animation.clear_keyframes` | Found | test_project_tool_extensions.py; test_capability_catalogue.py; test_tool_registry.py | Yes | PASS |
| 40 | `animation.remove_keyframe` | Found | test_project_tool_extensions.py; test_capability_catalogue.py; test_tool_registry.py | Yes | PASS |
| 41 | `effect.add` | Found | test_ai_tool_controller.py; test_tool_registry.py | AI/backend | PASS |
| 42 | `effect.remove` | Found | test_stage1_tasks_4_5.py | AI/backend | PASS |
| 43 | `effect.set_enabled` | Found | test_project_tool_extensions.py | AI/backend | PASS |
| 44 | `timeline.add_transition` | Found | test_ai_tool_controller.py; test_tool_registry.py | AI/backend | PASS |
| 45 | `audio.set_gain` | Found | test_ai_tool_controller.py; test_tool_registry.py | AI/backend | PASS |
| 46 | `audio.set_fade` | Found | test_ai_tool_controller.py; test_tool_registry.py | AI/backend | PASS |
| 47 | `history.undo` | Found | test_ai_tool_controller.py | Yes | PASS |
| 48 | `history.redo` | Found | test_ai_tool_controller.py | Yes | PASS |
| 49 | `render.export` | Found | test_render_export_operation.py; test_tool_registry.py | AI/backend | PASS |
| 50 | `media.extract_audio` | Found | test_project_tool_extensions.py | AI/backend | PASS (automated generated-media test) |
| 51 | `timeline.create_freeze_frame` | Found | test_project_tool_extensions.py | AI/backend | PASS (automated generated-media test) |
| 52 | `media.create_proxy` | Found | test_project_tool_extensions.py; test_cloudflare_runner.py; test_tool_registry.py | Yes | PASS (real FFmpeg proxy, size/duration checks, undo/redo, cleanup, mocked private MP4 upload and Worker private-repository guard; run #121) |

## Offline edge-case audit results and remaining hosted acceptance

The offline audit now covers the following shared and feature-specific dimensions across the registered operation set:

1. All 52 schemas are closed; tests cover required fields, unknown arguments, declared numeric boundaries and malformed identifier arrays.
2. Stale project revisions are rejected for all 52 operations before any mutation.
3. A multi-operation transaction is atomic when a later operation fails; undo/redo restore project state and advance revisions independently.
4. Destructive operations and export retain explicit confirmation gates.
5. Feature-specific tests cover track locks, overlap conditions, cross-track ripple, group cleanup, markers, keyframes, effects, audio routing, generated media, proxy cleanup and UI/backend integration.
6. Real MLT integration tests verify freeze-frame pixels and pitch-preserving speed output. The runner verifies generated audio, still and proxy files before private storage upload.

The operation audit additionally verifies stale-revision rejection across all 52 operations, batch rollback, undo/redo and confirmation gates. Task 9 proxy tests verify real FFmpeg output dimensions/duration, duplicate rejection, partial-file cleanup, no-overwrite behaviour, undo/redo and the mocked private MP4 upload path. Task 4/5 tests cover track gain/pan validation and filter configuration, crop-keyframe validation, animated affine geometry, source-boundary rejection and additional easing curves. Run #121 passed (275 Python, 52 Node, D1 migrations). The live Worker/renderer configuration is intentionally not deployed in this test-only lab.

## Safety boundary

All work remains on `video-editor-lab`. Do not merge to Stable, change Northgate main, or deploy the Worker as part of this audit.


## Stage 2 extension — 62-operation reliability and security audit (2026-11-29)

The original 52-operation inventory above remains the historical Stage 1 audit. Stage 2 expanded the working registry to **62 unique operations**. The current reliability/security regression coverage is in `video-editor/tests/test_operation_audit.py`, `test_project_model.py`, `test_project_tool_extensions.py` and `cloudflare/tests/worker.test.mjs`.

- Registry audit: exactly 62 unique operation names, executor-dispatch references for every name, closed schemas, required-field enforcement, nested null/type checks, numeric-bound checks and explicit confirmation metadata.
- Revision safety: every registered operation is checked for stale-revision rejection without mutation; later-operation failure rolls back the earlier batch mutation; undo/redo restore snapshots as separate revisions.
- Feature persistence: feature-specific tests cover undo/redo and JSON save/reopen for graphics, title/text effects, bilingual captions and transcript correction/cut workflows.
- Asset path safety: project model rejects public URLs, absolute POSIX/Windows paths, traversal segments, backslashes, empty segments and ASCII control characters.
- Private media and untrusted images: Worker requires authorization, verifies the configured repository is private before signed delivery, only serves stored asset IDs, and validates PNG/JPEG/WebP container structure, MIME/extension agreement, static-only formats and dimension bounds. Existing 50 MiB/file and 200 MiB/project limits are tested; the 100-asset project limit now has a regression test.
- The 2026-11-29 review found and fixed two image import defects: image provenance/rights-note metadata is now decoded and bounded before any storage request, and valid image bytes are converted to a readable stream before the shared private upload helper is called. Regression tests verify malformed or oversized metadata produces HTTP 400 without external storage access, while a valid PNG is uploaded and its asset metadata/history are persisted.
- Optional AI gates are explicitly tested: automatic captions, AI stickers and TTS/dubbing remain disabled/gated; manual caption/transcript and native graphic workflows remain available.

**Full audit verification:** [run #46254440374](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46254440374) — 458 Python, 93 Node, zero failures/skips and D1 migrations passed. Outcome: **PASS WITH DEFERRED MINORS** for the offline scope. Hosted Worker/private-media lifecycle, actual Android acceptance and the production asset-retention/deletion policy remain deferred. No deployment or merge is implied.
