const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
const MAX_CUBE_LUT_BYTES = 16 * 1024 * 1024;
const MAX_PROJECT_MEDIA_BYTES = 200 * 1024 * 1024;
const ALLOWED_EXTENSIONS = new Set([".mp4", ".mov", ".m4v", ".webm", ".mkv"]);

function json(data, status = 200, headers = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers }
  });
}

function cleanText(value, max = 1500) {
  return String(value ?? "").trim().slice(0, max);
}

function safeFilename(value) {
  const name = String(value || "video.mp4").split(/[\/]/).pop().replace(/[^\w.-]+/g, "_").slice(0, 100);
  return name || "video.mp4";
}

function fileExtension(name) {
  const match = String(name).toLowerCase().match(/\.[a-z0-9]{2,5}$/);
  return match ? match[0] : "";
}


function inspectCubeLut(input) {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  if (bytes.length < 1 || bytes.length > MAX_CUBE_LUT_BYTES) throw new Error("LUT file must be between 1 byte and 16 MiB.");
  if (bytes.includes(0)) throw new Error("LUT file cannot contain NUL bytes.");
  if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
    throw new Error("UTF-8 byte-order marks are not supported.");
  }
  let source;
  try { source = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes); }
  catch (_) { throw new Error("LUT file must contain valid UTF-8 text."); }
  const numberPattern = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
  const parseTriple = (parts, lineNo, label) => {
    if (parts.length !== 3 || parts.some(part => !numberPattern.test(part))) {
      throw new Error("Line " + lineNo + ": " + label + " must contain exactly three decimal numbers.");
    }
    const values = parts.map(Number);
    if (values.some(value => !Number.isFinite(value) || value < -16 || value > 16)) {
      throw new Error("Line " + lineNo + ": " + label + " values must be finite and between -16 and 16.");
    }
    return values;
  };
  let size = null, title = null, domainMin = null, domainMax = null;
  let entries = 0, dataStarted = false;
  for (const [index, rawLine] of source.split(/\r\n|\n|\r/).entries()) {
    const lineNo = index + 1;
    if (new TextEncoder().encode(rawLine).length > 512) throw new Error("Line " + lineNo + ": line exceeds 512 bytes.");
    const line = rawLine.split("#", 1)[0].trim();
    if (!line) continue;
    const parts = line.split(/\s+/);
    const directive = parts[0];
    if (directive === "TITLE") {
      if (dataStarted || title !== null) throw new Error("Line " + lineNo + ": TITLE is misplaced or duplicated.");
      const match = line.match(/^TITLE\s+"([^"\r\n]{1,128})"$/);
      if (!match) throw new Error("Line " + lineNo + ": TITLE must be one quoted string of at most 128 characters.");
      title = match[1];
      continue;
    }
    if (directive === "LUT_3D_SIZE") {
      if (dataStarted || size !== null || parts.length !== 2 || !/^\d+$/.test(parts[1])) {
        throw new Error("Line " + lineNo + ": LUT_3D_SIZE is invalid, misplaced or duplicated.");
      }
      size = Number(parts[1]);
      if (!Number.isInteger(size) || size < 2 || size > 65) throw new Error("Line " + lineNo + ": LUT_3D_SIZE must be between 2 and 65.");
      continue;
    }
    if (directive === "DOMAIN_MIN" || directive === "DOMAIN_MAX") {
      if (dataStarted || size === null) throw new Error("Line " + lineNo + ": domain headers must follow LUT_3D_SIZE and precede data.");
      if (directive === "DOMAIN_MIN") {
        if (domainMin !== null) throw new Error("Line " + lineNo + ": DOMAIN_MIN is duplicated.");
        domainMin = parseTriple(parts.slice(1), lineNo, directive);
      } else {
        if (domainMax !== null) throw new Error("Line " + lineNo + ": DOMAIN_MAX is duplicated.");
        domainMax = parseTriple(parts.slice(1), lineNo, directive);
      }
      continue;
    }
    if (directive.startsWith("LUT_") || directive.startsWith("DOMAIN_")) {
      throw new Error("Line " + lineNo + ": unsupported LUT directive " + directive + ".");
    }
    if (size === null) throw new Error("Line " + lineNo + ": LUT_3D_SIZE must appear before LUT data.");
    dataStarted = true;
    if (entries >= size ** 3) throw new Error("LUT contains more RGB entries than declared.");
    parseTriple(parts, lineNo, "RGB entry");
    entries++;
  }
  if (size === null) throw new Error("LUT_3D_SIZE header is required.");
  if (entries !== size ** 3) throw new Error("LUT must contain exactly " + (size ** 3) + " RGB entries; found " + entries + ".");
  const minimum = domainMin || [0, 0, 0], maximum = domainMax || [1, 1, 1];
  if (maximum.some((value, index) => value <= minimum[index])) throw new Error("Each DOMAIN_MAX component must be greater than DOMAIN_MIN.");
  return { size, title, entry_count: entries, domain_min: minimum, domain_max: maximum };
}

async function readBoundedBody(stream, maximumBytes) {
  if (!stream) throw new Error("The uploaded file body is missing.");
  const reader = stream.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maximumBytes) {
        await reader.cancel("Upload exceeds its size limit.");
        throw new Error("LUT file exceeds the 16 MiB limit.");
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const result = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) { result.set(chunk, offset); offset += chunk.byteLength; }
  return result;
}

function slug(value) {
  return String(value || "custom-style").toLowerCase().replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "").slice(0, 54) || "custom-style";
}

function equalSecret(provided, expected) {
  if (!provided || !expected || provided.length !== expected.length) return false;
  let diff = 0;
  for (let i = 0; i < expected.length; i++) diff |= provided.charCodeAt(i) ^ expected.charCodeAt(i);
  return diff === 0;
}

function authorized(request, env) {
  const header = request.headers.get("authorization") || "";
  const supplied = header.startsWith("Bearer ") ? header.slice(7) : "";
  return equalSecret(supplied, env.APP_API_TOKEN || "");
}

function callbackAuthorized(request, env) {
  return equalSecret(request.headers.get("x-callback-secret") || "", env.CALLBACK_SECRET || "");
}

async function sha256Hex(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}

function validateQualityReceipt(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    throw new Error("Quality receipt must be an object.");
  }
  const allowed = new Set([
    "media_type", "technical_status", "file_size_bytes", "sha256", "duration_seconds",
    "video", "audio", "audio_stream_count", "analysis_coverage_seconds",
    "black_intervals", "freeze_intervals", "silence_intervals", "review_flags",
    "semantic_visual_assessment", "semantic_audio_assessment", "limitations"
  ]);
  if (Object.keys(input).some(key => !allowed.has(key))) throw new Error("Quality receipt contains unsupported fields.");
  if (!["video", "audio"].includes(input.media_type) || input.technical_status !== "passed") {
    throw new Error("Quality receipt must describe a passed video or audio output.");
  }
  if (!Number.isInteger(input.file_size_bytes) || input.file_size_bytes < 1 || input.file_size_bytes > 300 * 1024 * 1024) {
    throw new Error("Quality receipt file size is invalid.");
  }
  if (typeof input.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(input.sha256)) {
    throw new Error("Quality receipt checksum is invalid.");
  }
  if (typeof input.duration_seconds !== "number" || !Number.isFinite(input.duration_seconds) ||
      input.duration_seconds <= 0 || input.duration_seconds > 1800) {
    throw new Error("Quality receipt duration is invalid.");
  }
  if (typeof input.analysis_coverage_seconds !== "number" ||
      !Number.isFinite(input.analysis_coverage_seconds) ||
      input.analysis_coverage_seconds < 0 || input.analysis_coverage_seconds > input.duration_seconds) {
    throw new Error("Quality receipt analysis coverage is invalid.");
  }
  if (!Array.isArray(input.review_flags) || input.review_flags.length > 3 ||
      input.review_flags.some(flag => !["black_intervals_detected", "freeze_intervals_detected", "silence_intervals_detected"].includes(flag))) {
    throw new Error("Quality receipt review flags are invalid.");
  }
  for (const key of ["black_intervals", "freeze_intervals", "silence_intervals"]) {
    const intervals = input[key] ?? [];
    if (!Array.isArray(intervals) || intervals.length > 100 || intervals.some(item =>
      !item || typeof item !== "object" || Array.isArray(item) ||
      Object.keys(item).some(key => !["start_seconds", "end_seconds"].includes(key)) ||
      typeof item.start_seconds !== "number" || !Number.isFinite(item.start_seconds) ||
      typeof item.end_seconds !== "number" || !Number.isFinite(item.end_seconds) ||
      item.start_seconds < 0 || item.end_seconds < item.start_seconds ||
      item.end_seconds > input.duration_seconds + 0.01
    )) throw new Error("Quality receipt intervals are invalid.");
  }
  if (input.semantic_visual_assessment !== "not_evaluated" ||
      input.semantic_audio_assessment !== "not_evaluated") {
    throw new Error("Quality receipt must disclose that semantic quality was not evaluated.");
  }
  if (input.media_type === "video") {
    if (input.audio !== undefined) throw new Error("Video quality receipt cannot contain standalone audio metadata.");
    if (input.audio_stream_count !== undefined &&
        (!Number.isInteger(input.audio_stream_count) || input.audio_stream_count < 0 || input.audio_stream_count > 8)) {
      throw new Error("Video quality receipt audio-stream count is invalid.");
    }
    const video = input.video;
    if (!video || typeof video !== "object" || Array.isArray(video) ||
        Object.keys(video).some(key => !["codec", "width", "height", "frame_rate"].includes(key)) ||
        typeof video.codec !== "string" || video.codec.length > 32 ||
        !Number.isInteger(video.width) || !Number.isInteger(video.height) ||
        video.width < 1 || video.height < 1 || video.width > 7680 || video.height > 7680) {
      throw new Error("Video quality receipt metadata is invalid.");
    }
    if (video.frame_rate !== undefined && video.frame_rate !== null) {
      if (typeof video.frame_rate !== "string" || !/^\d{1,6}\/\d{1,6}$/.test(video.frame_rate)) {
        throw new Error("Video quality receipt frame rate is invalid.");
      }
      const [numerator, denominator] = video.frame_rate.split("/").map(Number);
      if (numerator < 1 || denominator < 1 || numerator / denominator > 240) {
        throw new Error("Video quality receipt frame rate is invalid.");
      }
    }
  } else {
    if (input.video !== undefined || input.audio_stream_count !== undefined) {
      throw new Error("Audio quality receipt cannot contain video-stream metadata.");
    }
    const audio = input.audio;
    if (!audio || typeof audio !== "object" || Array.isArray(audio) ||
        Object.keys(audio).some(key => !["codec", "sample_rate", "channels"].includes(key)) ||
        typeof audio.codec !== "string" || audio.codec.length > 32 ||
        !Number.isInteger(audio.sample_rate) || audio.sample_rate < 8000 ||
        audio.sample_rate > 384000 || !Number.isInteger(audio.channels) ||
        audio.channels < 1 || audio.channels > 32) {
      throw new Error("Audio quality receipt metadata is invalid.");
    }
  }
  const receipt = JSON.parse(JSON.stringify(input));
  if (receipt.limitations !== undefined) {
    if (!Array.isArray(receipt.limitations) || receipt.limitations.length > 8 ||
        receipt.limitations.some(item => typeof item !== "string" || item.length > 300)) {
      throw new Error("Quality receipt limitations are invalid.");
    }
  }
  return receipt;
}

function validateSkill(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) throw new Error("Skill must be a JSON object.");
  const id = String(input.id || "");
  if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(id)) throw new Error("Skill ID must contain lowercase letters, numbers and hyphens.");
  const settings = input.default_settings || {};
  const aspect = String(settings.aspect || "9:16");
  if (!["9:16", "1:1", "16:9"].includes(aspect)) throw new Error("Unsupported aspect ratio.");
  const width = Number(settings.width ?? (aspect === "16:9" ? 1280 : 720));
  const height = Number(settings.height ?? (aspect === "16:9" || aspect === "1:1" ? 720 : 1280));
  const speed = Number(settings.speed ?? 1);
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 144 || height < 144 || width > 1920 || height > 1920) {
    throw new Error("Skill dimensions must be whole numbers from 144 to 1920.");
  }
  if (!Number.isFinite(speed) || speed < 0.25 || speed > 4) throw new Error("Skill speed must be between 0.25x and 4x.");
  const operations = Array.isArray(input.operations) ? input.operations : ["trim", "speed", "reframe"];
  if (operations.some(x => !["trim", "speed", "reframe"].includes(x))) throw new Error("Skill contains an unsupported operation.");
  return {
    id,
    version: 1,
    name: cleanText(input.name || id, 80),
    description: cleanText(input.description || "", 300),
    default_settings: { aspect, width, height, speed },
    operations
  };
}

async function githubRequest(env, path, options = {}) {
  const response = await fetch("https://api.github.com" + path, {
    ...options,
    headers: {
      authorization: "Bearer " + env.GITHUB_TOKEN,
      accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "independent-video-editor",
      ...(options.headers || {})
    }
  });
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 700);
    throw new Error("GitHub API returned " + response.status + ": " + detail);
  }
  if (response.status === 204) return {};
  return response.json();
}

async function requirePrivateStorageRepository(env) {
  const metadata = await githubRequest(
    env, "/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO
  );
  if (!metadata || metadata.private !== true) {
    throw new Error(
      "Generated media storage must be a private GitHub repository. " +
      "The configured repository is public or its visibility could not be verified."
    );
  }
}

async function createInputRelease(env, jobId) {
  await requirePrivateStorageRepository(env);
  const tag = "ve-input-" + jobId;
  const release = await githubRequest(env, "/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO + "/releases", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      tag_name: tag,
      target_commitish: env.GITHUB_REF || "mlt-integration",
      name: "Private editor job " + jobId,
      body: "Temporary private input for the Independent Video Editor. Managed by the editor service.",
      draft: true,
      prerelease: true
    })
  });
  return { id: release.id, tag, uploadUrl: release.upload_url };
}

async function uploadReleaseAsset(env, release, filename, body, contentType, contentLength) {
  await requirePrivateStorageRepository(env);
  const endpoint = "https://uploads.github.com/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO +
    "/releases/" + release.id + "/assets?name=" + encodeURIComponent(filename);
  // FixedLengthStream preserves the exact Content-Length while streaming the
  // user's video through the Worker without buffering the entire upload.
  const fixed = new FixedLengthStream(contentLength);
  const pipePromise = body.pipeTo(fixed.writable);
  const responsePromise = fetch(endpoint, {
    method: "POST",
    headers: {
      authorization: "Bearer " + env.GITHUB_TOKEN,
      accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "content-type": contentType || "application/octet-stream",
      "user-agent": "independent-video-editor"
    },
    body: fixed.readable,
    redirect: "manual"
  });
  const [response] = await Promise.all([responsePromise, pipePromise]);
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 700);
    throw new Error("GitHub asset upload returned " + response.status + ": " + detail);
  }
  return response.json();
}

async function deleteRelease(env, releaseId, tag) {
  try {
    await githubRequest(env, "/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO + "/releases/" + releaseId, { method: "DELETE" });
  } catch (_) {}
  if (tag) {
    try {
      await githubRequest(env, "/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO + "/git/refs/tags/" + encodeURIComponent(tag), { method: "DELETE" });
    } catch (_) {}
  }
}

async function dispatchRender(env, jobId) {
  const path = "/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO +
    "/actions/workflows/" + encodeURIComponent(env.GITHUB_WORKFLOW || "video-editor-render.yml") + "/dispatches";
  await githubRequest(env, path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      ref: env.GITHUB_REF || "mlt-integration",
      inputs: { job_id: jobId }
    })
  });
}


function validateExportRequest(body) {
  if (!body || typeof body !== "object" || Array.isArray(body) ||
      Object.keys(body).some(key => !["request_id", "export_type", "settings"].includes(key))) {
    return { error: "Export request contains unsupported fields." };
  }
  const requestId = String(body.request_id || "");
  if (!/^[a-f0-9]{32}$/.test(requestId)) return { error: "A 32-character hexadecimal request_id is required." };
  const exportType = body.export_type;
  if (!["video", "audio"].includes(exportType)) return { error: "Choose video or audio export." };
  const settings = body.settings === undefined ? {} : body.settings;
  if (!settings || typeof settings !== "object" || Array.isArray(settings)) {
    return { error: "Export settings must be an object." };
  }
  if (exportType === "video") {
    const allowed = new Set(["width", "height", "fps_numerator", "fps_denominator", "quality"]);
    if (Object.keys(settings).some(key => !allowed.has(key))) return { error: "Video export settings contain unsupported fields." };
    const clean = {};
    if (("width" in settings) !== ("height" in settings)) return { error: "Video export width and height must be supplied together." };
    if ("width" in settings) {
      const { width, height } = settings;
      if (!Number.isInteger(width) || !Number.isInteger(height) || width < 144 || height < 144 ||
          width > 1920 || height > 1920 || width % 2 || height % 2) {
        return { error: "Video export dimensions must be even whole numbers from 144 to 1920." };
      }
      clean.width = width;
      clean.height = height;
    }
    if (("fps_numerator" in settings) !== ("fps_denominator" in settings)) {
      return { error: "Video export frame rate needs both numerator and denominator." };
    }
    if ("fps_numerator" in settings) {
      const rate = settings.fps_numerator + "/" + settings.fps_denominator;
      if (!["24/1", "25/1", "30/1", "50/1", "60/1", "30000/1001", "60000/1001"].includes(rate)) {
        return { error: "Choose 24, 25, 30, 50, 60, 29.97 or 59.94 fps." };
      }
      clean.fps_numerator = settings.fps_numerator;
      clean.fps_denominator = settings.fps_denominator;
    }
    const quality = settings.quality || "renderer_default";
    if (!["renderer_default", "draft", "standard", "high"].includes(quality)) {
      return { error: "Choose a supported export quality." };
    }
    clean.quality = quality;
    return { requestId, exportType, settings: clean, extension: "mp4", contentType: "video/mp4" };
  }
  if (Object.keys(settings).some(key => key !== "format")) return { error: "Audio export settings contain unsupported fields." };
  const format = settings.format || "m4a";
  const formats = {
    m4a: "audio/mp4",
    mp3: "audio/mpeg",
    wav: "audio/wav"
  };
  if (!formats[format]) return { error: "Choose M4A, MP3 or WAV audio export." };
  return { requestId, exportType, settings: { format }, extension: format, contentType: formats[format] };
}

function exportSummary(row) {
  return {
    export_id: row.id,
    parent_job_id: row.parent_job_id || null,
    status: row.status,
    message: row.message,
    export_type: row.export_type,
    settings: row.export_settings_json ? JSON.parse(row.export_settings_json) : {},
    output_filename: row.output_filename,
    output_content_type: row.output_content_type,
    progress_percent: Number(row.progress_percent || 0),
    quality_receipt: row.quality_receipt_json ? JSON.parse(row.quality_receipt_json) : null,
    created_at: row.created_at,
    updated_at: row.updated_at,
    run_url: row.run_url || null,
    download_url: row.status === "completed" && row.output_asset_id
      ? "/api/v1/jobs/" + row.parent_job_id + "/exports/" + row.id + "/download" : null
  };
}

async function insertExportJob(env, parent, exportId, requestId, exportType, settings, extension, contentType) {
  const now = new Date().toISOString();
  const outputFilename = "project-export-" + exportId + "." + extension;
  await env.DB.prepare(
    "INSERT INTO jobs (id,status,message,instruction,skill_id,skill_json,release_id,release_tag,input_asset_id,input_filename,created_at,updated_at,project_json,project_revision,project_checkpoint_sha256,pending_plan_json,confirmed_tools_json,history_state_json,history_state_sha256,ai_status,job_type,parent_job_id,export_type,export_settings_json,export_request_id,output_filename,output_content_type,progress_percent) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
  ).bind(
    exportId, "queued", "Export queued. Waiting for the private cloud renderer.",
    "Render the saved project as a " + exportType + " export.",
    parent.skill_id, parent.skill_json, parent.release_id, parent.release_tag,
    parent.input_asset_id, parent.input_filename, now, now, parent.project_json,
    Number(parent.project_revision), parent.project_checkpoint_sha256, null, "[]",
    parent.history_state_json || '{"undo":[],"redo":[]}', parent.history_state_sha256, "queued",
    "export", parent.id, exportType, JSON.stringify(settings), requestId,
    outputFilename, contentType, 0
  ).run();
  return { output_filename: outputFilename, created_at: now };
}

function renderQueueConfigured(env) {
  return Boolean(env.GITHUB_TOKEN && env.GITHUB_OWNER && env.GITHUB_REPO && env.CALLBACK_SECRET);
}

async function createExport(request, env, parentId) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  if (!renderQueueConfigured(env)) return json({ error: "The private render queue or callback authentication is not configured." }, 503);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
  const validated = validateExportRequest(body);
  if (validated.error) return json({ error: validated.error }, 400);
  const parent = await env.DB.prepare(
    "SELECT id,status,skill_id,skill_json,release_id,release_tag,input_asset_id,input_filename,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json,job_type FROM jobs WHERE id=?"
  ).bind(parentId).first();
  if (!parent || parent.job_type !== "project") return json({ error: "Saved project not found." }, 404);
  const existing = await env.DB.prepare(
    "SELECT id,parent_job_id,status,message,export_type,export_settings_json,output_filename,output_content_type,progress_percent,quality_receipt_json,created_at,updated_at,run_url,output_asset_id FROM jobs WHERE parent_job_id=? AND export_request_id=? AND job_type='export'"
  ).bind(parentId, validated.requestId).first();
  if (existing) return json({ ...exportSummary(existing), reused: true }, 200);
  if (!["completed", "failed"].includes(parent.status) || !parent.project_json || parent.pending_plan_json) {
    return json({ error: "Wait until the project is idle and has a saved checkpoint before exporting." }, 409);
  }
  const checkpoint = await verifyCheckpoint(env, parent, parentId);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  parent.project_checkpoint_sha256 = checkpoint.project_digest;
  parent.history_state_sha256 = checkpoint.history_digest;
  parent.history_state_json = checkpoint.history_json;
  const counts = await env.DB.prepare(
    "SELECT COUNT(*) AS total, SUM(CASE WHEN status IN ('queued','running') THEN 1 ELSE 0 END) AS active FROM jobs WHERE parent_job_id=? AND job_type='export'"
  ).bind(parentId).first();
  if (Number(counts?.total || 0) >= 100) return json({ error: "This project has reached its 100-export history limit." }, 429);
  if (Number(counts?.active || 0) >= 3) return json({ error: "This project already has three active exports. Wait for one to finish." }, 429);
  const exportId = crypto.randomUUID().replace(/-/g, "");
  let record;
  try {
    record = await insertExportJob(
      env, parent, exportId, validated.requestId, validated.exportType,
      validated.settings, validated.extension, validated.contentType
    );
    await dispatchRender(env, exportId);
  } catch (error) {
    await env.DB.prepare("UPDATE jobs SET status='failed',message=?,updated_at=? WHERE id=?")
      .bind("Could not start export: " + String(error.message || error).slice(0, 300),
        new Date().toISOString(), exportId).run().catch(() => {});
    return json({ error: "The export could not be queued. " + String(error.message || error).slice(0, 300) }, 502);
  }
  return json({
    export_id: exportId, status: "queued",
    message: "Export queued. You can leave Studio while it renders.",
    output_filename: record.output_filename
  }, 202);
}

async function listExports(request, env, parentId) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  const parent = await env.DB.prepare("SELECT id,job_type FROM jobs WHERE id=?").bind(parentId).first();
  if (!parent || parent.job_type !== "project") return json({ error: "Saved project not found." }, 404);
  const result = await env.DB.prepare(
    "SELECT id,parent_job_id,status,message,export_type,export_settings_json,output_filename,output_content_type,progress_percent,quality_receipt_json,created_at,updated_at,run_url,output_asset_id FROM jobs WHERE parent_job_id=? AND job_type='export' ORDER BY created_at DESC LIMIT 50"
  ).bind(parentId).all();
  return json({ exports: (result.results || []).map(exportSummary) });
}

async function retryExport(request, env, parentId, exportId) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  if (!renderQueueConfigured(env)) return json({ error: "The private render queue or callback authentication is not configured." }, 503);
  const failed = await env.DB.prepare(
    "SELECT id,status,skill_id,skill_json,release_id,release_tag,input_asset_id,input_filename,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,parent_job_id,export_type,export_settings_json,output_content_type FROM jobs WHERE id=? AND job_type='export'"
  ).bind(exportId).first();
  if (!failed || failed.parent_job_id !== parentId) return json({ error: "Export not found for this project." }, 404);
  if (failed.status !== "failed") return json({ error: "Only failed exports can be retried." }, 409);
  if (!failed.project_json || !failed.parent_job_id) return json({ error: "The saved export checkpoint is unavailable." }, 409);
  const checkpoint = await verifyCheckpoint(env, failed, exportId);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  failed.project_checkpoint_sha256 = checkpoint.project_digest;
  failed.history_state_sha256 = checkpoint.history_digest;
  failed.history_state_json = checkpoint.history_json;
  const counts = await env.DB.prepare(
    "SELECT COUNT(*) AS total, SUM(CASE WHEN status IN ('queued','running') THEN 1 ELSE 0 END) AS active FROM jobs WHERE parent_job_id=? AND job_type='export'"
  ).bind(failed.parent_job_id).first();
  if (Number(counts?.total || 0) >= 100) return json({ error: "This project has reached its 100-export history limit." }, 429);
  if (Number(counts?.active || 0) >= 3) return json({ error: "This project already has three active exports." }, 429);
  const exportIdNew = crypto.randomUUID().replace(/-/g, "");
  const settings = JSON.parse(failed.export_settings_json || "{}");
  const extension = failed.export_type === "video" ? "mp4" : settings.format;
  const requestId = crypto.randomUUID().replace(/-/g, "");
  const parent = { ...failed, id: failed.parent_job_id };
  try {
    await insertExportJob(
      env, parent, exportIdNew, requestId, failed.export_type, settings,
      extension, failed.output_content_type
    );
    await dispatchRender(env, exportIdNew);
  } catch (error) {
    await env.DB.prepare("UPDATE jobs SET status='failed',message=?,updated_at=? WHERE id=?")
      .bind("Could not start retry: " + String(error.message || error).slice(0, 300),
        new Date().toISOString(), exportIdNew).run().catch(() => {});
    return json({ error: "Retry could not be queued. " + String(error.message || error).slice(0, 300) }, 502);
  }
  return json({ export_id: exportIdNew, status: "queued", message: "A new retry export has been queued." }, 202);
}

async function downloadExport(request, env, parentId, exportId) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  const row = await env.DB.prepare(
    "SELECT parent_job_id FROM jobs WHERE id=? AND job_type='export'"
  ).bind(exportId).first();
  if (!row || row.parent_job_id !== parentId) return json({ error: "Export not found for this project." }, 404);
  return downloadJob(request, env, exportId, "export");
}

async function getSkill(env, id) {
  const row = await env.DB.prepare("SELECT skill_json FROM skills WHERE id = ?").bind(id).first();
  if (!row) return null;
  return validateSkill(JSON.parse(row.skill_json));
}

async function listSkills(env) {
  const result = await env.DB.prepare(
    "SELECT id,name,description,version,skill_json FROM skills ORDER BY name"
  ).all();
  return (result.results || []).map(row => validateSkill(JSON.parse(row.skill_json)));
}

async function createJob(request, env) {
  if (!env.GITHUB_TOKEN || !env.APP_API_TOKEN) return json({ error: "Worker secrets are not configured." }, 503);
  const length = Number(request.headers.get("x-file-size") || request.headers.get("content-length") || 0);
  if (!Number.isFinite(length) || length < 1) return json({ error: "A video with a known Content-Length is required." }, 411);
  if (length > MAX_UPLOAD_BYTES) return json({ error: "Maximum input size is 50 MB in this prototype." }, 413);

  const filename = safeFilename(request.headers.get("x-file-name") || "upload.mp4");
  if (!ALLOWED_EXTENSIONS.has(fileExtension(filename))) return json({ error: "Unsupported video format." }, 415);
  let instruction;
  try {
    instruction = cleanText(decodeURIComponent(request.headers.get("x-edit-instruction") || "Make a clean vertical short"));
  } catch (_) {
    return json({ error: "The edit instructions could not be decoded. Please submit again." }, 400);
  }
  if (!instruction) return json({ error: "Describe the edit you want." }, 400);
  const skillId = cleanText(request.headers.get("x-edit-skill-id") || "clean-shorts", 64);
  if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(skillId)) return json({ error: "Invalid skill ID." }, 400);

  let skill;
  try {
    skill = await getSkill(env, skillId);
  } catch (error) {
    return json({ error: error.message }, 400);
  }
  if (!skill) return json({ error: "Unknown editing skill." }, 404);

  const jobId = crypto.randomUUID().replace(/-/g, "");
  let release;
  try {
    release = await createInputRelease(env, jobId);
    const asset = await uploadReleaseAsset(
      env, release, "input" + fileExtension(filename), request.body,
      request.headers.get("content-type") || "application/octet-stream", length
    );
    const now = new Date().toISOString();
    await env.DB.prepare(
      "INSERT INTO jobs (id,status,message,instruction,skill_id,skill_json,release_id,release_tag,input_asset_id,input_filename,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
    ).bind(
      jobId, "queued", "Video uploaded. Waiting for the cloud renderer.",
      instruction, skill.id, JSON.stringify(skill), release.id, release.tag, asset.id, filename, now, now
    ).run();
    try {
      await dispatchRender(env, jobId);
    } catch (error) {
      await env.DB.prepare("UPDATE jobs SET status='failed',message=?,updated_at=? WHERE id=?")
        .bind("Could not start GitHub Actions: " + error.message.slice(0, 350), new Date().toISOString(), jobId).run();
      return json({ error: "Upload succeeded, but the cloud render could not start. " + error.message, job_id: jobId }, 502);
    }
    return json({ job_id: jobId, status: "queued", message: "Upload complete. The cloud render has been queued." }, 202);
  } catch (error) {
    if (release) await deleteRelease(env, release.id, release.tag);
    return json({ error: "Video upload failed: " + error.message }, 502);
  }
}

async function getJob(request, env, id) {
  if (!authorized(request, env)) return json({ error: "Unauthorized. Enter your app/API token." }, 401);
  const row = await env.DB.prepare(
    "SELECT id,status,message,instruction,skill_id,created_at,updated_at,run_url,artifact_url,output_asset_id,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,ai_status,pending_plan_json,analysis_result_json,job_type,parent_job_id,export_type,export_settings_json,output_filename,output_content_type,progress_percent,quality_receipt_json FROM jobs WHERE id=?"
  ).bind(id).first();
  if (!row) return json({ error: "Job not found." }, 404);
  const isExport = row.job_type === "export";
  const checkpoint = row.project_json && ["completed", "failed"].includes(row.status)
    ? await verifyCheckpoint(env, row, id) : null;
  return json({
    job_id: row.id,
    job_type: row.job_type || "project",
    parent_job_id: row.parent_job_id || null,
    export_type: row.export_type || null,
    export_settings: row.export_settings_json ? JSON.parse(row.export_settings_json) : null,
    progress_percent: Number(row.progress_percent || 0),
    status: row.ai_status === "awaiting_confirmation" ? "awaiting_confirmation" : row.status,
    ai_status: row.ai_status || "idle", message: row.message,
    instruction: row.instruction, skill_id: row.skill_id,
    project_revision: row.project_revision || null,
    checkpoint_integrity: checkpoint ? (checkpoint.ok ? checkpoint.status : "corrupt") :
      (row.project_json ? "read_only_until_job_finishes" : null),
    checkpoint_error: checkpoint && !checkpoint.ok ? checkpoint.error : null,
    pending_plan: row.pending_plan_json ? JSON.parse(row.pending_plan_json) : null,
    analysis_result: row.analysis_result_json ? JSON.parse(row.analysis_result_json) : null,
    quality_receipt: row.quality_receipt_json ? JSON.parse(row.quality_receipt_json) : null,
    created_at: row.created_at, updated_at: row.updated_at,
    run_url: row.run_url, artifact_url: row.artifact_url,
    output_filename: row.output_filename || "edited-video.mp4",
    download_url: row.output_asset_id
      ? (isExport
        ? "/api/v1/jobs/" + row.parent_job_id + "/exports/" + row.id + "/download"
        : "/api/v1/jobs/" + row.id + "/download") : null
  });
}

async function downloadJob(request, env, id, expectedType = "project") {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  const row = await env.DB.prepare(
    "SELECT status,output_asset_id,job_type,output_filename,output_content_type FROM jobs WHERE id=?"
  ).bind(id).first();
  if (!row || (row.job_type || "project") !== expectedType) return json({ error: "Export not found." }, 404);
  if (row.status !== "completed" || !row.output_asset_id) return json({ error: "The export is not ready yet." }, 409);
  const endpoint = "https://api.github.com/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO +
    "/releases/assets/" + row.output_asset_id;
  let assetResponse;
  try {
    assetResponse = await fetch(endpoint, {
      headers: {
        authorization: "Bearer " + env.GITHUB_TOKEN,
        accept: "application/octet-stream",
        "x-github-api-version": "2022-11-28",
        "user-agent": "independent-video-editor"
      },
      redirect: "manual"
    });
  } catch (_) {
    return json({ error: "Could not retrieve output asset from private storage." }, 502);
  }
  if ([301, 302, 303, 307, 308].includes(assetResponse.status)) {
    const location = assetResponse.headers.get("location") || "";
    let assetUrl;
    try { assetUrl = new URL(location); } catch (_) {
      return json({ error: "GitHub returned an untrusted private asset redirect." }, 502);
    }
    if (assetUrl.protocol !== "https:" ||
        !assetUrl.hostname.endsWith(".githubusercontent.com") ||
        assetUrl.username || assetUrl.password || assetUrl.port) {
      return json({ error: "GitHub returned an untrusted private asset redirect." }, 502);
    }
    try {
      // Fetch the signed CDN URL server-side; never return it to the browser.
      // Do not forward the GitHub API token to the asset host.
      assetResponse = await fetch(assetUrl.toString(), { redirect: "error" });
    } catch (_) {
      return json({ error: "Could not retrieve the private output asset." }, 502);
    }
  }
  if (!assetResponse.ok) {
    return json({ error: "Could not retrieve output asset (HTTP " + assetResponse.status + ")." }, 502);
  }
  const filename = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,110}$/.test(row.output_filename || "")
    ? row.output_filename : "export.bin";
  return new Response(assetResponse.body, {
    headers: {
      "content-type": row.output_content_type || "application/octet-stream",
      "content-disposition": 'attachment; filename="' + filename + '"',
      "cache-control": "private, no-store"
    }
  });
}
async function generateSkill(request, env) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  if (!env.GEMINI_API_KEY) return json({ error: "Add GEMINI_API_KEY as a Worker secret to enable AI skill creation." }, 503);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
  const description = cleanText(body.description, 1200);
  if (!description) return json({ error: "Describe the editing style first." }, 400);
  const prompt = [
    "Create a reusable video editing skill as JSON only.",
    "The supported operations are trim, speed, and reframe.",
    "Return fields: id, version=1, name, description, default_settings with aspect, width, height, speed, and operations array.",
    "aspect must be 9:16, 1:1 or 16:9; width and height integers 144..1920; speed 0.25..4.",
    "Do not return code, commands, URLs, external files or unsupported operations.",
    "User style: " + description
  ].join("\n");
  const model = env.GEMINI_MODEL || "gemini-3.5-flash-lite";
  const endpoint = "https://generativelanguage.googleapis.com/v1beta/models/" +
    encodeURIComponent(model) + ":generateContent?key=" + encodeURIComponent(env.GEMINI_API_KEY);
  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      contents: [{ parts: [{ text: prompt }] }],
      generationConfig: { responseMimeType: "application/json", temperature: 0.2 }
    })
  });
  if (!response.ok) return json({ error: "Gemini returned HTTP " + response.status + "." }, 502);
  const data = await response.json();
  const text = data.candidates?.[0]?.content?.parts?.[0]?.text;
  if (!text) return json({ error: "Gemini returned no skill." }, 502);
  let skill;
  try {
    skill = JSON.parse(text);
    if (!skill.id) skill.id = slug(skill.name || description);
    skill = validateSkill(skill);
  } catch (error) {
    return json({ error: "Gemini returned an invalid skill: " + error.message }, 502);
  }
  return saveSkill(env, skill);
}

async function saveSkill(env, skill) {
  const now = new Date().toISOString();
  await env.DB.prepare(
    "INSERT INTO skills (id,name,description,version,skill_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,description=excluded.description,version=excluded.version,skill_json=excluded.skill_json,updated_at=excluded.updated_at"
  ).bind(skill.id, skill.name, skill.description, skill.version, JSON.stringify(skill), now, now).run();
  return json({ skill }, 201);
}

async function verifyCheckpoint(env, row, id) {
  if (typeof row.project_json !== "string" || row.project_json.length > 1500000) {
    return { ok: false, error: "The saved project checkpoint is unavailable or exceeds its size limit." };
  }
  if (row.history_state_json && row.history_state_json.length > 900000) {
    return { ok: false, error: "The saved project history exceeds its size limit." };
  }
  let project, history;
  try {
    project = JSON.parse(row.project_json);
    history = JSON.parse(row.history_state_json || '{"undo":[],"redo":[]}');
  } catch (_) {
    return { ok: false, error: "The saved project or history data is invalid." };
  }
  const revision = Number(row.project_revision);
  if (!Number.isInteger(revision) || revision < 1 ||
      !Number.isInteger(project.revision) || project.revision !== revision) {
    return { ok: false, error: "The saved project revision does not match its checkpoint record." };
  }
  if (!history || typeof history !== "object" || Array.isArray(history) ||
      Object.keys(history).some(key => !["undo", "redo"].includes(key)) ||
      !Array.isArray(history.undo) || !Array.isArray(history.redo) ||
      history.undo.length > 10 || history.redo.length > 10) {
    return { ok: false, error: "The saved project history is invalid." };
  }
  const historyJson = row.history_state_json || '{"undo":[],"redo":[]}';
  const projectDigest = await sha256Hex(row.project_json);
  const historyDigest = await sha256Hex(historyJson);
  const hasProjectDigest = Boolean(row.project_checkpoint_sha256);
  const hasHistoryDigest = Boolean(row.history_state_sha256);
  if (!hasProjectDigest && !hasHistoryDigest) {
    const baseline = await env.DB.prepare(
      "UPDATE jobs SET history_state_json=COALESCE(history_state_json,?),project_checkpoint_sha256=?,history_state_sha256=? WHERE id=? AND project_checkpoint_sha256 IS NULL AND history_state_sha256 IS NULL AND project_json=? AND (history_state_json=? OR history_state_json IS NULL)"
    ).bind(historyJson, projectDigest, historyDigest, id, row.project_json, row.history_state_json || null).run();
    if (!baseline.meta?.changes) {
      return { ok: false, error: "The checkpoint changed during integrity verification. Reload and try again." };
    }
    return { ok: true, status: "baseline_established", project, history, history_json: historyJson, project_digest: projectDigest, history_digest: historyDigest };
  }
  if (!hasProjectDigest || !hasHistoryDigest ||
      projectDigest !== row.project_checkpoint_sha256 ||
      historyDigest !== row.history_state_sha256) {
    return { ok: false, error: "The saved project checkpoint failed its integrity check. Editing and recovery are blocked." };
  }
  return { ok: true, status: "verified", project, history, history_json: historyJson, project_digest: projectDigest, history_digest: historyDigest };
}

async function internalJob(request, env, id) {
  if (!callbackAuthorized(request, env)) return json({ error: "Unauthorized worker." }, 401);
  const row = await env.DB.prepare(
    "SELECT id,status,message,instruction,skill_id,skill_json,release_id,release_tag,input_asset_id,input_filename,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json,confirmed_tools_json,analysis_result_json,job_type,parent_job_id,export_type,export_settings_json,output_filename,output_content_type,quality_receipt_json FROM jobs WHERE id=?"
  ).bind(id).first();
  if (!row) return json({ error: "Job not found." }, 404);
  const checkpoint = row.project_json ? await verifyCheckpoint(env, row, id) : null;
  if (checkpoint && !checkpoint.ok) return json({ error: checkpoint.error }, 409);
  return json({
    job_id: row.id, status: row.status, message: row.message,
    job_type: row.job_type || "project", parent_job_id: row.parent_job_id || null,
    export_type: row.export_type || null,
    export_settings: row.export_settings_json ? JSON.parse(row.export_settings_json) : null,
    output_filename: row.output_filename || "edited-video.mp4",
    output_content_type: row.output_content_type || "video/mp4",
    instruction: row.instruction, skill_id: row.skill_id,
    skill: JSON.parse(row.skill_json),
    release_id: row.release_id, release_tag: row.release_tag,
    input_asset_id: row.input_asset_id, input_filename: row.input_filename,
    project_json: checkpoint ? checkpoint.project : null,
    project_revision: row.project_revision || null,
    checkpoint_integrity: checkpoint ? checkpoint.status : null,
    pending_plan: row.pending_plan_json ? JSON.parse(row.pending_plan_json) : null,
    confirmed_tools: JSON.parse(row.confirmed_tools_json || "[]"),
    history_state: checkpoint ? checkpoint.history : JSON.parse(row.history_state_json || '{"undo":[],"redo":[]}'),
    quality_receipt: row.quality_receipt_json ? JSON.parse(row.quality_receipt_json) : null,
    analysis_result: row.analysis_result_json ? JSON.parse(row.analysis_result_json) : null
  });
}

async function internalCallback(request, env, id) {
  if (!callbackAuthorized(request, env)) return json({ error: "Unauthorized worker." }, 401);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
  const status = String(body.status || "");
  if (!["running", "completed", "failed"].includes(status)) return json({ error: "Invalid job status." }, 400);
  const outputAssetId = body.output_asset_id ? Number(body.output_asset_id) : null;
  let qualityReceiptJson = null;
  if (body.quality_receipt !== undefined) {
    if (status !== "completed" || !Number.isInteger(outputAssetId) || outputAssetId <= 0) {
      return json({ error: "Quality receipts are accepted only for completed outputs with a stored asset." }, 400);
    }
    try {
      qualityReceiptJson = JSON.stringify(validateQualityReceipt(body.quality_receipt));
    } catch (error) {
      return json({ error: error.message }, 400);
    }
    if (qualityReceiptJson.length > 50000) return json({ error: "Quality receipt exceeds the 50 KB limit." }, 413);
  }
  let analysisResultJson = null;
  if (body.analysis_result !== undefined) {
    if (!body.analysis_result || typeof body.analysis_result !== "object" || Array.isArray(body.analysis_result)) {
      return json({ error: "analysis_result must be a JSON object." }, 400);
    }
    analysisResultJson = JSON.stringify(body.analysis_result);
    if (analysisResultJson.length > 100000) return json({ error: "Analysis result exceeds the 100 KB limit." }, 413);
  }
  if (status === "completed" &&
      ((!Number.isInteger(outputAssetId) || outputAssetId <= 0) && !analysisResultJson)) {
    return json({ error: "Completed render jobs need an output asset; analysis-only jobs need an analysis result." }, 400);
  }
  let projectJson = null, projectRevision = null;
  if (body.project_json !== undefined && body.project_json !== null) {
    if (!body.project_json || typeof body.project_json !== "object" || Array.isArray(body.project_json)) return json({ error: "project_json must be a project object." }, 400);
    projectJson = JSON.stringify(body.project_json);
    if (projectJson.length > 1500000) return json({ error: "Project document exceeds the 1.5 MB prototype limit." }, 413);
    projectRevision = Number(body.project_revision ?? body.project_json.revision);
    if (!Number.isInteger(projectRevision) || projectRevision < 1) return json({ error: "Project revision must be a positive integer." }, 400);
    if (projectRevision !== body.project_json.revision) return json({ error: "Project revision must match the project revision in the checkpoint." }, 400);
    if (!Number.isInteger(body.project_json.revision)) return json({ error: "Checkpoint project revision must be a positive integer." }, 400);
  }
  let historyStateJson = null;
  if (body.history_state !== undefined && body.history_state !== null) {
    if (!body.history_state || typeof body.history_state !== "object" || Array.isArray(body.history_state)
        || Object.keys(body.history_state).some(key => !["undo", "redo"].includes(key))
        || !Array.isArray(body.history_state.undo) || !Array.isArray(body.history_state.redo)
        || body.history_state.undo.length > 10 || body.history_state.redo.length > 10) {
      return json({ error: "history_state must contain at most ten undo and redo project snapshots." }, 400);
    }
    historyStateJson = JSON.stringify(body.history_state);
    if (historyStateJson.length > 900000) return json({ error: "Project history exceeds the 900 KB limit." }, 413);
  }
  const projectCheckpointSha256 = projectJson ? await sha256Hex(projectJson) : null;
  const historyStateSha256 = historyStateJson ? await sha256Hex(historyStateJson) : null;
  if (projectJson && !historyStateJson) return json({ error: "Project checkpoint updates must include undo and redo history." }, 400);
  const progressPercent = body.progress_percent === undefined ? null : Number(body.progress_percent);
  if (progressPercent !== null && (!Number.isInteger(progressPercent) || progressPercent < 0 || progressPercent > 100)) {
    return json({ error: "progress_percent must be a whole number from 0 to 100." }, 400);
  }
  const aiStatus = body.ai_status === undefined ? null : String(body.ai_status);
  if (aiStatus !== null && !["planning", "queued", "applied", "awaiting_confirmation", "error"].includes(aiStatus)) return json({ error: "Invalid AI status." }, 400);
  const hasPendingPlan = Object.prototype.hasOwnProperty.call(body, "pending_plan");
  const pendingPlanJson = hasPendingPlan && body.pending_plan !== null ? JSON.stringify(body.pending_plan) : null;
  if (pendingPlanJson && pendingPlanJson.length > 100000) return json({ error: "Pending AI plan exceeds the allowed size." }, 413);
  const now = new Date().toISOString();
  const result = await env.DB.prepare(
    "UPDATE jobs SET status=?,message=?,output_asset_id=COALESCE(?,output_asset_id),run_url=COALESCE(?,run_url),artifact_url=COALESCE(?,artifact_url),updated_at=?,project_json=COALESCE(?,project_json),project_revision=COALESCE(?,project_revision),ai_status=COALESCE(?,ai_status),history_state_json=COALESCE(?,history_state_json),pending_plan_json=CASE WHEN ?=1 THEN ? ELSE pending_plan_json END,analysis_result_json=COALESCE(?,analysis_result_json),progress_percent=COALESCE(?,progress_percent),project_checkpoint_sha256=COALESCE(?,project_checkpoint_sha256),history_state_sha256=COALESCE(?,history_state_sha256),quality_receipt_json=COALESCE(?,quality_receipt_json) WHERE id=?"
  ).bind(status, cleanText(body.message, 500), outputAssetId,
    cleanText(body.run_url, 500) || null, cleanText(body.artifact_url, 500) || null,
    now, projectJson, projectRevision, aiStatus, historyStateJson, hasPendingPlan ? 1 : 0, pendingPlanJson, analysisResultJson, progressPercent, projectCheckpointSha256, historyStateSha256, qualityReceiptJson, id).run();
  if (!result.meta?.changes) return json({ error: "Job not found." }, 404);
  return json({ ok: true, project_revision: projectRevision });
}

async function listProjects(request, env) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  const result = await env.DB.prepare(
    "SELECT id,status,updated_at,project_revision,project_json,project_checkpoint_sha256,history_state_json,history_state_sha256 FROM jobs WHERE job_type='project' AND project_json IS NOT NULL ORDER BY updated_at DESC LIMIT 100"
  ).all();
  const projects = [];
  for (const row of result.results || []) {
    const checkpoint = await verifyCheckpoint(env, row, row.id);
    if (!checkpoint.ok) {
      projects.push({
        id: row.id, status: row.status, revision: Number(row.project_revision || 0),
        updated_at: row.updated_at, checkpoint_integrity: "corrupt",
        checkpoint_error: checkpoint.error
      });
      continue;
    }
    const project = checkpoint.project;
    if (!project || typeof project !== "object" || !Array.isArray(project.tracks)) continue;
    let durationUs = 0, clipCount = 0;
    for (const track of project.tracks) {
      for (const clip of track.clips || []) {
        clipCount += 1;
        durationUs = Math.max(
          durationUs,
          Number(clip.start_us || 0) + Number(clip.duration_us || 0)
        );
      }
    }
    projects.push({
      id: row.id,
      name: cleanText(project.name || "Untitled project", 120),
      status: row.status,
      revision: Number(row.project_revision || project.revision || 1),
      updated_at: row.updated_at,
      checkpoint_integrity: checkpoint.status,
      width: project.video_profile?.width || null,
      height: project.video_profile?.height || null,
      asset_count: Array.isArray(project.assets) ? project.assets.length : 0,
      track_count: project.tracks.length,
      clip_count: clipCount,
      duration_us: durationUs
    });
  }
  return json({ projects });
}

async function renameProject(request, env, id) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
  const name = cleanText(body.name, 120);
  const expectedRevision = Number(body.expected_revision);
  if (!name) return json({ error: "Project name cannot be empty." }, 400);
  if (!Number.isInteger(expectedRevision) || expectedRevision < 1) {
    return json({ error: "Load the project and send its current revision before renaming." }, 400);
  }
  const row = await env.DB.prepare(
    "SELECT status,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json FROM jobs WHERE id=? AND job_type='project'"
  ).bind(id).first();
  if (!row) return json({ error: "Project not found." }, 404);
  if (!["completed", "failed"].includes(row.status) || !row.project_json) {
    return json({ error: "This project has no recoverable saved checkpoint to rename." }, 409);
  }
  if (row.pending_plan_json) return json({ error: "Resolve the pending edit before renaming this project." }, 409);
  const revision = Number(row.project_revision || 1);
  if (revision !== expectedRevision) {
    return json({ error: "Project revision conflict. Reload before renaming.", current_revision: revision }, 409);
  }
  const checkpoint = await verifyCheckpoint(env, row, id);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  const project = checkpoint.project;
  const history = checkpoint.history;
  const expectedRevisionHeader = request.headers.get("x-expected-revision");
  if (expectedRevisionHeader !== null) {
    const expectedRevision = Number(expectedRevisionHeader);
    if (!Number.isSafeInteger(expectedRevision) || expectedRevision < 1) {
      return json({ error: "Expected project revision must be a positive integer." }, 400);
    }
    if (expectedRevision !== Number(row.project_revision || project.revision || 1)) {
      return json({ error: "The project changed before this media upload. Reload it and try again." }, 409);
    }
  }
  if (project.name === name) {
    return json({ project, revision, changed: false, message: "Project name is already up to date." });
  }
  const snapshot = JSON.parse(JSON.stringify(project));
  snapshot.revision = revision;
  history.undo.push(snapshot);
  history.undo = history.undo.slice(-10);
  history.redo = [];
  project.name = name;
  project.revision = revision + 1;
  const projectJson = JSON.stringify(project);
  const historyJson = JSON.stringify(history);
  const projectCheckpointSha256 = await sha256Hex(projectJson);
  const historyStateSha256 = await sha256Hex(historyJson);
  if (projectJson.length > 1500000 || historyJson.length > 900000) {
    return json({ error: "The project or its history exceeds the saved-size limit." }, 413);
  }
  const now = new Date().toISOString();
  const update = await env.DB.prepare(
    "UPDATE jobs SET project_json=?,project_revision=?,history_state_json=?,project_checkpoint_sha256=?,history_state_sha256=?,updated_at=? WHERE id=? AND job_type='project' AND status IN ('completed','failed') AND project_revision=? AND project_checkpoint_sha256=? AND history_state_sha256=? AND pending_plan_json IS NULL"
  ).bind(projectJson, project.revision, historyJson, projectCheckpointSha256, historyStateSha256, now, id, revision, checkpoint.project_digest, checkpoint.history_digest).run();
  if (!update.meta?.changes) {
    return json({ error: "The project changed while renaming. Reload and try again." }, 409);
  }
  return json({
    project,
    revision: project.revision,
    changed: true,
    message: "Project renamed and saved as revision " + project.revision + "."
  });
}

async function getProject(request, env, id) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  const row = await env.DB.prepare("SELECT project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,updated_at FROM jobs WHERE id=? AND job_type='project'").bind(id).first();
  if (!row) return json({ error: "Job not found." }, 404);
  if (!row.project_json) return json({ error: "The canonical project has not been initialized yet." }, 409);
  const checkpoint = await verifyCheckpoint(env, row, id);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  return json({ project: checkpoint.project, revision: row.project_revision || 1, updated_at: row.updated_at, checkpoint_integrity: checkpoint.status });
}


function inspectStaticStickerImage(bytes, extension, contentType) {
  if (!(bytes instanceof Uint8Array) || bytes.length < 24) throw new Error("Image file is truncated.");
  const mime = String(contentType || "").split(";")[0].trim().toLowerCase();
  let format = "", width = 0, height = 0;
  const be32 = (i) => bytes[i] * 0x1000000 + (bytes[i+1] << 16) + (bytes[i+2] << 8) + bytes[i+3];
  const le32 = (i) => bytes[i] + bytes[i+1] * 256 + bytes[i+2] * 65536 + bytes[i+3] * 16777216;

  if (bytes[0]===137 && bytes[1]===80 && bytes[2]===78 && bytes[3]===71 &&
      bytes[4]===13 && bytes[5]===10 && bytes[6]===26 && bytes[7]===10) {
    format = "png";
    if (be32(8) !== 13 || String.fromCharCode(...bytes.slice(12,16)) !== "IHDR") {
      throw new Error("PNG header is invalid.");
    }
    width = be32(16);
    height = be32(20);
    let sawHeader = false, sawData = false, sawEnd = false;
    for (let p = 8; p < bytes.length;) {
      if (p + 12 > bytes.length) throw new Error("PNG chunk header is truncated.");
      const size = be32(p);
      if (!Number.isSafeInteger(size) || size > bytes.length - p - 12) {
        throw new Error("PNG chunk is truncated.");
      }
      const type = String.fromCharCode(...bytes.slice(p+4,p+8));
      if (!sawHeader) {
        if (p !== 8 || type !== "IHDR" || size !== 13) throw new Error("PNG must begin with one valid IHDR chunk.");
        sawHeader = true;
      } else if (type === "IHDR") {
        throw new Error("PNG contains a duplicate IHDR chunk.");
      }
      if (type === "acTL") throw new Error("Animated PNG stickers are not supported.");
      if (type === "IDAT") {
        if (size < 1) throw new Error("PNG image data (IDAT) is empty.");
        sawData = true;
      }
      if (type === "IEND") {
        if (size !== 0) throw new Error("PNG IEND chunk must be empty.");
        if (!sawData) throw new Error("PNG image data (IDAT) is missing.");
        if (p + 12 !== bytes.length) throw new Error("PNG contains trailing bytes after its final IEND chunk.");
        sawEnd = true;
        p += 12;
        break;
      }
      p += size + 12;
    }
    if (!sawEnd) throw new Error("PNG is missing its final IEND chunk.");
  } else if (bytes[0]===255 && bytes[1]===216) {
    format = "jpeg";
    let p = 2, foundFrame = false, sawScan = false, scanStart = 0;
    const startOfFrame = new Set([192,193,194,195,197,198,199,201,202,203,205,206,207]);
    while (p < bytes.length) {
      if (p + 1 >= bytes.length || bytes[p] !== 255) throw new Error("JPEG marker stream is invalid.");
      while (p < bytes.length && bytes[p] === 255) p++;
      if (p >= bytes.length) throw new Error("JPEG marker is truncated.");
      const marker = bytes[p++];
      if (marker === 217) break;
      if (marker === 218) {
        if (!foundFrame) throw new Error("JPEG scan appears before its frame dimensions.");
        if (p + 2 > bytes.length) throw new Error("JPEG SOS segment is truncated.");
        const size = (bytes[p] << 8) | bytes[p+1];
        if (size < 6 || p + size > bytes.length - 2) throw new Error("JPEG SOS scan header is invalid.");
        scanStart = p + size;
        sawScan = true;
        break;
      }
      if (marker === 1 || (marker >= 208 && marker <= 215)) continue;
      if (p + 2 > bytes.length) throw new Error("JPEG segment is truncated.");
      const size = (bytes[p] << 8) | bytes[p+1];
      if (size < 2 || p + size > bytes.length) throw new Error("JPEG segment length is invalid.");
      if (startOfFrame.has(marker)) {
        if (size < 8) throw new Error("JPEG dimensions are truncated.");
        height = (bytes[p+3] << 8) | bytes[p+4];
        width = (bytes[p+5] << 8) | bytes[p+6];
        foundFrame = true;
      }
      p += size;
    }
    if (!foundFrame) throw new Error("JPEG dimensions could not be read.");
    if (!sawScan) throw new Error("JPEG image scan (SOS) is missing.");
    if (bytes[bytes.length-2] !== 255 || bytes[bytes.length-1] !== 217) {
      throw new Error("JPEG end marker (EOI) is missing.");
    }
    if (scanStart >= bytes.length - 2) throw new Error("JPEG image scan contains no data.");
  } else if (bytes.length >= 25 && String.fromCharCode(...bytes.slice(0,4)) === "RIFF" &&
             String.fromCharCode(...bytes.slice(8,12)) === "WEBP") {
    format = "webp";
    if (le32(4) !== bytes.length - 8) throw new Error("WebP RIFF size does not match the file length.");
    let p = 12, foundFrame = false, foundExtendedHeader = false;
    while (p < bytes.length) {
      if (p + 8 > bytes.length) throw new Error("WebP chunk header is truncated.");
      const type = String.fromCharCode(...bytes.slice(p,p+4));
      const size = le32(p+4);
      if (!Number.isSafeInteger(size) || size > bytes.length - p - 8) {
        throw new Error("WebP chunk is truncated.");
      }
      const data = p + 8;
      if (type === "ANIM" || type === "ANMF") throw new Error("Animated WebP stickers are not supported.");
      if (type === "VP8X") {
        if (p !== 12 || size !== 10) throw new Error("WebP extended header is invalid.");
        if (bytes[data] & 2) throw new Error("Animated WebP stickers are not supported.");
        width = 1 + bytes[data+4] + (bytes[data+5] << 8) + (bytes[data+6] << 16);
        height = 1 + bytes[data+7] + (bytes[data+8] << 8) + (bytes[data+9] << 16);
        foundExtendedHeader = true;
      } else if (type === "VP8 " && size > 10) {
        if (bytes[data+3] !== 157 || bytes[data+4] !== 1 || bytes[data+5] !== 42) {
          throw new Error("WebP VP8 image frame header is invalid.");
        }
        if (!foundExtendedHeader) {
          width = ((bytes[data+7] & 63) << 8) | bytes[data+6];
          height = ((bytes[data+9] & 63) << 8) | bytes[data+8];
        }
        foundFrame = true;
      } else if (type === "VP8L" && size > 5) {
        if (bytes[data] !== 47) throw new Error("WebP VP8L image frame header is invalid.");
        if (!foundExtendedHeader) {
          width = 1 + bytes[data+1] + ((bytes[data+2] & 63) << 8);
          height = 1 + (bytes[data+2] >> 6) + (bytes[data+3] << 2) + ((bytes[data+4] & 15) << 10);
        }
        foundFrame = true;
      }
      p += 8 + size + (size & 1);
    }
    if (p !== bytes.length) throw new Error("WebP container has trailing or incomplete chunk data.");
    if (!foundFrame) throw new Error("WebP image frame data (VP8/VP8L) is missing.");
  } else {
    throw new Error("Only static PNG, JPEG and WebP stickers are supported.");
  }

  const expected = {".png":["png","image/png"],".jpg":["jpeg","image/jpeg"],".jpeg":["jpeg","image/jpeg"],".webp":["webp","image/webp"]}[extension];
  if (!expected || format !== expected[0] || mime !== expected[1]) {
    throw new Error("Image signature, extension and MIME type must match.");
  }
  if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1 ||
      width > 8192 || height > 8192 || width * height > 40000000) {
    throw new Error("Image exceeds the 8192-pixel side or 40-megapixel safety limit.");
  }
  return {width,height,format};
}

async function importMediaAsset(request, env, id) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  if (!env.GITHUB_TOKEN || !env.GITHUB_OWNER || !env.GITHUB_REPO) {
    return json({ error: "Private media storage is not configured." }, 503);
  }
  const length = Number(request.headers.get("x-file-size") || request.headers.get("content-length") || 0);
  if (!Number.isSafeInteger(length) || length < 1) return json({ error: "A media file with a known size is required." }, 411);
  if (length > MAX_UPLOAD_BYTES) return json({ error: "Each imported media file is limited to 50 MB." }, 413);
  let rawFilename = request.headers.get("x-file-name") || "media.bin";
  try { rawFilename = decodeURIComponent(rawFilename); } catch (_) {
    return json({ error: "The media filename could not be decoded." }, 400);
  }
  const filename = safeFilename(rawFilename);
  const extension = fileExtension(filename);
  const mediaType = String(request.headers.get("x-media-type") || "").toLowerCase();
  const allowed = {
    video: new Set([".mp4", ".mov", ".m4v", ".webm", ".mkv"]),
    audio: new Set([".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".webm"]),
    image: new Set([".jpg", ".jpeg", ".png", ".webp"]),
    lut: new Set([".cube"])
  };
  if (!allowed[mediaType] || !allowed[mediaType].has(extension)) {
    return json({ error: "Unsupported media type or file extension." }, 415);
  }
  if (mediaType === "lut" && length > MAX_CUBE_LUT_BYTES) {
    return json({ error: "3D LUT files are limited to 16 MiB." }, 413);
  }
  const durationHeader = request.headers.get("x-media-duration-us");
  if (mediaType === "lut" && durationHeader !== null && durationHeader !== "") {
    return json({ error: "LUT assets cannot have a media duration." }, 400);
  }
  let durationUs = null;
  if (durationHeader !== null && durationHeader !== "") {
    durationUs = Number(durationHeader);
    if (!Number.isSafeInteger(durationUs) || durationUs < 1) {
      return json({ error: "Media duration must be a positive integer number of microseconds." }, 400);
    }
  }
  if (!request.body) return json({ error: "The media file body is missing." }, 400);
  let cubeLutBytes = null;
  if (mediaType === "lut") {
    try {
      cubeLutBytes = await readBoundedBody(request.body, MAX_CUBE_LUT_BYTES);
      if (cubeLutBytes.length !== length) return json({ error: "Uploaded LUT size does not match its declared size." }, 400);
      inspectCubeLut(cubeLutBytes);
    } catch (error) {
      const status = /exceeds its size limit/.test(error.message) ? 413 : 400;
      return json({ error: "Invalid .cube LUT: " + error.message.slice(0, 250) }, status);
    }
  }
  const imageRightsMetadata = {};
  if (mediaType === "image") {
    let provenance = request.headers.get("x-media-provenance") || "";
    let rightsNote = request.headers.get("x-media-rights-note") || "";
    try {
      provenance = decodeURIComponent(provenance);
      rightsNote = decodeURIComponent(rightsNote);
    } catch (_) {
      return json({ error: "Image provenance metadata could not be decoded." }, 400);
    }
    if (provenance.length > 200 || rightsNote.length > 500) {
      return json({ error: "Image provenance or rights note is too long." }, 400);
    }
    if (provenance.trim()) imageRightsMetadata.provenance = provenance.trim();
    if (rightsNote.trim()) imageRightsMetadata.rights_note = rightsNote.trim();
  }
  const row = await env.DB.prepare(
    "SELECT status,release_id,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json FROM jobs WHERE id=? AND job_type='project'"
  ).bind(id).first();
  if (!row) return json({ error: "Job not found." }, 404);
  if (!["completed", "failed"].includes(row.status) || !row.project_json) {
    return json({ error: "Wait for the current edit to stop before importing media into its saved checkpoint." }, 409);
  }
  if (row.pending_plan_json) return json({ error: "Resolve the pending edit before importing media." }, 409);
  const checkpoint = await verifyCheckpoint(env, row, id);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  const project = checkpoint.project;
  const history = checkpoint.history;
  if (!project || !Array.isArray(project.assets) || project.assets.length >= 100) {
    return json({ error: "This project has reached the 100-asset limit." }, 409);
  }
  const existingBytes = project.assets.reduce((total, asset) =>
    total + (Number.isSafeInteger(Number(asset.size_bytes)) ? Number(asset.size_bytes) : 0), 0);
  if (existingBytes + length > MAX_PROJECT_MEDIA_BYTES) {
    return json({ error: "Project media storage is limited to 200 MB total, including the original source." }, 413);
  }
  if (!Array.isArray(history.undo) || !Array.isArray(history.redo)) {
    return json({ error: "The saved project history is invalid." }, 500);
  }
  const revision = Number(row.project_revision || project.revision || 1);
  if (!Number.isSafeInteger(revision) || revision < 1) return json({ error: "The saved project revision is invalid." }, 500);
  const assetId = "media-" + crypto.randomUUID().replace(/-/g, "").slice(0, 16);
  const storageKey = assetId + extension;
  const uploadName = assetId + "-" + filename;
  let releaseAssetId = null;
  try {
    let uploadBody = request.body;
    let uploadContentType = request.headers.get("content-type") || "application/octet-stream";
    if (mediaType === "image") {
      const bytes = new Uint8Array(await request.arrayBuffer());
      if (bytes.length !== length) throw new Error("Uploaded image size does not match its declared size.");
      inspectStaticStickerImage(bytes, extension, uploadContentType);
      uploadBody = new Response(bytes).body;
      uploadContentType = uploadContentType.split(";")[0].trim().toLowerCase();
    } else if (mediaType === "lut") {
      uploadBody = new Response(cubeLutBytes).body;
      uploadContentType = "text/plain; charset=utf-8";
    }
    const uploaded = await uploadReleaseAsset(
      env, { id: row.release_id }, uploadName, uploadBody,
      uploadContentType, length
    );
    releaseAssetId = Number(uploaded.id);
    if (!Number.isSafeInteger(releaseAssetId) || releaseAssetId < 1) {
      throw new Error("GitHub returned an invalid media asset ID.");
    }
    const snapshot = JSON.parse(JSON.stringify(project));
    snapshot.revision = revision;
    history.undo.push(snapshot);
    history.undo = history.undo.slice(-10);
    history.redo = [];
    const asset = {
      id: assetId,
      media_type: mediaType,
      file_name: filename,
      storage_key: storageKey,
      size_bytes: length,
      release_asset_id: releaseAssetId,
      folder: "Unsorted",
      tags: [],
      ...imageRightsMetadata
    };
    if (durationUs !== null) asset.duration_us = durationUs;
    project.assets.push(asset);
    project.revision = revision + 1;
    const projectJson = JSON.stringify(project);
    const historyJson = JSON.stringify(history);
    const projectDigest = await sha256Hex(projectJson);
    const historyDigest = await sha256Hex(historyJson);
    const update = await env.DB.prepare(
      "UPDATE jobs SET project_json=?,project_revision=?,history_state_json=?,project_checkpoint_sha256=?,history_state_sha256=?,updated_at=? WHERE id=? AND job_type='project' AND status IN ('completed','failed') AND project_revision=? AND project_checkpoint_sha256=? AND history_state_sha256=? AND pending_plan_json IS NULL"
    ).bind(
      projectJson, project.revision, historyJson, projectDigest, historyDigest,
      new Date().toISOString(), id, revision, checkpoint.project_digest, checkpoint.history_digest
    ).run();
    if (!update.meta?.changes) throw new Error("The project changed during import. Reopen it and try again.");
    return json({
      asset,
      project_revision: project.revision,
      message: "Media imported and saved to the project. It will be downloaded by the cloud renderer on the next edit."
    }, 201);
  } catch (error) {
    if (releaseAssetId) {
      try {
        await githubRequest(env, "/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO +
          "/releases/assets/" + releaseAssetId, { method: "DELETE" });
      } catch (_) {}
    }
    return json({ error: "Media import failed: " + error.message.slice(0, 350) }, 502);
  }
}


async function updateMediaPreview(request, env, id, assetId) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
  if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "Invalid preview metadata." }, 400);
  const expectedRevision = Number(body.expected_revision);
  if (!Number.isSafeInteger(expectedRevision) || expectedRevision < 1) {
    return json({ error: "A valid expected_revision is required." }, 400);
  }
  const allowedKeys = new Set(["expected_revision", "thumbnail_data_url", "waveform"]);
  if (Object.keys(body).some(key => !allowedKeys.has(key))) return json({ error: "Unsupported preview metadata field." }, 400);
  if (body.thumbnail_data_url !== undefined &&
      (typeof body.thumbnail_data_url !== "string" ||
       body.thumbnail_data_url.length > 12000 ||
       !/^data:image\/jpeg;base64,[A-Za-z0-9+/]+={0,2}$/.test(body.thumbnail_data_url))) {
    return json({ error: "Thumbnail must be a small base64 JPEG preview." }, 400);
  }
  if (body.waveform !== undefined) {
    const samples = body.waveform && body.waveform.samples;
    if (!Array.isArray(samples) || samples.length < 1 || samples.length > 128 ||
        samples.some(value => typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 1)) {
      return json({ error: "Waveform must contain 1 to 128 peak values between 0 and 1." }, 400);
    }
  }
  if (body.thumbnail_data_url === undefined && body.waveform === undefined) {
    return json({ error: "No preview metadata was supplied." }, 400);
  }
  const row = await env.DB.prepare(
    "SELECT status,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json FROM jobs WHERE id=? AND job_type='project'"
  ).bind(id).first();
  if (!row) return json({ error: "Project not found." }, 404);
  if (!["completed", "failed"].includes(row.status) || !row.project_json || row.pending_plan_json) {
    return json({ error: "Wait until the project is idle before saving media previews." }, 409);
  }
  if (Number(row.project_revision) !== expectedRevision) {
    return json({ error: "Project revision conflict. Reload before saving previews." }, 409);
  }
  const checkpoint = await verifyCheckpoint(env, row, id);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  const project = checkpoint.project;
  const history = checkpoint.history;
  const asset = (project.assets || []).find(item => item.id === assetId);
  if (!asset) return json({ error: "Media asset not found." }, 404);
  if (!Array.isArray(history.undo) || !Array.isArray(history.redo)) return json({ error: "Saved project history is invalid." }, 500);
  const snapshot = JSON.parse(JSON.stringify(project));
  snapshot.revision = expectedRevision;
  history.undo.push(snapshot);
  history.undo = history.undo.slice(-10);
  history.redo = [];
  if (body.thumbnail_data_url !== undefined) asset.thumbnail_data_url = body.thumbnail_data_url;
  if (body.waveform !== undefined) asset.waveform = body.waveform;
  project.revision = expectedRevision + 1;
  const projectJson = JSON.stringify(project);
  const historyJson = JSON.stringify(history);
  const projectDigest = await sha256Hex(projectJson);
  const historyDigest = await sha256Hex(historyJson);
  const update = await env.DB.prepare(
    "UPDATE jobs SET project_json=?,project_revision=?,history_state_json=?,project_checkpoint_sha256=?,history_state_sha256=?,updated_at=? WHERE id=? AND job_type='project' AND status IN ('completed','failed') AND project_revision=? AND project_checkpoint_sha256=? AND history_state_sha256=? AND pending_plan_json IS NULL"
  ).bind(projectJson, project.revision, historyJson, projectDigest, historyDigest, new Date().toISOString(), id, expectedRevision, checkpoint.project_digest, checkpoint.history_digest).run();
  if (!update.meta?.changes) return json({ error: "Project changed while saving media previews. Reload and retry." }, 409);
  return json({ project_revision: project.revision, asset_id: assetId, message: "Media preview metadata saved." });
}

async function relinkMediaAsset(request, env, id, assetId) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  if (!env.GITHUB_TOKEN || !env.GITHUB_OWNER || !env.GITHUB_REPO) {
    return json({ error: "Private media storage is not configured." }, 503);
  }
  const length = Number(request.headers.get("x-file-size") || request.headers.get("content-length") || 0);
  if (!Number.isSafeInteger(length) || length < 1) return json({ error: "A media file with a known size is required." }, 411);
  if (length > MAX_UPLOAD_BYTES) return json({ error: "Each replacement file is limited to 50 MB." }, 413);
  if (!request.body) return json({ error: "The replacement media body is missing." }, 400);
  let filename;
  try { filename = safeFilename(decodeURIComponent(request.headers.get("x-file-name") || "media.bin")); }
  catch (_) { return json({ error: "The replacement filename could not be decoded." }, 400); }
  const extension = fileExtension(filename);
  const mediaType = String(request.headers.get("x-media-type") || "").toLowerCase();
  const allowed = {
    video: new Set([".mp4", ".mov", ".m4v", ".webm", ".mkv"]),
    audio: new Set([".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"]),
    image: new Set([".jpg", ".jpeg", ".png", ".webp"])
  };
  if (!allowed[mediaType] || !allowed[mediaType].has(extension)) return json({ error: "Unsupported replacement media type or extension." }, 415);
  const expectedRevision = Number(request.headers.get("x-expected-revision"));
  if (!Number.isSafeInteger(expectedRevision) || expectedRevision < 1) return json({ error: "A valid expected project revision is required." }, 400);
  const durationHeader = request.headers.get("x-media-duration-us");
  let durationUs = null;
  if (durationHeader) {
    durationUs = Number(durationHeader);
    if (!Number.isSafeInteger(durationUs) || durationUs < 1) return json({ error: "Replacement duration must be a positive integer." }, 400);
  }
  const row = await env.DB.prepare(
    "SELECT status,release_id,input_asset_id,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json FROM jobs WHERE id=? AND job_type='project'"
  ).bind(id).first();
  if (!row) return json({ error: "Project not found." }, 404);
  if (!["completed", "failed"].includes(row.status) || !row.project_json || row.pending_plan_json) {
    return json({ error: "Wait until the project is idle before relinking media." }, 409);
  }
  if (Number(row.project_revision) !== expectedRevision) return json({ error: "Project revision conflict. Reload before relinking." }, 409);
  const checkpoint = await verifyCheckpoint(env, row, id);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  const project = checkpoint.project;
  const history = checkpoint.history;
  const asset = (project.assets || []).find(item => item.id === assetId);
  if (!asset) return json({ error: "Media asset not found." }, 404);
  if (asset.media_type !== mediaType) return json({ error: "The replacement file must be the same media type as the missing asset." }, 415);
  const existingBytes = project.assets.reduce((total, item) =>
    total + (Number.isSafeInteger(Number(item.size_bytes)) ? Number(item.size_bytes) : 0), 0);
  const oldBytes = Number(asset.size_bytes || 0);
  if (existingBytes - oldBytes + length > MAX_PROJECT_MEDIA_BYTES) {
    return json({ error: "Project media storage is limited to 200 MB total." }, 413);
  }
  if (!Array.isArray(history.undo) || !Array.isArray(history.redo)) return json({ error: "Saved project history is invalid." }, 500);
  const assetIdNew = "relinked-" + crypto.randomUUID().replace(/-/g, "").slice(0, 16);
  const storageKey = assetIdNew + extension;
  let newReleaseAssetId = null;
  try {
    let uploadBody = request.body;
    let uploadContentType = request.headers.get("content-type") || "application/octet-stream";
    if (mediaType === "image") {
      const bytes = new Uint8Array(await request.arrayBuffer());
      if (bytes.length !== length) throw new Error("Replacement image size does not match its declared size.");
      inspectStaticStickerImage(bytes, extension, uploadContentType);
      uploadBody = new Response(bytes).body;
      uploadContentType = uploadContentType.split(";")[0].trim().toLowerCase();
    }
    const uploaded = await uploadReleaseAsset(
      env, { id: row.release_id }, assetIdNew + "-" + filename, uploadBody,
      uploadContentType, length
    );
    newReleaseAssetId = Number(uploaded.id);
    if (!Number.isSafeInteger(newReleaseAssetId) || newReleaseAssetId < 1) throw new Error("GitHub returned an invalid replacement asset ID.");
    const oldReleaseAssetId = Number(asset.release_asset_id || 0);
    const snapshot = JSON.parse(JSON.stringify(project));
    snapshot.revision = expectedRevision;
    history.undo.push(snapshot);
    history.undo = history.undo.slice(-10);
    history.redo = [];
    asset.file_name = filename;
    asset.storage_key = storageKey;
    asset.size_bytes = length;
    asset.release_asset_id = newReleaseAssetId;
    delete asset.thumbnail_data_url;
    delete asset.waveform;
    if (durationUs !== null) asset.duration_us = durationUs;
    else delete asset.duration_us;
    project.revision = expectedRevision + 1;
    const nextInputAssetId = assetId === "source-video" ? newReleaseAssetId : row.input_asset_id;
    const projectJson = JSON.stringify(project);
    const historyJson = JSON.stringify(history);
    const projectDigest = await sha256Hex(projectJson);
    const historyDigest = await sha256Hex(historyJson);
    const update = await env.DB.prepare(
      "UPDATE jobs SET project_json=?,project_revision=?,history_state_json=?,project_checkpoint_sha256=?,history_state_sha256=?,input_asset_id=?,updated_at=? WHERE id=? AND job_type='project' AND status IN ('completed','failed') AND project_revision=? AND project_checkpoint_sha256=? AND history_state_sha256=? AND pending_plan_json IS NULL"
    ).bind(projectJson, project.revision, historyJson, projectDigest, historyDigest, nextInputAssetId, new Date().toISOString(), id, expectedRevision, checkpoint.project_digest, checkpoint.history_digest).run();
    if (!update.meta?.changes) throw new Error("The project changed during relinking. Reload and retry.");
    if (oldReleaseAssetId > 0 && oldReleaseAssetId !== newReleaseAssetId) {
      try { await githubRequest(env, "/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO + "/releases/assets/" + oldReleaseAssetId, { method: "DELETE" }); } catch (_) {}
    }
    return json({ asset, project_revision: project.revision, message: "Media relinked. All clips still reference the same project asset." });
  } catch (error) {
    if (newReleaseAssetId) {
      try { await githubRequest(env, "/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO + "/releases/assets/" + newReleaseAssetId, { method: "DELETE" }); } catch (_) {}
    }
    return json({ error: "Media relink failed: " + error.message.slice(0, 350) }, 502);
  }
}

async function getAssetUrl(request, env, id, assetId) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  if (!env.GITHUB_TOKEN || !env.GITHUB_OWNER || !env.GITHUB_REPO) {
    return json({ error: "Private media storage is not configured." }, 503);
  }
  const row = await env.DB.prepare(
    "SELECT input_asset_id,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256 FROM jobs WHERE id=? AND job_type='project'"
  ).bind(id).first();
  if (!row) return json({ error: "Job not found." }, 404);
  const checkpoint = row.project_json ? await verifyCheckpoint(env, row, id) : null;
  if (checkpoint && !checkpoint.ok) return json({ error: checkpoint.error }, 409);
  let releaseAssetId = null;
  if (assetId === "source-video") {
    releaseAssetId = row.input_asset_id;
  } else if (checkpoint) {
    const project = checkpoint.project;
    const asset = (project.assets || []).find(item => item.id === assetId);
    if (!asset) return json({ error: "Media asset not found." }, 404);
    releaseAssetId = asset.release_asset_id;
  }
  if (!Number.isSafeInteger(Number(releaseAssetId)) || Number(releaseAssetId) < 1) {
    return json({ error: "This media asset has not been saved to private storage yet." }, 409);
  }
  const repositoryEndpoint = "https://api.github.com/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO;
  const repositoryResponse = await fetch(repositoryEndpoint, {
    headers: {
      authorization: "Bearer " + env.GITHUB_TOKEN,
      accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "independent-video-editor"
    }
  });
  if (!repositoryResponse.ok) {
    return json({ error: "Could not verify private media repository visibility." }, 503);
  }
  let repository;
  try { repository = await repositoryResponse.json(); }
  catch (_) { return json({ error: "Private media repository metadata was invalid." }, 503); }
  if (repository.private !== true) {
    return json({ error: "Private media storage must be a private GitHub repository." }, 503);
  }
  const endpoint = "https://api.github.com/repos/" + env.GITHUB_OWNER + "/" + env.GITHUB_REPO +
    "/releases/assets/" + Number(releaseAssetId);
  const response = await fetch(endpoint, {
    headers: {
      authorization: "Bearer " + env.GITHUB_TOKEN,
      accept: "application/octet-stream",
      "x-github-api-version": "2022-11-28",
      "user-agent": "independent-video-editor"
    },
    redirect: "manual"
  });
  if ([301, 302, 303, 307, 308].includes(response.status)) {
    const location = response.headers.get("location");
    if (!location) return json({ error: "GitHub did not provide a media preview location." }, 502);
    return json({ source_url: location, expires_soon: true }, 200);
  }
  return json({ error: "Could not create a private media preview (HTTP " + response.status + ")." }, 502);
}

async function getSourceUrl(request, env, id) {
  return getAssetUrl(request, env, id, "source-video");
}

async function queueManualEdit(request, env, id) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  if (!env.GITHUB_TOKEN) return json({ error: "The cloud render token is not configured." }, 503);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
  const expectedRevision = Number(body.expected_revision);
  const calls = body.tool_calls;
  if (!Number.isInteger(expectedRevision) || expectedRevision < 1) {
    return json({ error: "Load the project and send its current revision before editing." }, 400);
  }
  if (!Array.isArray(calls) || calls.length < 1 || calls.length > 20) {
    return json({ error: "Send between 1 and 20 registered editing operations." }, 400);
  }
  if (calls.some(call => !call || typeof call !== "object" || Array.isArray(call) ||
      typeof call.name !== "string" || !call.arguments || typeof call.arguments !== "object" ||
      Array.isArray(call.arguments) || Object.keys(call).some(key => !["name", "arguments"].includes(key)))) {
    return json({ error: "Each operation must contain only a tool name and an arguments object." }, 400);
  }
  const analysisOnlyTools = new Set([
    "transcript.review_silence", "transcript.search", "transcript.propose_cut",
    "audio.detect_beats"
  ]);
  const analysisOnly = calls.length === 1 && analysisOnlyTools.has(calls[0].name);
  const readOnly = new Set([
    "project.inspect", "media.list", "quality.inspect_media",
    "audio.analyze_media", "media.detect_scenes", "render.export",
    ...analysisOnlyTools
  ]);
  if (calls.some(call => readOnly.has(call.name) &&
      !(analysisOnly && analysisOnlyTools.has(call.name)))) {
    return json({ error: "This endpoint accepts editing operations only; inspection and export are handled separately." }, 400);
  }
  const needsApproval = new Set([
    "timeline.delete_clip", "timeline.ripple_delete_clip", "timeline.remove_track",
    "transcript.apply_cut", "transcript.apply_silence_cut"
  ]);
  const required = [...new Set(calls.filter(call => needsApproval.has(call.name)).map(call => call.name))].sort();
  const supplied = Array.isArray(body.confirmed_tools) ? [...new Set(body.confirmed_tools)].sort() : [];
  if (required.length !== supplied.length || required.some(name => !supplied.includes(name)) ||
      supplied.some(name => !needsApproval.has(name))) {
    return json({
      error: required.length
        ? "Confirm the destructive operation in Studio before applying it."
        : "Unexpected destructive-operation confirmation was supplied.",
      required_confirmations: required
    }, 409);
  }
  const row = await env.DB.prepare(
    "SELECT status,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json FROM jobs WHERE id=? AND job_type='project'"
  ).bind(id).first();
  if (!row) return json({ error: "Job not found." }, 404);
  if (!["completed", "failed"].includes(row.status) || !row.project_json) {
    return json({ error: "Wait for the current edit to stop and load a saved project checkpoint before editing." }, 409);
  }
  if (row.pending_plan_json) return json({ error: "Resolve the pending edit before starting a manual operation." }, 409);
  const checkpoint = await verifyCheckpoint(env, row, id);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  if (Number(row.project_revision) !== expectedRevision) {
    return json({ error: "Project revision conflict. Reload the project before editing.", current_revision: row.project_revision }, 409);
  }
  const pending = {
    mode: "manual",
    summary: analysisOnly
      ? (calls[0].name === "audio.detect_beats" ? "Review local beat candidates." : "Review the selected timed transcript.")
      : "Apply direct Studio editing operations.",
    tool_calls: calls
  };
  const update = await env.DB.prepare(
    "UPDATE jobs SET status='queued',message='Direct Studio operation queued.',instruction='Apply the manually selected Studio operation.',ai_status='queued',pending_plan_json=?,confirmed_tools_json=?,analysis_result_json=NULL,updated_at=? WHERE id=? AND job_type='project' AND status IN ('completed','failed') AND project_revision=? AND project_checkpoint_sha256=? AND history_state_sha256=? AND pending_plan_json IS NULL"
  ).bind(
    JSON.stringify(pending), JSON.stringify(supplied), new Date().toISOString(), id, expectedRevision,
    checkpoint.project_digest, checkpoint.history_digest
  ).run();
  if (!update.meta?.changes) return json({ error: "The project changed or another edit started. Reload and try again." }, 409);
  try {
    await dispatchRender(env, id);
  } catch (error) {
    await env.DB.prepare("UPDATE jobs SET status='failed',ai_status='error',message=?,updated_at=? WHERE id=? AND job_type='project'")
      .bind("Could not start Studio edit: " + error.message.slice(0, 350), new Date().toISOString(), id).run();
    return json({ error: "The Studio edit could not be queued. " + error.message }, 502);
  }
  return json({ job_id: id, status: "queued", message: analysisOnly
    ? (calls[0].name === "audio.detect_beats"
      ? "Local beat analysis queued. Results will be returned without rendering a new video."
      : "Transcript review queued. Results will be returned without rendering a new video.")
    : "Studio edit queued. The cloud editor will apply it and save a new project revision." }, 202);
}

async function requestAiEdit(request, env, id) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  if (!env.GITHUB_TOKEN) return json({ error: "The cloud render token is not configured." }, 503);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
  const instruction = cleanText(body.instruction, 4000), expectedRevision = Number(body.expected_revision);
  if (!instruction) return json({ error: "Describe the edit you want." }, 400);
  if (!Number.isInteger(expectedRevision) || expectedRevision < 1) return json({ error: "A valid expected_revision is required. Load the project before editing." }, 400);
  const row = await env.DB.prepare("SELECT status,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,ai_status,pending_plan_json FROM jobs WHERE id=? AND job_type='project'").bind(id).first();
  if (!row) return json({ error: "Job not found." }, 404);
  if (!row.project_json) return json({ error: "The project is not ready for another AI edit." }, 409);
  if (!["completed", "failed"].includes(row.status)) return json({ error: "Wait for the current edit to stop before starting another edit." }, 409);
  if (row.ai_status === "awaiting_confirmation" || row.pending_plan_json) return json({ error: "Approve or reject the pending AI plan before requesting another edit." }, 409);
  const checkpoint = await verifyCheckpoint(env, row, id);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  if (Number(row.project_revision) !== expectedRevision) return json({ error: "Project revision conflict. Reload the project before editing.", current_revision: row.project_revision }, 409);
  const update = await env.DB.prepare("UPDATE jobs SET status='queued',message=?,instruction=?,ai_status='queued',pending_plan_json=NULL,confirmed_tools_json='[]',updated_at=? WHERE id=? AND job_type='project' AND project_revision=? AND project_checkpoint_sha256=? AND history_state_sha256=? AND pending_plan_json IS NULL")
    .bind("A new AI edit has been queued.", instruction, new Date().toISOString(), id,
      expectedRevision, checkpoint.project_digest, checkpoint.history_digest).run();
  if (!update.meta?.changes) return json({ error: "The project changed during integrity verification. Reload and try again." }, 409);
  try { await dispatchRender(env, id); }
  catch (error) {
    await env.DB.prepare("UPDATE jobs SET status='failed',ai_status='error',message=?,updated_at=? WHERE id=? AND job_type='project'").bind("Could not start AI edit: " + error.message.slice(0, 350), new Date().toISOString(), id).run();
    return json({ error: "The AI edit could not be queued. " + error.message }, 502);
  }
  return json({ job_id: id, status: "queued", message: "AI edit queued." }, 202);
}

async function confirmAiEdit(request, env, id) {
  if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
  const row = await env.DB.prepare("SELECT status,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json FROM jobs WHERE id=? AND job_type='project'").bind(id).first();
  if (!row) return json({ error: "Job not found." }, 404);
  if (row.status !== "running" || !row.pending_plan_json) return json({ error: "There is no pending AI edit awaiting approval." }, 409);
  const checkpoint = await verifyCheckpoint(env, row, id);
  if (!checkpoint.ok) return json({ error: checkpoint.error }, 409);
  const expectedRevision = Number(body.expected_revision);
  if (!Number.isInteger(expectedRevision) || expectedRevision !== Number(row.project_revision)) return json({ error: "Project revision changed. Reload before approving this plan." }, 409);
  const plan = JSON.parse(row.pending_plan_json);
  const required = Array.isArray(plan.required_confirmations) ? [...new Set(plan.required_confirmations)] : [];
  const supplied = Array.isArray(body.confirmed_tools) ? [...new Set(body.confirmed_tools)] : [];
  if (!required.length || required.length !== supplied.length || required.some(name => !supplied.includes(name))) return json({ error: "Approval must match every operation listed in the pending plan." }, 400);
  const permitted = new Set(["timeline.delete_clip", "timeline.ripple_delete_clip", "timeline.remove_track", "transcript.apply_cut", "transcript.apply_silence_cut"]);
  if (supplied.some(name => !permitted.has(name))) return json({ error: "The pending plan requested an unsupported approval." }, 400);
  const update = await env.DB.prepare("UPDATE jobs SET status='queued',message='Approved AI edit queued for execution.',ai_status='queued',confirmed_tools_json=?,updated_at=? WHERE id=? AND job_type='project' AND project_revision=? AND project_checkpoint_sha256=? AND history_state_sha256=? AND pending_plan_json IS NOT NULL")
    .bind(JSON.stringify(supplied), new Date().toISOString(), id,
      expectedRevision, checkpoint.project_digest, checkpoint.history_digest).run();
  if (!update.meta?.changes) return json({ error: "The project changed during approval. Reload and try again." }, 409);
  try { await dispatchRender(env, id); }
  catch (error) {
    await env.DB.prepare("UPDATE jobs SET status='failed',ai_status='error',message=?,updated_at=? WHERE id=? AND job_type='project'").bind("Could not restart approved AI edit: " + error.message.slice(0, 350), new Date().toISOString(), id).run();
    return json({ error: "The approved AI edit could not be queued. " + error.message }, 502);
  }
  return json({ job_id: id, status: "queued", message: "Approved edit queued." }, 202);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;
    try {
      if (request.method === "GET" && path === "/api/health") {
        return json({ ok: true, service: "independent-video-editor", version: "0.2.0" });
      }
      if (path === "/api/v1/projects" && request.method === "GET") return await listProjects(request, env);
      const projectManagerMatch = path.match(/^\/api\/v1\/projects\/([a-f0-9]{32})$/);
      if (projectManagerMatch && request.method === "PATCH") return await renameProject(request, env, projectManagerMatch[1]);
      if (path === "/api/v1/jobs" && request.method === "POST") {
        if (!authorized(request, env)) return json({ error: "Unauthorized. Enter your app/API token." }, 401);
        return await createJob(request, env);
      }
      if (path === "/api/v1/skills" && request.method === "GET") {
        if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
        return json({ skills: await listSkills(env) });
      }
      if (path === "/api/v1/skills/import" && request.method === "POST") {
        if (!authorized(request, env)) return json({ error: "Unauthorized." }, 401);
        let body;
        try { body = await request.json(); } catch (_) { return json({ error: "Send valid JSON." }, 400); }
        let skill;
        try { skill = validateSkill(body.skill); }
        catch (error) { return json({ error: error.message }, 400); }
        return await saveSkill(env, skill);
      }
      if (path === "/api/v1/skills/generate" && request.method === "POST") {
        return await generateSkill(request, env);
      }
      const exportCollectionMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/exports$/);
      if (exportCollectionMatch && request.method === "GET") return await listExports(request, env, exportCollectionMatch[1]);
      if (exportCollectionMatch && request.method === "POST") return await createExport(request, env, exportCollectionMatch[1]);
      const exportDownloadMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/exports\/([a-f0-9]{32})\/download$/);
      if (exportDownloadMatch && request.method === "GET") return await downloadExport(request, env, exportDownloadMatch[1], exportDownloadMatch[2]);
      const exportRetryMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/exports\/([a-f0-9]{32})\/retry$/);
      if (exportRetryMatch && request.method === "POST") return await retryExport(request, env, exportRetryMatch[1], exportRetryMatch[2]);
      const jobMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})$/);
      if (jobMatch && request.method === "GET") return await getJob(request, env, jobMatch[1]);
      const downloadMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/download$/);
      if (downloadMatch && request.method === "GET") return await downloadJob(request, env, downloadMatch[1]);
      const mediaImportMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/assets$/);
      if (mediaImportMatch && request.method === "POST") return await importMediaAsset(request, env, mediaImportMatch[1]);
      const previewMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/assets\/([A-Za-z0-9_-]{1,64})\/preview$/);
      if (previewMatch && request.method === "POST") return await updateMediaPreview(request, env, previewMatch[1], previewMatch[2]);
      const relinkMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/assets\/([A-Za-z0-9_-]{1,64})\/relink$/);
      if (relinkMatch && request.method === "PUT") return await relinkMediaAsset(request, env, relinkMatch[1], relinkMatch[2]);
      const sourceUrlMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/source-url$/);
      if (sourceUrlMatch && request.method === "GET") return await getSourceUrl(request, env, sourceUrlMatch[1]);
      const assetUrlMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/assets\/([A-Za-z0-9_-]{1,64})\/url$/);
      if (assetUrlMatch && request.method === "GET") return await getAssetUrl(request, env, assetUrlMatch[1], assetUrlMatch[2]);
      const manualEditMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/manual-edit$/);
      if (manualEditMatch && request.method === "POST") return await queueManualEdit(request, env, manualEditMatch[1]);
      const projectMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/project$/);
      if (projectMatch && request.method === "GET") return await getProject(request, env, projectMatch[1]);
      const confirmEditMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/ai-edit\/confirm$/);
      if (confirmEditMatch && request.method === "POST") return await confirmAiEdit(request, env, confirmEditMatch[1]);
      const aiEditMatch = path.match(/^\/api\/v1\/jobs\/([a-f0-9]{32})\/ai-edit$/);
      if (aiEditMatch && request.method === "POST") return await requestAiEdit(request, env, aiEditMatch[1]);
      const internalMatch = path.match(/^\/api\/internal\/jobs\/([a-f0-9]{32})$/);
      if (internalMatch && request.method === "GET") return await internalJob(request, env, internalMatch[1]);
      if (internalMatch && request.method === "POST") return await internalCallback(request, env, internalMatch[1]);
      if (path.startsWith("/api/")) return json({ error: "Not found." }, 404);
      return env.ASSETS.fetch(request);
    } catch (error) {
      console.error("Worker request failed:", error?.message || String(error));
      return json({ error: "Request failed: " + cleanText(error?.message || error, 400) }, 500);
    }
  }
};

export { inspectStaticStickerImage, inspectCubeLut };
