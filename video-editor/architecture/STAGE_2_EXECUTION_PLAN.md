# Stage 2 — Text, Captions and Transcript Editing

**Repository:** `promiseoluo66-cmyk/northgate-realty-demo`  
**Working branch:** `video-editor-lab`  
**Stage scope:** 15 capability IDs in the approved 118-entry catalogue  
**Budget:** $0; no paid billing, paid fallback or hidden AI credits  
**Rule:** Reuse the existing project model, tool registry, revisioned executor, MLT renderer and Studio. Do not duplicate registered operations.

## Stage 2 completion rule

A feature is complete only after its data contract, permission and validation rules, renderer/provider path, Studio controls, failure behaviour and relevant tests are present. Timing/text changes must survive save/reopen and undo/redo. Rendering features require generated-media checks, not only menu or unit tests.

## Task ledger

| Task | Capability IDs | Work and acceptance evidence | Status |
|---|---|---|---|
| 2.1 | `manual_subtitles`, `subtitle_import_export` | Edit existing caption text in Studio; import/export SRT/VTT; preserve cue text/timestamps to millisecond precision; reject malformed, overlapping and oversized cues; verify real MLT rendered edits. Reuse `captions.import_subtitles` and `text.update_clip`. | **Offline CI accepted** — run #45983414095 (276 Python, 64 Node, D1 migrations; real MLT caption render passed). Hosted/Android acceptance remains separate. |
| 2.2 | `word_timing` | Define validated source-linked transcript records with word text, start/end timestamps and optional speaker/confidence; ingest user-supplied timing; exact phrase search; map matches to timeline clips at constant speed and flag animated-speed mappings as unsupported. | **Offline CI accepted** — run #45985231376 (296 Python, 64 Node, D1 migrations passed). Hosted/Android acceptance remains separate. |
| 2.3 | `transcript_driven_editing` | Select inclusive timed word ranges on one chosen source clip; preview exact source/timeline range; apply only after explicit confirmation through an atomic split+ripple-delete transaction with undo/redo. Refuses keyframes, linked groups, transitions, locked tracks and overlapping clips. Limitation: one selected clip and its track; automatic multi-track A/V sync and pause/filler removal remain open. | **Offline CI accepted** — run #45986714784 (304 Python, 64 Node, D1 migrations passed). |
| 2.4 | `transcript_driven_editing` | Combine transcript timing with measured silence candidates; never label technical silence as a filler word; show source/timeline bounds and adjacent words; apply only one freshly remeasured cut after explicit approval. | **Offline CI accepted** — final run #46000546362 (314 Python, 69 Node, 0 Node failures, D1 migrations and real MLT silence-cut render passed). |
| 2.5 | `auto_captions` | Evaluate local/free speech-to-text runtimes, licences, model size/download, runner/mobile fit, compute and retention. Enable only after a genuinely $0 route passes real-footage timing tests; otherwise remain visibly gated. | **Feasibility evidence complete — gated_optional**; Whisper/whisper.cpp is a viable local candidate, but real-footage quality/runtime acceptance is still missing. |
| 2.6 | `text_style` | Add validated typography, background, shadow and spacing settings; render generated frame fixtures for every supported control. | **Offline CI accepted** — run #166: 319 Python tests, 71 Node/Studio/Worker tests and all checked-in D1 migrations passed; generated RGBA/ASS render tests cover advanced routing, font weight, letter/line spacing, background alpha and shadow blur. |
| 2.7 | `text_animation`, `caption_animations`, `karaoke_lyrics` | Canonical text keyframes, fade/loop presets, timed ASS karaoke highlighting and decoded-frame boundary tests. | Offline CI accepted |
| 2.8 | `title_templates` | Four built-in, versioned editable title templates; strict schema validation; copied styles and clip-local animation; mobile insertion; actual MLT decoded-frame, save/reopen, undo/redo and compatibility tests. | **Offline CI accepted** — run #46122647203 (368 Python, 74 Node, 0 failures, D1 migrations and generated MLT title frames passed). |
| 2.9 | `stickers_graphics` | Build editable shapes, arrows, frames and imported image overlays; validate dimensions and retain asset provenance/licence. | **Offline CI accepted** — run #46162416518 (410 Python, 79 Node, 0 failures, D1 migrations and decoded MLT graphic frames passed). Hosted Worker/Android acceptance remains separate. |
| 2.10 | `ai_stickers` | Research only after model licence, zero-cost quota, privacy and runtime are verified. | **Feasibility evidence complete — gated_optional**; the model licence is conditional and no dependable free GPU runtime is available. |
| 2.11 | `bilingual_captions` | Two independent editable language-tagged text tracks; independent manual SRT/VTT import/export; both/first/second language visibility controls; matching and offset cue timings; undo/redo and decoded MLT overlap/boundary verification. Automatic translation remains excluded. | **Offline CI accepted** — run #46184078496 (423 Python, 82 Node, 0 failures; D1 migrations and generated bilingual MLT frames passed). |
| 2.12 | `tts_dubbing` | Evaluate free, locally runnable voice options and exact commercial-use training chains; keep TTS disabled pending human audio-quality acceptance. | **Feasibility assessment complete — gated_optional**; Piper, Kokoro-82M and MeloTTS compared; OpenVoice V2 flagged as consent-sensitive. Exact model/voice rights and audio audition still required. No voice selected or bundled. |
| 2.13 | Supports Tasks 2.2–2.4 | Mobile transcript search, 50-word paging, inclusive range selection/correction, read-only source/timeline previews and explicit approval-gated cuts. Preserve timing/speaker/confidence, project revisions, undo/redo and JSON save/reopen. | **Offline CI accepted** — final regression run #46187014520, attempt 3, on `ad321751b29917f9df140449163d9ef4245d86e8` (446 Python, 84 Node, 0 failures; all D1 migrations passed). Hosted Worker/Android acceptance remains separate. |
| 2.14 | All Stage 2 IDs | Cross-feature reliability, schema, revision, atomicity, confirmation, source-preservation, asset-security, quotas and provider-gate audit. | **Offline CI accepted** — run #46254440374 (458 Python, 93 Node, 0 failures/skips; D1 migrations passed). Existing coverage was reused; final gaps added for asset-count limit, pre-upload rights-metadata validation and optional-provider fail-closed behaviour. |
| 2.15 | All Stage 2 IDs | Final full-suite verification, generated-media regression, D1 migration validation, capability/status reconciliation and Stage 2 closeout. | **Offline CI accepted** — run #46254440374; full Python/MLT suite, Node syntax/tests and all checked-in D1 migrations passed. Catalogue totals and handoff records reconciled. Hosted Worker/Android acceptance remains separate. |

## Existing functionality to preserve and reuse

- Basic timed text/title/caption overlays are rendered as transparent RGBA images by MLT.
- Basic text properties are represented in text clips and validated in the project model.
- `captions.import_subtitles` creates timed caption clips from supplied cues.
- `captions.add_word_timed` creates caption clips from supplied verified word timestamps; it does not transcribe audio.
- `text.update_clip` updates an existing caption/title clip without introducing a new operation.
- Studio already imports SRT/VTT, with a 1 MiB file cap and 500-cue cap, but direct text correction and sidecar export were missing.

## Task 2.1 — subtitle editing and sidecar round-trip

1. Extract parsing/serialization to a shared testable module.
2. Support BOM/newline normalization, cue identifiers, WebVTT headers/settings, multiline cue text and safe entity handling.
3. Keep the existing 1 MiB / 500-cue import limits; reject malformed, empty, overlapping or non-positive cues before applying edits.
4. Add an editor for a selected text/caption clip. Save via existing `text.update_clip` and the usual revision-checked manual edit path.
5. Export the selected text track as SRT or VTT. Sidecars preserve text/timing to millisecond precision, not font styling. Reject overlaps/rounding that cannot be safely re-imported.
6. Test import/export round-trips, cue limits, malformed files, overlap handling, UI IDs and existing renderer regressions.

**Non-goals:** no speech-to-text; no translation/TTS; no duplicate caption edit tool; no Worker deployment, live media upload or public Release.

**Completion evidence:** update this ledger and capability catalogue only after the relevant GitHub Actions run passes. Android/hosted acceptance is separate and must not be claimed without an authorized real test.


## Task 2.4 — measured silence review and approval-gated cuts

**Offline implementation and CI accepted on `video-editor-lab`.**

- Added read-only `transcript.review_silence`. It uses the existing FFmpeg/FFprobe audio analyser, with the requested minimum silence duration applied to the actual `silencedetect` filter.
- Review returns only measured silence intervals wholly between adjacent timed transcript words. Each candidate includes source and timeline bounds, measured duration, adjacent words, scan coverage, blockers and a `not_evaluated` semantic assessment. It never calls silence a filler word.
- Added `transcript.apply_silence_cut`, which requires explicit confirmation, a current project revision and a fresh measurement that still covers the exact requested interval.
- The cut uses one atomic split/ripple-delete transaction. Locked tracks, linked groups, keyframed clips, transitions, source-range errors and same-track overlaps block the cut. Source media and transcript words remain unchanged; undo/redo restore the edit as separate revisions.
- Added a Worker analysis-only job path. It returns measured candidates through D1 without rendering a new video. Worker confirmation rules now include transcript word cuts and silence cuts.
- Added mobile Studio controls to select a timed transcript, set scan/threshold/minimum values, inspect each candidate and approve cuts individually.

**GitHub Actions evidence:** run #46000233242 passed on commit `c8bb6b24835a188f689aaf111b84ba7aa9440039`: 314 Python tests, 69 Node tests, 0 Node failures and all checked-in D1 migrations passed. The real MLT integration test generated a video with a 500 ms silent section, reviewed and cut it, rendered the edited project, verified the shorter duration and decoded the expected post-cut 880 Hz audio segment. The original source file was byte-for-byte unchanged.

No Worker deployment, live private Release upload or Android usability test was performed. Multi-track A/V synchronisation and filler-word recognition remain outside this task.


## Task 2.5 — automatic speech-to-text feasibility

**Feasibility evidence complete; capability remains `gated_optional`.**

- Candidate: OpenAI Whisper and the C/C++ `whisper.cpp` implementation. Whisper code and model weights are MIT-licensed. `whisper.cpp` documents CPU-only inference and a tiny model footprint of about 75 MiB on disk and 273 MB memory.
- This repository is public. GitHub documents standard public Linux runners as free and unlimited, with 4 CPU cores, 16 GB RAM and 14 GB SSD for `ubuntu-24.04`. This is a plausible $0 processing route, not a proof of acceptable runtime for arbitrary user videos.
- Cloudflare Workers Free is not an inference host: its documented per-request CPU limit is 10 ms and memory is 128 MB. Heavy ASR must stay on the GitHub runner, not the Worker.
- The model can be downloaded and run locally on the runner, avoiding a paid transcription API. Media still passes through GitHub-hosted processing; workflow logs must never print source audio or transcript contents.
- **Decision:** do not enable automatic captions yet. No representative real-footage benchmark has established acceptable word error rate, timestamp drift, language/accent coverage, noisy-audio behavior or runtime under the existing 30-minute job limit. User-supplied timed transcripts remain supported.

Sources:
- [OpenAI Whisper README and model-size table](https://github.com/openai/whisper)
- [OpenAI Whisper MIT licence](https://github.com/openai/whisper/blob/main/LICENSE)
- [whisper.cpp CPU-only support and memory table](https://github.com/ggml-org/whisper.cpp)
- [GitHub-hosted runner specifications and public-repository pricing](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
- [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/)

## Task 2.10 — AI sticker feasibility

**Feasibility evidence complete; capability remains `gated_optional`.**

- Stability AI's Community License includes Stable Diffusion 3.5 and permits use by individuals/organisations below USD $1 million annual revenue, subject to the licence terms. This is a conditional model licence, not a free inference service.
- Cloudflare Workers Free has only 10 ms CPU per request and 128 MB memory, so it cannot host this generation workload.
- The public GitHub Actions runner is free but is a CPU-only 4-core/16-GB standard runner. CPU image generation has not been benchmarked against the editor's job timeout and there is no guaranteed free hosted GPU. An external API would introduce uncertain quotas or charges.
- **Decision:** keep AI sticker generation disabled. Continue with editable native graphics first. Reconsider only after a tested $0 compute route, model-specific commercial licence, privacy review, safety checks and acceptable generation latency are demonstrated.

Sources:
- [Stability AI model licensing and Community License terms](https://stability.ai/license)
- [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/)
- [GitHub-hosted runner specifications](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)

## Task 2.12 — TTS and dubbing feasibility

**Feasibility evidence complete; capability remains `gated_optional`.**

- Candidate: Piper is a local neural TTS engine. The current `piper1-gpl` engine is GPL-3.0-or-later; distribution would require a GPL compliance review.
- Piper does not grant one blanket licence for all voices. Each voice's `MODEL_CARD` and full fine-tuning chain must be checked. The project's licensing guide warns that common Lessac-derived voices inherit research-only/non-commercial restrictions; it separately lists voice models whose training chains permit commercial use.
- A specific public-domain or permissively licensed voice may be a future candidate, but no voice has been selected, benchmarked or approved for redistribution in this editor.
- Cloudflare Workers Free cannot run TTS inference within 10 ms CPU/128 MB. A GitHub Actions CPU runner could be tested, but runtime, language coverage, pronunciation, naturalness, timing alignment and voice-model download costs in bandwidth/storage have not been accepted.
- **Decision:** keep TTS/dubbing disabled. No voice cloning, external paid API, automatic translation or dubbing is enabled. Reconsider only after the exact engine and voice model chain are verified, commercial rights are clear, and rendered output passes human quality review.

Sources:
- [Piper engine and voice licensing guide](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md)
- [Piper commercial-use voice list and training-chain requirements](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md)
- [Piper engine repository and GPL-3.0-or-later licence](https://github.com/OHF-Voice/piper1-gpl)
- [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/)

## Task 2.6 — expanded text styling

**Status: Offline CI accepted.** GitHub Actions run [#166](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46063895597) passed on source commit `240026b7aa6ac89a853be5208cbf11d476564247`.

- The normal text renderer now routes advanced styles to the ASS/libass renderer; the recursive self-call has been removed.
- Bounded `shadow_blur` (0–10) is supported in the operation schema, project-model validation, Studio inspector and rendered overlay. The shadow is rendered on a separate ASS layer so the foreground glyph remains sharp.
- Transparent RGBA is created before ASS processing. Background rectangles are composited as a separate RGBA layer; FFmpeg `drawbox` uses `replace=1` so its semi-transparent fill writes both colour and alpha.
- Existing `text.update_clip` remains the single text-edit operation. No duplicate editing operation was introduced.
- The two stale test references to nonexistent `expanded-title-clip` were corrected to the fixture's `title-clip`.
- Verification evidence: **319 Python tests passed**, **71 Node/Studio/Worker tests passed**, and every checked-in D1 migration applied successfully to in-memory SQLite. The Python suite includes generated-frame rendering/decoding assertions for text routing, spacing, weight, background transparency and shadow blur.
- Task 2.6 is complete for the offline CI scope. Hosted/Android acceptance remains a separate later activity; no deployment was performed.


## Task 2.7 — text, caption and word-highlight animation

**Status: Offline CI accepted.** Source commit `6efb39b23a4c011428201ed1a9c0ec3c92bd2c11`; GitHub Actions [run #46078537336](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46078537336) completed successfully on `video-editor-lab`.

- Verification: **338 Python tests passed**, **73 Studio/Worker Node tests passed**, **0 Node tests skipped**, and all checked-in D1 migrations applied successfully to in-memory SQLite. The Python suite completed with no skipped tests.
- Text clips reuse the existing `animation.set_keyframe` operation for opacity, position, scale and rotation. Text opacity supports linear fades; position/scale/rotation support the renderer's validated easing set. Output scale/rotation dimensions are bounded to 8192 pixels.
- Studio provides text pulse and float loop presets, each compiling to three bounded cycles in the canonical clip-local keyframe model. It restricts text opacity interpolation to linear and exposes a load/save karaoke highlight-colour control.
- The existing `captions.add_word_timed` operation retains its sequential mode and adds an optional karaoke mode. Karaoke words are stored in one editable text clip with validated clip-local timings and rendered through the existing FFmpeg/libass path. No timings are inferred or fabricated.
- Text edits preserve word timing when the word count is unchanged. Splitting between words partitions timing data; splitting inside a word is rejected atomically. Save/reopen, undo/redo and stale-revision behaviour are tested.
- Generated-media tests decode frames for fade-in, fade-out, position/scale/rotation animation, three pulse-loop cycles, karaoke word transitions and clip-boundary disappearance. Unsupported legacy text transforms fall back to static text with a privacy-safe diagnostic; malformed or out-of-range timing is rejected before mutation.
- No new registered text-edit operation, Worker endpoint, D1 migration, runtime dependency, paid service or billing was introduced. Existing static text clips remain supported.
- This is offline CI acceptance only. Hosted Worker, live private-media and Android device acceptance have not been performed; no deployment was made.


## Task 2.8 — safe editable title templates

**Status: Offline CI accepted.** Implementation commit b5e58d793c5859b3d70e0bf7a6e5bc1eec187492; GitHub Actions [run #46122647203](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46122647203) passed on video-editor-lab.

- Added four original built-in templates: Clean Centre Title, Editorial Lower Third, Bold Section Title and Animated Rise Title.
- video-editor/title_templates.py holds version-1 data-only definitions and strict closed-schema validation. It rejects unknown/missing fields, unsupported schema versions, malformed or duplicate IDs/names, invalid styles/colours/ranges, non-finite values, unsupported animation properties/interpolations, duplicate keyframes and invalid duration mappings. Returned definitions are independent copies.
- Added read-only title_templates.list; extended the existing timeline.add_text_clip with an optional template_id. Template styles and duration-resolved animation keyframes are copied into ordinary editable text clips. The project does not retain a template dependency or template reference.
- Explicit text-style overrides take precedence over template defaults. Legacy timeline.add_text_clip calls without a template ID remain compatible. Track locking, revision checks, atomic rollback, save/reopen and undo/redo are preserved.
- Added mobile Studio selection for the four built-ins, an unlocked text-track selector, title wording and bounded duration controls. Insertions use the existing revision-checked text-clip operation; all further edits use the existing text inspector and text.update_clip.
- Added actual MLT integration coverage: generated a base video, rendered static and animated template clips, decoded output frames and checked title visibility, animation change and clip-boundary disappearance. The reopened project contains ordinary text clips without template IDs.
- CI evidence: 368 Python tests passed; 74 Studio/Worker Node tests passed; 0 Node failures; all checked-in D1 migrations passed. No new runtime dependencies or D1 migrations were added. One read-only registered operation was added, bringing the Stage 2 registry to 59 operations.
- Hosted Worker/live-media and Android device acceptance were not performed. No deployment, merge, release or change to main was made.



## Task 2.9 — editable stickers and graphics

**Status: Offline CI accepted.** Implementation commit `a5e38503344014f439407eb9e769353b31e43e27`; GitHub Actions [run #46162416518](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46162416518) passed on `video-editor-lab`.

- Added `video-editor/graphics.py` with closed-schema validation for rectangle, ellipse, arrow and frame graphics; normalized geometry, finite numeric values, bounded rotation/opacity/stroke, literal hex colours and arrow endpoints are checked.
- Extended the canonical project model with editable graphic clips on overlay tracks. Existing projects without graphics remain valid. Image assets preserve the original safe filename plus optional user-declared provenance and rights notes; these declarations are not legal verification.
- Registered `graphics.add_clip` and `graphics.update_clip`. Both use the existing revision-checked executor; graphics require unlocked overlay tracks. Invalid/locked edits do not mutate the saved project. Create/update undo and redo plus JSON save/reopen round-trip are tested.
- The renderer draws native graphics to transparent PNG using Python's standard library only, then composites them as timed overlays through the existing FFmpeg/MLT path. No Pillow or other runtime dependency was added.
- Image stickers reuse the authenticated existing private `/assets` import/relink lifecycle. Static PNG/JPEG/WebP are supported; signature, extension and MIME must agree. Header dimensions are bounded to 8192 pixels per side and 40 megapixels. GIF, APNG, animated WebP, SVG, HTML and script/vector markup are rejected. Existing 50 MiB per-file and 200 MiB project limits and upload rollback behaviour are retained.
- Studio now exposes mobile controls to add and update selected shapes, including type, position, size, rotation, fill, stroke, opacity and duration. Existing media import and image-to-overlay timeline workflow is reused for image stickers.
- Generated MLT output was decoded and checked before, during and after the graphic clip; the test also verifies position and partial opacity. The full suite passed: **410 Python tests**, **79 Node/Studio/Worker tests**, **0 Node failures**, and all checked-in D1 migrations. No new D1 migration, runtime dependency, paid service or billing was introduced.
- This is offline CI acceptance only. Hosted Worker/live private-media and Android/browser device acceptance were not performed. No deployment, merge, release or change to `main` was made.



## Task 2.13 — mobile transcript review (offline CI accepted)

**Implementation and verification commit:** `a85b5c5f5b4d9fe892de8b32a5d511495d5c6682`  
**GitHub Actions:** [run #46186889077](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46186889077) — success.

- Studio provides a mobile-oriented transcript review panel, exact phrase search, timeline match information and 50-word pages with previous/next navigation.
- Users can select inclusive word ranges and correct one replacement token per selected word. The new `transcript.update_words` operation preserves per-word start/end timestamps, speaker ID and confidence metadata; uses the current expected project revision; validates the full candidate before commit; and supports undo/redo.
- Corrected transcript records survive canonical project JSON serialization and reload. The save/reopen regression checks corrected text plus timing, speaker and confidence values.
- Cut review uses a read-only source/timeline proposal. A separate explicit confirmation is still required before the existing cut operation can mutate the selected clip. Unsupported mappings/clip configurations remain blocked.
- Search and preview are single-operation read-only analysis jobs; they do not invoke a video render. Correction uses the existing revision-checked manual edit route.
- Verification: **445 Python tests passed**, **84 Node/Studio/Worker tests passed**, **0 Node failures**, and all checked-in D1 migrations applied successfully to in-memory SQLite. No D1 migration or runtime dependency was added.
- Task 2.13 is accepted for offline CI scope. Hosted Worker/private-media integration and real Android-device acceptance remain unperformed; no deployment, merge or release occurred.


## Task 2.14 — cross-feature reliability and security audit (offline CI accepted, 2026-11-29)

**Verification:** [GitHub Actions run #46254440374](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46254440374) on commit `e034e3dc95a101837654ce8e4da4252d7b94bfae` — 458 Python tests, 93 Node/Studio/Worker tests, 0 failures, 0 skipped Node tests and all checked-in D1 migrations passed. The Python suite includes the repository's generated-media/MLT integration tests.

- Reused the existing 62-operation audit: unique registry and dispatcher references; closed schemas; required fields; nested type/null checks; numeric bounds; confirmation metadata; stale revision rejection without mutation for all 62 operations; failed-batch rollback; and revisioned undo/redo.
- Reused feature-level rollback, project JSON save/reopen and undo/redo tests for subtitles, transcripts/cuts, text styling/animation, title templates, bilingual tracks and graphics.
- Reused project-model storage-key checks rejecting URLs, absolute POSIX/Windows paths, traversal, backslashes, empty segments and ASCII control characters.
- Reused Worker checks for authenticated media/project routes, private-repository verification before signed delivery, image signatures/container structure/MIME/extension/dimensions, per-file/project byte quotas and upload rollback. Added a regression for the existing 100-asset project cap.
- Added provider fail-closed coverage: automatic captions, AI stickers and TTS/dubbing stay `gated_optional`; manual subtitle/transcript workflows and native graphics remain available. No provider/model operation is enabled.
- Fixed a validation-order defect: image provenance and rights-note decoding/length checks now happen before any private-storage request. Malformed encoding and over-limit metadata return HTTP 400 without upload or cleanup side effects.
- No duplicate operation, runtime dependency, D1 migration, paid service, billing requirement or secret was introduced.

**Review outcome: PASS WITH DEFERRED MINORS** for offline/code scope. No Critical or Important findings remain in the reviewed scope. Deferred production work: hosted Worker/private-media lifecycle acceptance and an explicit retention/deletion policy for private generated-media assets. A real Android-device acceptance test is also outstanding. This review was performed by the same ChatGPT session using the repository checklist, not by independent agents.


## Task 2.15 — final Stage 2 verification and closeout (offline CI accepted, 2026-11-29)

**Final verification:** [GitHub Actions run #46254440374](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/46254440374) on commit `e034e3dc95a101837654ce8e4da4252d7b94bfae`.

- Python: **458 passed**; the full `pytest tests -q` suite includes renderer and generated-media integration tests.
- Node: **93 passed, 0 failed, 0 skipped**. Both `node --check public/studio.js` and `node --check src/index.js` passed before the Node test suite.
- D1: all checked-in migrations applied successfully to an in-memory SQLite database.
- Existing feature regressions cover rendered captions, title templates, animated text/karaoke, native graphics, measured silence cuts, freeze frames and pitch-preserving audio speed, with decoded media assertions.
- Save/reopen, undo/redo, revision-conflict and private-asset persistence/recovery paths are covered by the existing feature suites.
- Capability audit reconciles **118** capability entries: 21 prototype-verified, 23 partially implemented, 1 under test, 43 planned and 30 gated optional. The working Stage 2 registry contains 62 unique operations.
- Tasks 2.5, 2.10 and 2.12 remain intentionally `gated_optional`; their feasibility research is complete, but optional AI providers are not enabled.
- Task 2.4's historic authorization conflict is resolved by the user's explicit authorization. Its implementation/integration run #46000233242 and final CI run #46000546362 are retained as separate evidence; no reimplementation was duplicated.
- Stage 2 is complete for the agreed **offline/code acceptance scope**. Hosted Worker/private-media end-to-end acceptance and a real Android-device acceptance test remain outstanding. No deployment, merge, release or Stage 3 implementation was performed.
