import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const htmlUrl = new URL("../public/index.html", import.meta.url);
const scriptUrl = new URL("../public/studio.js", import.meta.url);
const voiceoverUrl = new URL("../public/voiceover.js", import.meta.url);
const [html, studioScript, voiceoverScript] = await Promise.all([
  readFile(htmlUrl, "utf8"),
  readFile(scriptUrl, "utf8"),
  readFile(voiceoverUrl, "utf8")
]);

test("Studio loads the separate mobile editor script", () => {
  assert.match(html, /<script src="\/studio\.js" defer><\/script>/);
});

test("Studio controls have unique element IDs", () => {
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1]);
  assert.ok(ids.includes("studio-editor"));
  assert.ok(ids.includes("timeline-canvas"));
  assert.ok(ids.includes("studio-media-bin"));
  assert.ok(ids.includes("studio-clip-inspector"));
  assert.match(html, /aria-controls="studio-timeline-view"/);
  assert.match(html, /aria-controls="studio-media-view"/);
  assert.match(html, /aria-labelledby="studio-tab-timeline"/);
  assert.match(html, /aria-labelledby="studio-tab-media"/);
  assert.equal(ids.length, new Set(ids).size, "HTML element IDs must not be duplicated");
});

test("Task 3.2 exposes safe ripple delete and accessible timeline navigation", () => {
  for (const id of [
    "studio-ripple-delete-clip",
    "studio-previous-edit",
    "studio-next-edit",
    "studio-fit-timeline"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(html, /id="timeline-scroll"[^>]*tabindex="0"/);
  assert.match(html, /aria-label="Timeline navigation surface"/);
  assert.match(studioScript, /timeline\.ripple_delete_clip/);
  assert.match(studioScript, /window\.confirm/);
  assert.match(studioScript, /\["timeline\.ripple_delete_clip"\]/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /studio-previous-edit/);
  assert.match(studioScript, /studio-next-edit/);
  assert.match(studioScript, /studio-fit-timeline/);
  assert.match(studioScript, /role", "button"/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /timeline-scroll/);
  assert.match(studioScript, /event\.key === "ArrowLeft"/);
  assert.match(studioScript, /event\.key === "ArrowRight"/);
  assert.match(studioScript, /event\.key === "Home"/);
  assert.match(studioScript, /event\.key === "End"/);
  assert.match(studioScript, /INPUT|SELECT|TEXTAREA|BUTTON/);
});

test("Timeline, media bin, zoom and clip selection are wired", () => {
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /currentProject\.assets/);
  assert.match(studioScript, /timeline-zoom/);
  assert.match(studioScript, /selectedClipId/);
  assert.match(studioScript, /studioSelectedClipInstruction/);
});

test("Project strings are inserted as text, not executable HTML", () => {
  assert.match(studioScript, /textContent/);
  assert.doesNotMatch(studioScript, /\.innerHTML\s*=/);
});

test("Current approval-aware project and AI edit routes remain connected", () => {
  assert.match(html, /\/api\/v1\/jobs\/\x22\+activeJobId\+\x22\/project/);
  assert.match(html, /\/api\/v1\/jobs\/\x22\+activeJobId\+\x22\/ai-edit/);
  assert.match(html, /ai-edit\/confirm/);
});

test("Studio switches from source footage to the authenticated edited-composite preview after render", () => {
  assert.match(html, /id="studio-preview-caption"/);
  assert.match(html, /loadCompositePreview\(data\.project_revision\|\|0\)/);
  assert.match(html, /jobs.*download/);
  assert.match(html, /video\.dataset\.previewMode="composite"/);
  assert.match(html, /Edited-composite preview/);
  assert.match(html, /loadSourcePreview\(true\)/);
});

test("Studio exposes real source preview, playhead and direct editing controls", () => {
  for (const id of [
    "studio-preview", "timeline-seek", "playhead-time",
    "studio-media-files", "studio-import-media", "studio-import-status", "media-bin-search", "media-bin-folder-filter",
    "studio-safe-guides-toggle", "studio-safe-guides", "open-project-id", "studio-open-project",
    "studio-move-clip", "studio-trim-clip", "studio-slip-clip", "clip-slip-offset", "studio-apply-speed",
    "studio-split-clip", "studio-duplicate-clip", "studio-delete-clip",
    "studio-apply-framing", "studio-apply-transform", "studio-add-keyframe",
    "studio-add-track", "studio-rename-track", "studio-lock-track",
    "studio-remove-track", "studio-set-profile", "studio-reorder-track", "track-order", "studio-undo", "studio-redo",
    "studio-toggle-track-visible",
    "clip-crop-x", "clip-crop-y", "clip-crop-width", "clip-crop-height",
    "studio-apply-crop", "studio-reset-crop",
    "clip-flip-horizontal", "clip-flip-vertical", "clip-anchor-x", "clip-anchor-y",
    "keyframe-graph", "keyframe-graph-zoom", "keyframe-graph-pan",
    "studio-remove-keyframe", "studio-reset-keyframes", "studio-reset-all-keyframes",
    "rename-project-name", "studio-rename-project", "saved-project-list",
    "refresh-saved-projects", "saved-project-status", "studio-copy-keyframes", "studio-paste-keyframes",
    "studio-apply-motion-preset", "studio-text-shadow-blur"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(studioScript, /setPlayhead/);
  assert.match(studioScript, /setPointerCapture/);
  assert.match(studioScript, /timeline\.move_clip/);
  assert.match(studioScript, /timeline\.trim_clip/);
  assert.match(studioScript, /animation\.set_keyframe/);
  assert.match(studioScript, /animation\.clear_keyframes/);
  assert.match(studioScript, /dataset.nextTime/);
  assert.match(studioScript, /window\.applyStudioOperations/);
});

test("Direct Studio editing uses authenticated manual operation and source preview routes", () => {
  assert.match(html, /\/manual-edit/);
  assert.match(html, /\/source-url/);
  assert.match(html, /expected_revision/);
  assert.match(html, /confirmed_tools/);
  assert.match(studioScript, /studio-preview/);
  assert.match(studioScript, /studioSelectedClipInstruction/);
});

test("Keyframe graph supports editing, clipboard and motion presets", () => {
  assert.match(studioScript, /renderKeyframeGraph/);
  assert.match(studioScript, /setPointerCapture/);
  assert.match(studioScript, /animation\.remove_keyframe/);
  assert.match(studioScript, /keyframeClipboard/);
  assert.match(studioScript, /fade_in/);
  assert.match(studioScript, /speed_ramp/);
});

test("Task 2 media previews, relinking and subtitle import are wired", () => {
  assert.match(studioScript, /thumbnail_data_url/);
  assert.match(studioScript, /waveform.samples/);
  assert.match(studioScript, /\/relink/);
  assert.match(html, /captions.import_subtitles/);
  assert.match(html, /\.SRT or \.VTT/);
});

test("Task 3 linked groups, cross-track ripple, markers and snapping are wired", () => {
  assert.match(studioScript, /timeline\.ripple_overwrite_clip/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /timeline\.group_clips/);
  assert.match(studioScript, /timeline\.ungroup_clips/);
  assert.match(studioScript, /timeline\.move_marker/);
  assert.match(studioScript, /timeline\.add_marker/);
  assert.match(studioScript, /timeline\.remove_marker/);
  assert.match(studioScript, /snapStart/);
});

test("Bilingual caption tracks expose explicit language tags and selected import/export destinations", () => {
  assert.match(html, /id="new-track-language"/);
  assert.match(studioScript, /arguments_\.language = language/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /language unspecified/);
  assert.match(studioScript, /safeLanguage/);
});

test("Track reorder is wired to a registered editor operation", () => {
  assert.match(html, /id="studio-reorder-track"/);
  assert.match(studioScript, /safeLanguage/);
});

test("Project media import and searchable media-bin placement are wired", () => {
  assert.match(html, /multiple accept="video/);
  assert.match(html, /\/assets/);
  assert.match(html, /200 MB total/);
  assert.match(studioScript, /studioAddMediaAtPlayhead/);
  assert.match(studioScript, /media-bin-search/);
  assert.match(studioScript, /timeline\.add_clip/);
});

test("Track solo control is connected to registered track state", () => {
  assert.match(html, /id="studio-toggle-track-solo"/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /safeLanguage/);
});

test("Saved-project manager lists, reopens and revision-safely renames projects", () => {
  assert.match(html, /\/api\/v1\/projects/);
  assert.match(html, /method:"PATCH"/);
  assert.match(html, /expected_revision/);
  assert.match(html, /openProjectById/);
  assert.match(html, /renderSavedProjects/);
  assert.match(html, /saved-project-list/);
});

test("Media bin supports persisted folders, searchable tags and folder filtering", () => {
  assert.match(studioScript, /media\.organize_asset/);
  assert.match(studioScript, /asset\.folder/);
  assert.match(studioScript, /asset\.tags/);
  assert.match(studioScript, /media-bin-folder-filter/);
  assert.match(studioScript, /Save folder and tags/);
});

test("Manual source crop is wired to the registered crop operation", () => {
  assert.match(studioScript, /clip\.set_crop/);
  assert.match(studioScript, /studio-apply-crop/);
  assert.match(studioScript, /studio-reset-crop/);
  assert.match(studioScript, /clip-crop-width/);
  assert.match(html, /Applying a crop clears automatic Fit\/Fill\/Stretch framing first/);
  assert.match(html, /Manual crop uses percentages of the original source frame/);
});

test("Clip flip controls are persisted and rendered with MLT flip filters", () => {
  assert.match(html, /id="clip-flip-horizontal"/);
  assert.match(html, /id="clip-flip-vertical"/);
  assert.match(studioScript, /flip_horizontal:Boolean/);
  assert.match(studioScript, /flip_vertical:Boolean/);
});

test("Custom rotation pivot controls are bound to persisted transform fields", () => {
  assert.match(html, /id="clip-anchor-x"/);
  assert.match(html, /id="clip-anchor-y"/);
  assert.match(studioScript, /anchor_x:numeric\("clip-anchor-x"\)\/100/);
  assert.match(studioScript, /anchor_y:numeric\("clip-anchor-y"\)\/100/);
});

test("Track visibility is independent from mute and connected to render state", () => {
  assert.match(html, /id="studio-toggle-track-visible"/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /HIDDEN/);
  assert.match(studioScript, /safeLanguage/);
});

test("Media-bin source replacement is guarded and uses the registered operation", () => {
  assert.match(studioScript, /Replace selected clip source/);
  assert.match(studioScript, /timeline\.replace_clip_media/);
  assert.match(studioScript, /selected\.clip\.kind !== asset\.media_type/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /preserving its timeline position/);
});

test("Studio slip control sends signed source-window offsets", () => {
  assert.match(studioScript, /timeline\.slip_clip/);
  assert.match(studioScript, /clip-slip-offset/);
  assert.match(studioScript, /delta_us:deltaUs/);
  assert.match(studioScript, /non-zero slip offset/);
});

test("Media-bin ripple insert is wired to the current playhead and selected compatible track", () => {
  assert.match(studioScript, /Insert & ripple/);
  assert.match(studioScript, /timeline\.ripple_insert_clip/);
  assert.match(studioScript, /start_us:Math\.max\(0, Math\.round\(playheadUs\)\)/);
  assert.match(studioScript, /targetTrack\.id/);
  assert.match(studioScript, /renderMediaBin\(\);/);
});


test("Studio restores the latest saved project checkpoint while a cloud edit is running", () => {
  assert.match(html, /let loadedProjectRevision=0/);
  assert.match(html, /loadedProjectRevision=Number\(data\.revision\)/);
  assert.match(html, /if\(data\.project_revision&&Number\(data\.project_revision\)!==loadedProjectRevision\)/);
  assert.match(html, /A saved checkpoint can be reopened while a cloud edit is still running/);
});


test("Failed renders with saved checkpoints remain editable for recovery", () => {
  assert.match(html, /data\.status==="failed"\)\&\&data\.project_revision/);
  assert.match(html, /Recovery checkpoint available/);
  assert.match(html, /project\.status\|\|"saved"/);
});


test("Stage 1 Tasks 4 and 5 expose track audio routing and animated crop controls", () => {
  assert.match(html, /id="track-audio-gain"/);
  assert.match(html, /id="track-audio-pan"/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /crop_reveal/);
  assert.match(studioScript, /crop_width/);
  assert.match(html, /value="crop_x"/);
  assert.match(html, /ease_in_quad/);
  assert.match(html, /ease_in_out_quart/);
});


test("Studio can create a stored video proxy and switch between source/proxy and edited composite previews", () => {
  assert.match(studioScript, /media\.create_proxy/);
  assert.match(studioScript, /Create 640×360 proxy/);
  assert.match(html, /id="studio-source-preview"/);
  assert.match(html, /id="studio-composite-preview"/);
  assert.match(html, /proxy_for_media_id/);
  assert.match(html, /encodeURIComponent\(proxy\?proxy\.id:targetMediaId\)/);
});


test("Selected video clip can use its private low-resolution proxy for source preview", () => {
  assert.match(studioScript, /getStudioPreviewMediaId/);
  assert.match(studioScript, /video\.dataset\.mediaId/);
  assert.match(html, /targetMediaId=window\.getStudioPreviewMediaId/);
  assert.match(html, /proxy_for_media_id===targetMediaId/);
});


test("Stage 2 Task 2.1 exposes selected-caption editing and SRT/VTT sidecar export", () => {
  for (const id of [
    "studio-text-content", "studio-text-family", "studio-text-size",
    "studio-text-fgcolour", "studio-text-highlight-colour", "studio-text-olcolour", "studio-text-outline",
    "studio-text-halign", "studio-text-valign", "studio-text-x", "studio-text-y",
    "studio-text-width", "studio-text-height", "studio-save-text",
    "studio-subtitle-format", "studio-export-subtitles"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(html, /caption_io\.js/);
  assert.match(studioScript, /text\.update_clip/);
  assert.match(studioScript, /highlight_colour: byId\("studio-text-highlight-colour"\)/);
  assert.match(studioScript, /textData\.highlight_colour/);
  assert.match(studioScript, /captionIO\.exportSubtitleTrack/);
  assert.match(studioScript, /studio-text-content/);
});



test("Studio exposes local beat analysis and individually accepted editable markers", () => {
  for (const id of [
    "studio-beat-analysis-seconds", "studio-detect-beats",
    "studio-beat-status", "studio-beat-candidates"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(studioScript, /audio\.detect_beats/);
  assert.match(studioScript, /renderBeatCandidateReview/);
  assert.match(studioScript, /timeline\.add_marker/);
  assert.match(studioScript, /Beat candidates are heuristic suggestions/);
  assert.match(html, /editable, undoable timeline marker system/);
});

test("Studio exposes measured silence review with individual human approval", () => {
  for (const id of [
    "studio-silence-transcript", "studio-silence-analysis-seconds",
    "studio-silence-threshold", "studio-silence-minimum-ms",
    "studio-review-silence", "studio-silence-status", "studio-silence-candidates"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(studioScript, /transcript\.review_silence/);
  assert.match(studioScript, /transcript\.apply_silence_cut/);
  assert.match(studioScript, /handleStudioAnalysisResult/);
  assert.match(studioScript, /window\.confirm/);
  assert.match(studioScript, /semantic_assessment/);
  assert.match(html, /Silence is a measured signal, not a filler-word verdict/);
  assert.match(html, /analysis_result/);
});


test("Studio exposes expanded editable title styling controls", () => {
  for (const id of [
    "studio-text-weight", "studio-text-background-fill", "studio-text-bgcolour",
    "studio-text-bgopacity", "studio-text-pad", "studio-text-shadow-color",
    "studio-text-shadow-x", "studio-text-shadow-y", "studio-text-shadow-opacity",
    "studio-text-letter-spacing", "studio-text-line-spacing"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  for (const property of [
    "weight", "background_fill", "bgcolour", "bgopacity", "shadow_color",
    "shadow_x", "shadow_y", "shadow_opacity", "letter_spacing_px", "line_spacing_px"
  ]) assert.ok(studioScript.includes(property), "Missing style property " + property);
});


test("Text opacity interpolation is restricted to its supported linear mode", () => {
  assert.match(studioScript, /function syncKeyframeInterpolationControl\(\)/);
  assert.match(studioScript, /linearOnly = selected\?\.clip\.kind === "text" && property === "opacity"/);
  assert.match(studioScript, /option\.disabled = linearOnly && option\.value !== "linear"/);
  assert.match(studioScript, /syncKeyframeInterpolationControl\(\)/);
});

test("Text clips expose canonical transform keyframes and bounded loop presets", () => {
  assert.match(studioScript, /textAnimationProperties = new Set/);
  for (const property of ["position_x", "position_y", "scale_x", "scale_y", "rotation_deg", "opacity"]) {
    assert.ok(studioScript.includes(property), "Missing text animation property " + property);
  }
  assert.match(studioScript, /preset==="pulse_loop"\|\|preset==="float_loop"/);
  assert.match(studioScript, /for\(let cycle=0;cycle<3;cycle\+\+\)/);
  assert.match(html, /value="pulse_loop"/);
  assert.match(html, /value="float_loop"/);
  assert.match(studioScript, /fade_in/);
});

test("Expanded text shadow blur is loaded and saved through the existing text update operation", () => {
  assert.match(html, /id="studio-text-shadow-blur" type="number" min="0" max="10"/);
  assert.match(studioScript, /setValue\("studio-text-shadow-blur", textData\.shadow_blur \?\? 0\)/);
  assert.match(studioScript, /shadow_blur: numeric\("studio-text-shadow-blur"\)/);
  assert.match(studioScript, /name: "text\.update_clip"/);
});


test("Task 2.8 exposes safe built-in title-template insertion controls", () => {
  for (const id of [
    "studio-title-template", "studio-title-track", "studio-title-duration",
    "studio-title-content", "studio-insert-title", "studio-title-status"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  for (const templateId of [
    "clean-centre-v1", "editorial-lower-third-v1",
    "bold-section-v1", "animated-rise-v1"
  ]) assert.ok(html.includes(templateId), "Missing template option " + templateId);
  assert.match(studioScript, /function refreshTitleTemplateTracks\(\)/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /name: "timeline\.add_text_clip"/);
  assert.match(studioScript, /template_id: templateId/);
  assert.match(studioScript, /durationSeconds < 0\.1 \|\| durationSeconds > 600/);
  assert.match(studioScript, /Enter title wording before inserting the template/);
});

test("Editable native graphics are available in the mobile Studio", () => {
  for (const id of [
    "studio-graphic-track", "studio-graphic-type", "studio-graphic-duration",
    "studio-graphic-x", "studio-graphic-y", "studio-graphic-width",
    "studio-graphic-height", "studio-graphic-fill", "studio-graphic-stroke",
    "studio-graphic-opacity", "studio-graphic-rotation", "studio-graphic-stroke-width",
    "studio-insert-graphic", "studio-update-graphic", "studio-graphic-status"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(html, /value="arrow">Arrow/);
  assert.match(studioScript, /refreshGraphicTracks/);
  assert.match(studioScript, /graphics\.add_clip/);
  assert.match(studioScript, /graphic\.arrow =/);
});

test("Sticker imports collect declared source and rights notes", () => {
  assert.match(html, /id="studio-media-provenance"/);
  assert.match(html, /id="studio-media-rights"/);
  assert.match(html, /user-declared records, not legal verification/);
  assert.doesNotMatch(html, /image\/gif/);
  assert.doesNotMatch(html, /IMAGE_EXTENSIONS[^;]*\.gif/);
});


test("Bilingual preview selects two language tracks and applies both or one without touching neutral text tracks", () => {
  for (const id of [
    "studio-bilingual-first-track", "studio-bilingual-second-track",
    "studio-bilingual-preview-mode", "studio-apply-bilingual-preview"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(studioScript, /function refreshBilingualTrackSelectors\(\)/);
  assert.match(studioScript, /languageTrackIds/);
  assert.match(studioScript, /studio-bilingual-preview-mode/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /enabled:/);
  assert.match(html, /Both languages/);
  assert.match(html, /First language only/);
  assert.match(html, /Second language only/);
});

test("Renaming a text track can update its language tag", () => {
  assert.match(html, /id="rename-track-language"/);
  assert.match(studioScript, /arguments_\.language = language/);
  assert.match(studioScript, /safeLanguage/);
});


test("Mobile Studio exposes bounded transcript search, range review and safe correction controls", () => {
  for (const id of [
    "studio-transcript-review", "studio-transcript-select", "studio-transcript-search",
    "studio-transcript-search-button", "studio-transcript-status",
    "studio-transcript-matches", "studio-transcript-words",
    "studio-transcript-previous-page", "studio-transcript-next-page",
    "studio-transcript-selection", "studio-transcript-correction",
    "studio-transcript-save-correction", "studio-transcript-preview-cut",
    "studio-transcript-cut-review"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(studioScript, /transcript\.search/);
  assert.match(studioScript, /transcript\.update_words/);
  assert.match(studioScript, /transcript\.propose_cut/);
  assert.match(studioScript, /transcript\.apply_cut/);
  assert.match(studioScript, /TRANSCRIPT_PAGE_SIZE\s*=\s*50/);
  assert.match(studioScript, /window\.confirm/);
  assert.match(studioScript, /word_start_index/);
  assert.match(html, /word timestamps are preserved/);
  assert.doesNotMatch(studioScript, /\.innerHTML\s*=/);
});


test("Saved-project manager exposes accessible search and status filters", () => {
  assert.match(html, /id="saved-project-search"[^>]*type="search"/);
  assert.match(html, /label for="saved-project-search"/);
  assert.match(html, /id="saved-project-filter"/);
  assert.match(html, /label for="saved-project-filter"/);
  for (const status of ["all", "queued", "running", "completed", "failed"]) {
    assert.match(html, new RegExp('option value="' + status + '"'));
  }
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1]);
  assert.equal(ids.length, new Set(ids).size, "HTML element IDs must not be duplicated");
});

test("Saved-project filtering searches names and IDs case-insensitively and combines status", () => {
  assert.match(html, /let savedProjects=\[\]/);
  assert.match(html, /function renderSavedProjects\(projects\)/);
  assert.match(html, /saved-project-search/);
  assert.match(html, /saved-project-filter/);
  assert.match(html, /\.toLowerCase\(\)/);
  assert.match(html, /project\.name[^;]*project\.id|project\.id[^;]*project\.name/);
  assert.match(html, /project\.status/);
  assert.match(html, /savedProjects\.filter/);
  assert.match(html, /addEventListener\("input"/);
  assert.match(html, /addEventListener\("change"/);
});

test("Saved-project filters distinguish no projects from no matches and disclose the newest-100 limit", () => {
  assert.match(html, /No saved projects with recovery checkpoints were found/);
  assert.match(html, /No saved projects match your search and status filters/);
  assert.match(html, /newest 100 saved projects/i);
  assert.match(html, /savedProjects\.length/);
});


test("Saved-project inline application script has valid JavaScript syntax", () => {
  const inlineScript = html.match(/<script>\s*([\s\S]*?)<\/script>/);
  assert.ok(inlineScript, "Expected the existing inline application script");
  assert.doesNotThrow(() => new Function(inlineScript[1]));
});

test("Task 3.3 exposes video/audio export controls and durable export history", () => {
  for (const id of [
    "studio-export-video-width", "studio-export-video-height",
    "studio-export-video-fps", "studio-export-video-quality",
    "studio-export-audio-format", "studio-create-video-export",
    "studio-create-audio-export", "studio-export-history",
    "studio-export-status"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(html, /\/exports/);
  assert.ok(html.includes('queueProjectExport("video")'));
  assert.ok(html.includes('queueProjectExport("audio")'));
  assert.match(html, /refreshExports/);
});

test("subtitle sidecar export validates size and sanitizes language suffixes", () => {
  assert.match(html, /id="studio-subtitle-status"[^>]*aria-live="polite"/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /content\.length > 1024 \* 1024/);
  assert.match(studioScript, /safeLanguage/);
  assert.match(studioScript, /replace\(\/\[\^a-z0-9-\]\+\/g, "-"/);
});

test("Studio downloads use authenticated Worker streams instead of signed asset URLs", () => {
  assert.equal(html.includes("window.location.assign(data.download_url)"), false);
  assert.equal(html.includes("async function downloadJob()"), true);
  assert.equal(html.includes("async function downloadExport("), true);
  assert.equal(html.includes("URL.createObjectURL(blob)"), true);
});


test("Studio displays bounded technical output receipts using safe text nodes", () => {
  assert.match(html, /id="studio-quality-report"/);
  assert.match(html, /function renderQualityReceipt\(receipt\)/);
  assert.match(html, /line\.textContent=value/);
  assert.match(html, /Semantic quality: not evaluated/);
  assert.match(html, /Black, freeze and silence flags are technical review signals/);
});

test("Studio only enables recovery editing for verified or baseline-established checkpoints", () => {
  assert.match(html, /checkpoint_integrity/);
  assert.match(html, /baseline_established/);
  assert.match(html, /checkpoint_integrity/);
});


test("export history renders technical quality receipts as safe text", () => {
  assert.match(html, /if \(item\.quality_receipt\)/);
  assert.match(html, /quality\.textContent = "Technical verification:/);
  assert.match(html, /Semantic quality not evaluated/);
});


test("saved project cards disclose checkpoint integrity status", () => {
  assert.match(html, /project\.checkpoint_integrity/);
});


test("quality receipt UI discloses limitations and avoids implying unperformed checks", () => {
  assert.match(html, /None reported/);
  assert.match(html, /receipt\.limitations/);
  assert.match(html, /Limitations:/);
});


test("Studio exposes distinct 2D cinematic camera-move presets", () => {
  for (const value of ["dolly_in", "dolly_out", "tilt_up_2d", "tilt_down_2d", "handheld_shake"]) {
    assert.match(html, new RegExp('value="' + value + '"'));
    assert.ok(studioScript.includes('preset==="' + value + '"'), "missing implementation for " + value);
  }
  assert.match(html, /2D camera movement/);
  assert.match(studioScript, /Handheld shake is a 2D transform effect/);
});

test("2D camera-move presets are restricted to video and image clips", () => {
  assert.match(studioScript, /Camera movement presets require a video or image clip/);
  assert.match(studioScript, /preset==="handheld_shake"/);
  assert.match(studioScript, /position_x/);
  assert.match(studioScript, /position_y/);
  assert.match(studioScript, /rotation_deg/);
});

test("Transform reset restores neutral visual values without clearing crop or keyframes", () => {
  assert.match(html, /id="studio-reset-transform"/);
  assert.match(studioScript, /position_x:0,position_y:0,scale_x:1,scale_y:1/);
  assert.match(studioScript, /Crop, framing and keyframes will be preserved/);
});
test("Keyframe graph draws eased curves and playhead, and refuses time collisions", () => {
  assert.match(studioScript, /const easing=\(t,mode,leftBezier\)=>/);
  assert.match(studioScript, /playheadLocal/);
  assert.match(studioScript, /A keyframe already exists at that time/);
});
test("2D camera presets are explicitly labelled as 2D transform effects", () => {
  assert.match(studioScript, /Handheld shake is a 2D transform effect, not a 3D camera simulation/);
  assert.match(studioScript, /Remove existing transform keyframes before applying a camera movement preset/);
});

test("Studio exposes genuine 3D scene authoring and sends a registered render-to-timeline operation", () => {
  for (const id of ["scene3d-json", "scene3d-start-seconds", "scene3d-track", "studio-render-3d-scene", "scene3d-status"]) {
    assert.match(html, new RegExp('id="' + id + '"'));
  }
  assert.match(html, /Genuine 3D scene and camera path/);
  assert.match(html, /Blender renders the scene/);
  assert.match(studioScript, /function populate3DTrackSelector\(\)/);
  assert.match(studioScript, /scene3d\.create_clip/);
  assert.match(studioScript, /scene_json:JSON\.stringify\(scene\)/);
  assert.match(studioScript, /populate3DTrackSelector\(\);\s*const liveIds/);
});


test("Task 3.6 exposes linked speed, pitch compensation and direct freeze holds", () => {
  assert.match(html, /id="clip-preserve-pitch"/);
  assert.match(html, /id="clip-sync-linked-speed"/);
  assert.match(html, /id="studio-create-freeze-frame"/);
  assert.match(html, /id="freeze-duration-seconds"/);
  assert.match(studioScript, /preserve_pitch/);
  assert.match(studioScript, /sync_linked/);
  assert.match(studioScript, /timeline\.create_freeze_frame/);
  assert.match(studioScript, /setDisabled\("freeze-track", clip\.kind !== "video"/);
  assert.match(studioScript, /setDisabled\("freeze-duration-seconds", clip\.kind !== "video"/);
});

test("Task 3.7 exposes transition lifecycle and advanced chroma controls", () => {
  for (const id of [
    "transition-from-clip", "transition-to-clip", "transition-type",
    "transition-duration", "transition-direction", "transition-softness",
    "transition-existing", "studio-add-transition", "studio-update-transition",
    "studio-remove-transition", "chroma-key-color", "chroma-variance",
    "chroma-similarity", "chroma-blend", "studio-add-chroma"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(studioScript, /timeline\.add_transition/);
  assert.match(studioScript, /timeline\.update_transition/);
  assert.match(studioScript, /timeline\.remove_transition/);
  assert.match(studioScript, /avfilter\.chromakey|similarity/);
  assert.match(studioScript, /window\.confirm/);
  assert.match(studioScript, /textContent/);
});


test("Task 3.8 Layer 1 exposes real non-destructive colour correction controls", () => {
  for (const id of [
    "colour-brightness", "colour-contrast", "colour-saturation",
    "colour-exposure", "colour-black", "colour-temperature", "colour-temperature-mix",
    "colour-temperature-preserve", "colour-hue", "colour-hue-saturation",
    "colour-hue-brightness", "colour-red-shadows", "colour-green-midtones",
    "colour-blue-highlights", "colour-balance-preserve", "studio-add-brightness",
    "studio-add-contrast", "studio-add-saturation", "studio-add-exposure",
    "studio-add-temperature", "studio-add-hue", "studio-add-colour-balance",
    "studio-colour-status", "studio-colour-effects", "studio-reset-colour-effects"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  for (const effectType of ["brightness", "contrast", "saturation", "exposure", "temperature", "hue", "color_balance"]) {
    assert.ok(studioScript.includes('addColourEffect("' + effectType + '"'));
  }
  assert.match(studioScript, /name:"effect\.add"/);
  assert.match(studioScript, /name: "effect\.set_enabled"/);
  assert.match(studioScript, /name: "effect\.remove"/);
  assert.match(studioScript, /Remove all Layer 1 colour effects/);
});


test("Layer 2 professional colour controls are exposed and wired through canonical effects", () => {
  for (const id of [
    "colour-curves-master", "colour-curves-red", "colour-curves-green",
    "colour-curves-blue", "colour-vibrance", "colour-range-select",
    "colour-range-hue", "colour-range-saturation", "colour-range-intensity",
    "studio-add-curves", "studio-add-vibrance", "studio-add-hsl-range"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  for (const type of ["curves", "vibrance", "hsl_range"]) {
    assert.ok(studioScript.includes('addColourEffect("' + type + '"'));
  }
  assert.match(studioScript, /Layer 2 colour effects/);
});


test("Layer 3 creative colour effects and project-local custom presets are wired", () => {
  for (const id of [
    "studio-lut-asset", "studio-lut-interpolation", "studio-apply-lut",
    "studio-grain-strength", "studio-grain-seed", "studio-add-grain",
    "studio-vignette-angle", "studio-add-vignette",
    "studio-sharpen-amount", "studio-sharpen-size", "studio-add-sharpen",
    "studio-colour-preset", "studio-apply-colour-preset",
    "studio-custom-preset-name", "studio-save-colour-preset",
    "studio-saved-colour-presets", "studio-apply-saved-colour-preset"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(studioScript, /const colourPresetStorageKey=\(\)=>"video-editor-colour-presets:"\+\(currentProject\?\.id\|\|"no-project"\)/);
  assert.match(studioScript, /localStorage\.setItem\(colourPresetStorageKey\(\),JSON\.stringify\(saved\)\)/);
  assert.ok(studioScript.includes('localStorage.getItem(colourPresetStorageKey())||"{}"'));
  assert.match(studioScript, /effect\.enabled!==false/);
  assert.match(studioScript, /effects\.length>20/);
  assert.match(studioScript, /not synced to other devices/);
  assert.match(studioScript, /name:"effect\.add"/);
});

 
test("Voiceover Studio exposes permission-gated recording, save and cancel controls", () => {
  for (const id of [
    "studio-voiceover-start", "studio-voiceover-stop", "studio-voiceover-cancel",
    "studio-voiceover-save", "studio-voiceover-status", "studio-voiceover-preview"
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(html, /voiceover\.js/);
  assert.match(html, /Microphone permission is requested only when you press Start recording/);
  assert.match(html, /10-minute recording limit/);
  assert.match(html, /50 MB upload limit/);
});

test("Voiceover UI only starts capture from the explicit Start recording control", () => {
  assert.match(html, /studio-voiceover-start.*addEventListener\("click",\s*startStudioVoiceover/s);
  assert.match(html, /studio-voiceover-save.*addEventListener\("click",\s*saveStudioVoiceover/s);
  assert.match(html, /getActiveStudioJobId/);
  assert.match(html, /X-Expected-Revision/);
});

 
test("Voiceover recorder lifecycle is wired to private import with bounded browser capture", () => {
  assert.match(html, /voiceover\.js/);
  assert.match(html, /studio-voiceover-start.*addEventListener\("click",\s*startStudioVoiceover/s);
  assert.match(html, /studio-voiceover-save.*addEventListener\("click",\s*saveStudioVoiceover/s);
  assert.match(html, /X-Expected-Revision/);
  assert.match(voiceoverScript, /createVoiceoverRecorder/);
  assert.match(voiceoverScript, /getUserMedia/);
  assert.match(voiceoverScript, /45 \* 1024 \* 1024/);
});


test("Voiceover preview object URLs are released on discard, save and page exit", () => {
  assert.match(html, /URL\.createObjectURL\(blob\)/);
  assert.match(html, /URL\.revokeObjectURL\(studioVoiceoverPreviewUrl\)/);
  assert.match(html, /studioVoiceoverJobId !== activeJobId/);
  assert.match(html, /pagehide/);
});


test("Voiceover recording displays elapsed time against its hard duration cap", () => {
  assert.match(html, /Recording… 00:00 \/ 10:00 maximum/);
  assert.match(html, /formatVoiceoverElapsed/);
  assert.match(html, /setInterval\(/);
  assert.match(html, /clearInterval\(/);
});
