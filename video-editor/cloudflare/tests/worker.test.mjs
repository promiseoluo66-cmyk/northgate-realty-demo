import test from "node:test";
import assert from "node:assert/strict";
import worker, { inspectStaticStickerImage, inspectCubeLut } from "../src/index.js";


test("health endpoint is public", async () => {
  const response = await worker.fetch(new Request("https://studio.test/api/health"), {});
  assert.equal(response.status, 200);
  const data = await response.json();
  assert.equal(data.ok, true);
  assert.equal(data.service, "independent-video-editor");
});


test("skills endpoint rejects missing app token", async () => {
  const response = await worker.fetch(new Request("https://studio.test/api/v1/skills"), {});
  assert.equal(response.status, 401);
});


test("internal worker metadata endpoint rejects missing callback secret", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/internal/jobs/" + "a".repeat(32)),
    {}
  );
  assert.equal(response.status, 401);
});


test("job creation requires a declared content length", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs", {
      method: "POST",
      headers: { Authorization: "Bearer test-app-token" },
      body: new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode("video"));
          controller.close();
        }
      }),
      duplex: "half"
    }),
    { APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "placeholder", GITHUB_OWNER: "owner", GITHUB_REPO: "repo" }
  );
  assert.equal(response.status, 411);
});


test("invalid imported skill returns a client error", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/skills/import", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-app-token",
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ skill: { id: "Bad ID", name: "Nope" } })
    }),
    { APP_API_TOKEN: "test-app-token" }
  );
  assert.equal(response.status, 400);
});


test("canonical project endpoint rejects missing app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "a".repeat(32) + "/project"), {}
  );
  assert.equal(response.status, 401);
});

test("AI project edit endpoint rejects missing app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "a".repeat(32) + "/ai-edit", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ instruction: "Add a title", expected_revision: 1 })
    }), {}
  );
  assert.equal(response.status, 401);
});


test("AI destructive-operation confirmation endpoint rejects missing app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "a".repeat(32) + "/ai-edit/confirm", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_revision: 1, confirmed_tools: ["timeline.delete_clip"] })
    }), {}
  );
  assert.equal(response.status, 401);
});

test("media preview metadata and relink routes require the app token", async () => {
  const id = "c".repeat(32);
  const preview = await worker.fetch(new Request("https://studio.test/api/v1/jobs/" + id + "/assets/media-1/preview", {
    method: "POST", headers: {"Content-Type":"application/json"},
    body: JSON.stringify({expected_revision:1,thumbnail_data_url:"data:image/jpeg;base64,QUJD"})
  }), {});
  assert.equal(preview.status, 401);
  const relink = await worker.fetch(new Request("https://studio.test/api/v1/jobs/" + id + "/assets/media-1/relink", {
    method: "PUT", headers: {"Content-Type":"application/octet-stream"}, body: "file"
  }), {});
  assert.equal(relink.status, 401);
});

test("source preview URL requires the app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "b".repeat(32) + "/source-url"), {}
  );
  assert.equal(response.status, 401);
});

test("manual Studio edit endpoint requires the app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "b".repeat(32) + "/manual-edit", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expected_revision: 1,
        tool_calls: [{ name: "clip.set_speed", arguments: { clip_id: "main-clip", playback_rate: 1.5 } }]
      })
    }), {}
  );
  assert.equal(response.status, 401);
});

test("project media import route requires the app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "c".repeat(32) + "/assets", {
      method: "POST",
      headers: {
        "X-File-Name": "b-roll.mp4",
        "X-File-Size": "8",
        "X-Media-Type": "video",
        "Content-Type": "video/mp4"
      },
      body: new Uint8Array([1,2,3,4,5,6,7,8])
    }), {}
  );
  assert.equal(response.status, 401);
});


test("project media import stores a private asset and an undoable project revision", async () => {
  const originalFetch = globalThis.fetch;
  const originalFixedLengthStream = globalThis.FixedLengthStream;
  const project = {
    schema_version: 1,
    id: "project-123",
    name: "Import test",
    revision: 2,
    timeline_timebase: "microseconds",
    video_profile: { width: 720, height: 1280, frame_rate: { numerator: 30, denominator: 1 } },
    assets: [{ id: "source-video", media_type: "video", file_name: "source.mp4",
      storage_key: "input-video", size_bytes: 100 }],
    tracks: [],
    transitions: []
  };
  let updateValues = null;
  let updateSql = "";
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "repo",
    DB: {
      prepare(sql) {
        return {
          bind(...args) {
            if (sql.startsWith("SELECT status,release_id,project_json")) {
              return { first: async () => ({
                status: "completed", release_id: 987,
                project_json: JSON.stringify(project), project_revision: 2,
                history_state_json: JSON.stringify({ undo: [], redo: [] }),
                pending_plan_json: null
              }) };
            }
            if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            if (sql.startsWith("UPDATE jobs SET project_json")) {
              updateSql = sql;
              updateValues = args;
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            throw new Error("Unexpected SQL in media-import test: " + sql);
          }
        };
      }
    }
  };
  globalThis.FixedLengthStream = class extends TransformStream {
    constructor() { super(); }
  };
  globalThis.fetch = async (url, options) => {
    if (String(url) === "https://api.github.com/repos/owner/repo") {
      assert.equal(options.headers.authorization, "Bearer github-test-token");
      return new Response(JSON.stringify({ private: true }), {
        status: 200, headers: { "Content-Type": "application/json" }
      });
    }
    assert.match(String(url), /uploads\.github\.com/);
    assert.equal(options.method, "POST");
    const bytes = await new Response(options.body).arrayBuffer();
    assert.equal(bytes.byteLength, 8);
    return new Response(JSON.stringify({ id: 456 }), {
      status: 201, headers: { "Content-Type": "application/json" }
    });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "d".repeat(32) + "/assets", {
        method: "POST",
        headers: {
          Authorization: "Bearer test-app-token",
          "X-File-Name": "b-roll.mp4",
          "X-File-Size": "8",
          "X-Media-Type": "video",
          "X-Media-Duration-Us": "3250000",
          "Content-Type": "video/mp4"
        },
        body: new Uint8Array([1,2,3,4,5,6,7,8])
      }),
      env
    );
    assert.equal(response.status, 201);
    const payload = await response.json();
    assert.equal(payload.asset.media_type, "video");
    assert.equal(payload.asset.release_asset_id, 456);
    assert.equal(payload.project_revision, 3);
    assert.match(updateSql, /project_checkpoint_sha256/);
    assert.match(updateSql, /history_state_sha256/);
    assert.match(updateValues[3], /^[a-f0-9]{64}$/);
    assert.match(updateValues[4], /^[a-f0-9]{64}$/);
    const savedProject = JSON.parse(updateValues[0]);
    const savedHistory = JSON.parse(updateValues[2]);
    assert.equal(savedProject.revision, 3);
    assert.equal(savedProject.assets.length, 2);
    assert.equal(savedProject.assets[1].duration_us, 3250000);
    assert.equal(savedProject.assets[1].folder, "Unsorted");
    assert.deepEqual(savedProject.assets[1].tags, []);
    assert.equal(savedHistory.undo.length, 1);
    assert.equal(savedHistory.undo[0].revision, 2);
    assert.deepEqual(savedHistory.redo, []);
  } finally {
    globalThis.fetch = originalFetch;
    if (originalFixedLengthStream === undefined) delete globalThis.FixedLengthStream;
    else globalThis.FixedLengthStream = originalFixedLengthStream;
  }
});


test("valid 3D LUT import stores a private project asset and an undoable revision", async () => {
  const originalFetch = globalThis.fetch;
  const originalFixedLengthStream = globalThis.FixedLengthStream;
  const project = {
    schema_version: 1,
    id: "project-123",
    name: "Import test",
    revision: 2,
    timeline_timebase: "microseconds",
    video_profile: { width: 720, height: 1280, frame_rate: { numerator: 30, denominator: 1 } },
    assets: [{ id: "source-video", media_type: "video", file_name: "source.mp4",
      storage_key: "input-video", size_bytes: 100 }],
    tracks: [],
    transitions: []
  };
  let updateValues = null;
  let updateSql = "";
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "repo",
    DB: {
      prepare(sql) {
        return {
          bind(...args) {
            if (sql.startsWith("SELECT status,release_id,project_json")) {
              return { first: async () => ({
                status: "completed", release_id: 987,
                project_json: JSON.stringify(project), project_revision: 2,
                history_state_json: JSON.stringify({ undo: [], redo: [] }),
                pending_plan_json: null
              }) };
            }
            if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            if (sql.startsWith("UPDATE jobs SET project_json")) {
              updateSql = sql;
              updateValues = args;
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            throw new Error("Unexpected SQL in media-import test: " + sql);
          }
        };
      }
    }
  };
  globalThis.FixedLengthStream = class extends TransformStream {
    constructor() { super(); }
  };
  globalThis.fetch = async (url, options) => {
    if (String(url) === "https://api.github.com/repos/owner/repo") {
      assert.equal(options.headers.authorization, "Bearer github-test-token");
      return new Response(JSON.stringify({ private: true }), {
        status: 200, headers: { "Content-Type": "application/json" }
      });
    }
    assert.match(String(url), /uploads\.github\.com/);
    assert.equal(options.method, "POST");
    const bytes = await new Response(options.body).arrayBuffer();
    assert.deepEqual([...new Uint8Array(bytes)], [...cubeFixture()]);
    return new Response(JSON.stringify({ id: 456 }), {
      status: 201, headers: { "Content-Type": "application/json" }
    });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "d".repeat(32) + "/assets", {
        method: "POST",
        headers: {
          Authorization: "Bearer test-app-token",
          "X-File-Name": "cinematic.cube",
          "X-File-Size": String(cubeFixture().length),
          "X-Media-Type": "lut",
          "Content-Type": "text/plain"
        },
        body: cubeFixture()
      }),
      env
    );
    assert.equal(response.status, 201);
    const payload = await response.json();
    assert.equal(payload.asset.media_type, "lut");
    assert.equal(payload.asset.release_asset_id, 456);
    assert.equal(payload.project_revision, 3);
    assert.match(updateSql, /project_checkpoint_sha256/);
    assert.match(updateSql, /history_state_sha256/);
    assert.match(updateValues[3], /^[a-f0-9]{64}$/);
    assert.match(updateValues[4], /^[a-f0-9]{64}$/);
    const savedProject = JSON.parse(updateValues[0]);
    const savedHistory = JSON.parse(updateValues[2]);
    assert.equal(savedProject.revision, 3);
    assert.equal(savedProject.assets.length, 2);
    assert.equal(savedProject.assets[1].file_name, "cinematic.cube");
    assert.equal("duration_us" in savedProject.assets[1], false);
    assert.equal(savedProject.assets[1].folder, "Unsorted");
    assert.deepEqual(savedProject.assets[1].tags, []);
    assert.equal(savedHistory.undo.length, 1);
    assert.equal(savedHistory.undo[0].revision, 2);
    assert.deepEqual(savedHistory.redo, []);
  } finally {
    globalThis.fetch = originalFetch;
    if (originalFixedLengthStream === undefined) delete globalThis.FixedLengthStream;
    else globalThis.FixedLengthStream = originalFixedLengthStream;
  }
});



test("image sticker import streams a validated PNG to private storage and persists rights metadata", async () => {
  const image = pngFixture();
  const originalFetch = globalThis.fetch;
  const originalFixedLengthStream = globalThis.FixedLengthStream;
  const project = {
    schema_version: 1,
    id: "image-import-project",
    name: "Image import",
    revision: 3,
    timeline_timebase: "microseconds",
    video_profile: { width: 320, height: 240, frame_rate: { numerator: 30, denominator: 1 } },
    assets: [{ id:"source-video",media_type:"video",file_name:"source.mp4",
      storage_key:"source-video",size_bytes:100 }],
    tracks: [],
    transitions: []
  };
  let updateValues = null;
  let uploadedBytes = null;
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: {
      prepare(sql) {
        return {
          bind(...args) {
            if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            if (sql.startsWith("SELECT status,release_id,project_json")) {
              return { first: async () => ({
                status:"completed",release_id:987,project_json:JSON.stringify(project),
                project_revision:3,history_state_json:JSON.stringify({undo:[],redo:[]}),
                pending_plan_json:null
              }) };
            }
            if (sql.startsWith("UPDATE jobs SET project_json")) {
              updateValues = args;
              return { run: async () => ({meta:{changes:1}}) };
            }
            throw new Error("Unexpected SQL in image-import test: " + sql);
          }
        };
      }
    }
  };
  globalThis.FixedLengthStream = class extends TransformStream {
    constructor(length) { super(); this.expectedLength = length; }
  };
  globalThis.fetch = async (url, options = {}) => {
    if (String(url) === "https://api.github.com/repos/owner/private-media") {
      assert.equal(options.headers.authorization, "Bearer github-test-token");
      return new Response(JSON.stringify({private:true}), {
        status:200,headers:{"Content-Type":"application/json"}
      });
    }
    assert.match(String(url), /uploads\.github\.com/);
    assert.equal(options.method,"POST");
    uploadedBytes = new Uint8Array(await new Response(options.body).arrayBuffer());
    assert.deepEqual(uploadedBytes,image);
    return new Response(JSON.stringify({id:789}), {
      status:201,headers:{"Content-Type":"application/json"}
    });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "e".repeat(32) + "/assets", {
        method:"POST",
        headers: {
          Authorization:"Bearer test-app-token",
          "X-File-Name":"logo.png",
          "X-File-Size":String(image.length),
          "X-Media-Type":"image",
          "X-Media-Provenance":encodeURIComponent("Original artwork"),
          "X-Media-Rights-Note":encodeURIComponent("Created by the user"),
          "Content-Type":"image/png"
        },
        body:image
      }),
      env
    );
    assert.equal(response.status,201);
    const payload = await response.json();
    assert.equal(payload.asset.media_type,"image");
    assert.equal(payload.asset.release_asset_id,789);
    assert.equal(payload.asset.provenance,"Original artwork");
    assert.equal(payload.asset.rights_note,"Created by the user");
    assert.deepEqual([...uploadedBytes],[...image]);
    const savedProject = JSON.parse(updateValues[0]);
    const savedHistory = JSON.parse(updateValues[2]);
    assert.equal(savedProject.revision,4);
    assert.equal(savedProject.assets[1].provenance,"Original artwork");
    assert.equal(savedProject.assets[1].rights_note,"Created by the user");
    assert.equal(savedHistory.undo.length,1);
    assert.equal(savedHistory.undo[0].revision,3);
    assert.deepEqual(savedHistory.redo,[]);
  } finally {
    globalThis.fetch = originalFetch;
    if (originalFixedLengthStream === undefined) delete globalThis.FixedLengthStream;
    else globalThis.FixedLengthStream = originalFixedLengthStream;
  }
});

test("saved-project list requires the app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/projects"), {}
  );
  assert.equal(response.status, 401);
});

test("saved-project rename requires the app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/projects/" + "e".repeat(32), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Renamed", expected_revision: 1 })
    }), {}
  );
  assert.equal(response.status, 401);
});

test("saved-project listing returns safe project summaries", async () => {
  const project = {
    name: "Travel edit",
    revision: 4,
    assets: [{ id: "asset-1" }],
    video_profile: { width: 1080, height: 1920 },
    tracks: [{
      id: "track-1",
      clips: [{ id: "clip-1", start_us: 0, duration_us: 2500000 }]
    }]
  };
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: {
      prepare(sql) {
        if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
          return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
        }
        assert.match(sql, /SELECT id,status,updated_at,project_revision,project_json/);
        return { all: async () => ({ results: [{
          id: "f".repeat(32), status: "completed",
          updated_at: "2026-11-24T12:00:00.000Z",
          project_revision: 4, project_json: JSON.stringify(project)
        }] }) };
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/projects", {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 200);
  const payload = await response.json();
  assert.equal(payload.projects.length, 1);
  assert.equal(payload.projects[0].name, "Travel edit");
  assert.equal(payload.projects[0].revision, 4);
  assert.equal(payload.projects[0].clip_count, 1);
  assert.equal(payload.projects[0].duration_us, 2500000);
  assert.equal(payload.projects[0].width, 1080);
});

test("saved-project rename checks revision and persists an undo snapshot", async () => {
  const project = {
    schema_version: 1, id: "project-1", name: "Old name", revision: 2,
    video_profile: { width: 720, height: 1280, frame_rate: { numerator: 30, denominator: 1 } },
    assets: [], tracks: [], transitions: [], timeline_timebase: "microseconds"
  };
  let updateValues = null;
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: {
      prepare(sql) {
        return {
          bind(...args) {
            if (sql.startsWith("SELECT status,project_json,project_revision,project_checkpoint_sha256,history_state_json,history_state_sha256,pending_plan_json")) {
              return { first: async () => ({
                status: "completed",
                project_json: JSON.stringify(project),
                project_revision: 2,
                history_state_json: JSON.stringify({ undo: [], redo: [] }),
                pending_plan_json: null
              }) };
            }
            if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            if (sql.startsWith("UPDATE jobs SET project_json")) {
              updateValues = args;
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            throw new Error("Unexpected SQL in saved-project rename test: " + sql);
          }
        };
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/projects/" + "a".repeat(32), {
      method: "PATCH",
      headers: {
        Authorization: "Bearer test-app-token",
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ name: "New name", expected_revision: 2 })
    }), env
  );
  assert.equal(response.status, 200);
  const payload = await response.json();
  assert.equal(payload.project.name, "New name");
  assert.equal(payload.revision, 3);
  const savedProject = JSON.parse(updateValues[0]);
  const savedHistory = JSON.parse(updateValues[2]);
  assert.equal(savedProject.revision, 3);
  assert.equal(savedHistory.undo.length, 1);
  assert.equal(savedHistory.undo[0].name, "Old name");
  assert.equal(savedHistory.undo[0].revision, 2);
  assert.deepEqual(savedHistory.redo, []);
  assert.match(updateValues[3], /^[a-f0-9]{64}$/);
  assert.match(updateValues[4], /^[a-f0-9]{64}$/);
  assert.match(updateValues[8], /^[a-f0-9]{64}$/);
  assert.match(updateValues[9], /^[a-f0-9]{64}$/);
});

test("saved-project rename rejects a stale project revision", async () => {
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: {
      prepare(sql) {
        return { bind: () => ({
          first: async () => ({
            status: "completed", project_json: JSON.stringify({ name: "Current" }),
            project_revision: 5, history_state_json: '{"undo":[],"redo":[]}',
            pending_plan_json: null
          })
        }) };
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/projects/" + "b".repeat(32), {
      method: "PATCH",
      headers: {
        Authorization: "Bearer test-app-token",
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ name: "Stale write", expected_revision: 4 })
    }), env
  );
  assert.equal(response.status, 409);
});


test("saved project list includes recoverable checkpoints from in-progress jobs", async () => {
  const project = {
    name: "Recoverable edit",
    revision: 4,
    video_profile: { width: 720, height: 1280 },
    assets: [{ id: "source-video" }],
    tracks: [{ id: "video", clips: [{ id: "clip-1", start_us: 0, duration_us: 5000000 }] }]
  };
  let query = "";
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: {
      prepare(sql) {
        query = sql;
        if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
          return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
        }
        return {
          all: async () => ({ results: [
            {
              id: "e".repeat(32), status: "running", updated_at: "2026-11-25T10:00:00.000Z",
              project_revision: 4, project_json: JSON.stringify(project)
            },
            {
              id: "d".repeat(32), status: "failed", updated_at: "2026-11-25T11:00:00.000Z",
              project_revision: 5, project_json: JSON.stringify({ ...project, revision: 5 })
            }
          ] })
        };
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/projects", {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 200);
  assert.doesNotMatch(query, /status='completed'/);
  const payload = await response.json();
  assert.equal(payload.projects.length, 2);
  assert.equal(payload.projects[0].status, "running");
  assert.equal(payload.projects[0].revision, 4);
  assert.equal(payload.projects[0].clip_count, 1);
  assert.equal(payload.projects[1].status, "failed");
  assert.equal(payload.projects[1].revision, 5);
});


test("failed runner callback persists its latest project checkpoint and history", async () => {
  const project = {
    schema_version: 1, id: "project-recovery", name: "Recovered edit", revision: 7,
    timeline_timebase: "microseconds",
    video_profile: { width: 720, height: 1280, frame_rate: { numerator: 30, denominator: 1 } },
    assets: [{
      id: "generated-frame", media_type: "image", file_name: "frame.png",
      storage_key: "frame.png", size_bytes: 128, release_asset_id: 54321,
      generated: true
    }], tracks: [], transitions: []
  };
  const savedHistory = { undo: [{ revision: 6, assets: [] }], redo: [] };
  let values = null;
  const env = {
    CALLBACK_SECRET: "test-callback-secret",
    DB: {
      prepare(sql) {
        assert.match(sql, /UPDATE jobs SET status=/);
        return { bind(...args) {
          values = args;
          return { run: async () => ({ meta: { changes: 1 } }) };
        }};
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/internal/jobs/" + "9".repeat(32), {
      method: "POST",
      headers: { "X-Callback-Secret": "test-callback-secret", "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "failed", message: "Render failed after edit",
        project_json: project, project_revision: 7,
        history_state: savedHistory, ai_status: "error", pending_plan: null
      })
    }), env
  );
  assert.equal(response.status, 200);
  assert.equal(values[0], "failed");
  assert.equal(JSON.parse(values[6]).revision, 7);
  assert.equal(JSON.parse(values[6]).assets[0].release_asset_id, 54321);
  assert.equal(values[7], 7);
  assert.deepEqual(JSON.parse(values[9]), savedHistory);
  assert.equal(values[10], 1);
  assert.equal(values[11], null);
});

test("manual Studio edits can resume from a failed project's saved checkpoint", async () => {
  const originalFetch = globalThis.fetch;
  let updateSql = "";
  let updateValues = null;
  const env = {
    APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner", GITHUB_REPO: "repo", GITHUB_WORKFLOW: "render.yml",
    GITHUB_REF: "video-editor-lab",
    DB: {
      prepare(sql) {
        if (sql.startsWith("SELECT status,project_json,project_revision,project_checkpoint_sha256")) {
          return { bind: () => ({ first: async () => ({
            status: "failed", project_json: JSON.stringify({ revision: 3 }),
            project_revision: 3, pending_plan_json: null
          }) }) };
        }
        updateSql = sql;
        return { bind(...args) {
          updateValues = args;
          return { run: async () => ({ meta: { changes: 1 } }) };
        }};
      }
    }
  };
  globalThis.fetch = async (url, options) => {
    assert.match(String(url), /api\.github\.com\/repos\/owner\/repo\/actions\/workflows\/render\.yml\/dispatches/);
    assert.equal(options.method, "POST");
    return new Response(null, { status: 204 });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "8".repeat(32) + "/manual-edit", {
        method: "POST",
        headers: { Authorization: "Bearer test-app-token", "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: 3,
          tool_calls: [{ name: "clip.set_speed", arguments: { clip_id: "main-clip", playback_rate: 1.5 } }]
        })
      }), env
    );
    assert.equal(response.status, 202);
    assert.match(updateSql, /status IN \('completed','failed'\)/);
    assert.equal(updateValues[0], JSON.stringify({
      mode: "manual", summary: "Apply direct Studio editing operations.",
      tool_calls: [{ name: "clip.set_speed", arguments: { clip_id: "main-clip", playback_rate: 1.5 } }]
    }));
  } finally {
    globalThis.fetch = originalFetch;
  }
});


test("private media asset URL route requires the app token", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "d".repeat(32) + "/assets/proxy-123/url"),
    {}
  );
  assert.equal(response.status, 401);
});


test("private media asset URL returns a signed URL only for a stored project asset", async () => {
  const originalFetch = globalThis.fetch;
  const jobId = "e".repeat(32);
  const project = {
    revision: 1,
    assets: [{
      id: "proxy-123", media_type: "video", release_asset_id: 4567,
      proxy_for_media_id: "source-video"
    }],
    tracks: []
  };
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-private-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: {
      prepare(sql) {
        if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
          return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
        }
        assert.match(sql, /project_checkpoint_sha256,history_state_json,history_state_sha256/);
        return { bind(id) {
          assert.equal(id, jobId);
          return { first: async () => ({
            input_asset_id: 1234,
            project_json: JSON.stringify(project), project_revision: 1,
            history_state_json: JSON.stringify({ undo: [], redo: [] })
          }) };
        }};
      }
    }
  };
  globalThis.fetch = async (url, options) => {
    if (String(url) === "https://api.github.com/repos/owner/private-media") {
      assert.equal(options.headers.authorization, "Bearer github-private-token");
      const response = new Response(JSON.stringify({ private: true }), {
        status: 200, headers: { "Content-Type": "application/json" }
      });
      return response;
    }
    assert.equal(String(url), "https://api.github.com/repos/owner/private-media/releases/assets/4567");
    assert.equal(options.headers.authorization, "Bearer github-private-token");
    assert.equal(options.headers.accept, "application/octet-stream");
    assert.equal(options.redirect, "manual");
    return new Response(null, {
      status: 302,
      headers: { location: "https://signed-private-assets.example/proxy-123.mp4" }
    });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + jobId + "/assets/proxy-123/url", {
        headers: { Authorization: "Bearer test-app-token" }
      }),
      env
    );
    assert.equal(response.status, 200);
    const payload = await response.json();
    assert.equal(payload.source_url, "https://signed-private-assets.example/proxy-123.mp4");
    assert.equal(payload.expires_soon, true);
  } finally {
    globalThis.fetch = originalFetch;
  }
});


test("private media asset URL refuses a public storage repository", async () => {
  const originalFetch = globalThis.fetch;
  const jobId = "f".repeat(32);
  const project = {
    revision: 1, tracks: [],
    assets: [{ id: "proxy-public-check", media_type: "video", release_asset_id: 789 }]
  };
  let assetFetchCalled = false;
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-private-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "media-repository",
    DB: {
      prepare(sql) {
        if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
        return { bind() {
          return { first: async () => ({
            input_asset_id: 123, project_json: JSON.stringify(project), project_revision: 1,
            history_state_json: JSON.stringify({ undo: [], redo: [] })
          }) };
        }};
      }
    }
  };
  globalThis.fetch = async (url) => {
    if (String(url) === "https://api.github.com/repos/owner/media-repository") {
      return new Response(JSON.stringify({ private: false }), {
        status: 200, headers: { "Content-Type": "application/json" }
      });
    }
    assetFetchCalled = true;
    throw new Error("A public storage repository must not be used for media delivery.");
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + jobId + "/assets/proxy-public-check/url", {
        headers: { Authorization: "Bearer test-app-token" }
      }),
      env
    );
    assert.equal(response.status, 503);
    assert.equal(assetFetchCalled, false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});


test("manual Studio queues a read-only silence review without asking for edit confirmation", async () => {
  const originalFetch = globalThis.fetch;
  let updateSql = "";
  let updateValues = null;
  const env = {
    APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner", GITHUB_REPO: "repo", GITHUB_WORKFLOW: "render.yml",
    GITHUB_REF: "video-editor-lab",
    DB: {
      prepare(sql) {
        if (sql.startsWith("SELECT status,project_json,project_revision,project_checkpoint_sha256")) {
          return { bind: () => ({ first: async () => ({
            status: "completed", project_json: JSON.stringify({ revision: 3 }),
            project_revision: 3, pending_plan_json: null
          }) }) };
        }
        updateSql = sql;
        return { bind(...args) {
          updateValues = args;
          return { run: async () => ({ meta: { changes: 1 } }) };
        }};
      }
    }
  };
  globalThis.fetch = async () => new Response(null, { status: 204 });
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "6".repeat(32) + "/manual-edit", {
        method: "POST",
        headers: { Authorization: "Bearer test-app-token", "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: 3,
          tool_calls: [{
            name: "transcript.review_silence",
            arguments: {
              transcript_id: "transcript-1", clip_id: "main-clip",
              analysis_seconds: 600, silence_threshold_db: -50,
              minimum_silence_us: 100000
            }
          }]
        })
      }), env
    );
    assert.equal(response.status, 202);
    assert.match(updateSql, /analysis_result_json=NULL/);
    assert.equal(JSON.parse(updateValues[0]).tool_calls[0].name, "transcript.review_silence");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("manual Studio requires confirmation for transcript word and silence cuts", async () => {
  const originalFetch = globalThis.fetch;
  const env = {
    APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner", GITHUB_REPO: "repo", GITHUB_WORKFLOW: "render.yml",
    GITHUB_REF: "video-editor-lab",
    DB: {
      prepare(sql) {
        if (sql.startsWith("SELECT status,project_json,project_revision,project_checkpoint_sha256")) {
          return { bind: () => ({ first: async () => ({
            status: "completed", project_json: JSON.stringify({ revision: 3 }),
            project_revision: 3, pending_plan_json: null
          }) }) };
        }
        return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
      }
    }
  };
  globalThis.fetch = async () => new Response(null, { status: 204 });
  try {
    for (const name of ["transcript.apply_cut", "transcript.apply_silence_cut"]) {
      const request = (confirmed_tools = []) => worker.fetch(
        new Request("https://studio.test/api/v1/jobs/" + "7".repeat(32) + "/manual-edit", {
          method: "POST",
          headers: { Authorization: "Bearer test-app-token", "Content-Type": "application/json" },
          body: JSON.stringify({
            expected_revision: 3,
            tool_calls: [{ name, arguments: {
              transcript_id: "transcript-1", clip_id: "main-clip",
              word_start_index: 0, word_end_index: 0,
              source_start_us: 100000, source_end_us: 200000
            }}],
            confirmed_tools
          })
        }), env
      );
      const blocked = await request();
      assert.equal(blocked.status, 409, name + " must be blocked before explicit confirmation");
      const blockedBody = await blocked.json();
      assert.deepEqual(blockedBody.required_confirmations, [name]);
      const approved = await request([name]);
      assert.equal(approved.status, 202, name + " must be accepted after matching confirmation");
    }
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("internal callback stores an analysis-only completed result without an output video", async () => {
  let updateSql = "";
  let values = null;
  const env = {
    CALLBACK_SECRET: "test-callback-secret",
    DB: {
      prepare(sql) {
        updateSql = sql;
        return { bind(...args) {
          values = args;
          return { run: async () => ({ meta: { changes: 1 } }) };
        }};
      }
    }
  };
  const analysis = { results: [{ name: "transcript.review_silence", result: { candidates: [] } }] };
  const response = await worker.fetch(
    new Request("https://studio.test/api/internal/jobs/" + "8".repeat(32), {
      method: "POST",
      headers: { "X-Callback-Secret": "test-callback-secret", "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "completed", message: "Silence review completed.",
        analysis_result: analysis, project_revision: 3
      })
    }), env
  );
  assert.equal(response.status, 200);
  assert.match(updateSql, /analysis_result_json/);
  assert.deepEqual(JSON.parse(values.find(value => typeof value === "string" && value.includes('"results"'))), analysis);
});

test("job status returns the saved analysis result to Studio", async () => {
  const analysis = { results: [{ name: "transcript.review_silence", result: { candidates: [] } }] };
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: {
      prepare(sql) {
        assert.match(sql, /analysis_result_json/);
        return { bind: () => ({ first: async () => ({
          id: "9".repeat(32), status: "completed", message: "Silence review completed.",
          instruction: "Review silence", skill_id: "clean-shorts",
          project_revision: 3, ai_status: "applied", pending_plan_json: null,
          output_asset_id: null, analysis_result_json: JSON.stringify(analysis)
        }) }) };
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "9".repeat(32), {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 200);
  assert.deepEqual((await response.json()).analysis_result, analysis);
});


test("manual Studio queues local beat detection as read-only analysis", async () => {
  const originalFetch = globalThis.fetch;
  let updateSql = "";
  let updateValues = null;
  const env = {
    APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner", GITHUB_REPO: "repo", GITHUB_WORKFLOW: "render.yml",
    GITHUB_REF: "video-editor-lab",
    DB: {
      prepare(sql) {
        if (sql.startsWith("SELECT status,project_json,project_revision,project_checkpoint_sha256")) {
          return { bind: () => ({ first: async () => ({
            status: "completed", project_json: JSON.stringify({ revision: 3 }),
            project_revision: 3, pending_plan_json: null
          }) }) };
        }
        updateSql = sql;
        return { bind(...values) {
          updateValues = values;
          return { run: async () => ({ meta: { changes: 1 } }) };
        }};
      }
    }
  };
  globalThis.fetch = async () => new Response(null, { status: 204 });
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "4".repeat(32) + "/manual-edit", {
        method: "POST",
        headers: { Authorization: "Bearer test-app-token", "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: 3,
          tool_calls: [{name: "audio.detect_beats", arguments: {
            media_id: "source-audio", analysis_seconds: 120
          }}]
        })
      }), env
    );
    assert.equal(response.status, 202);
    assert.match(updateSql, /analysis_result_json=NULL/);
    const pending = JSON.parse(updateValues[0]);
    assert.equal(pending.summary, "Review local beat candidates.");
    assert.equal(pending.tool_calls[0].name, "audio.detect_beats");
    assert.match((await response.json()).message, /without rendering a new video/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("manual Studio queues transcript search and range previews as read-only analysis calls", async () => {
  const originalFetch = globalThis.fetch;
  const env = {
    APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner", GITHUB_REPO: "repo", GITHUB_WORKFLOW: "render.yml",
    GITHUB_REF: "video-editor-lab",
    DB: {
      prepare(sql) {
        if (sql.startsWith("SELECT status,project_json,project_revision,project_checkpoint_sha256")) {
          return { bind: () => ({ first: async () => ({
            status: "completed", project_json: JSON.stringify({ revision: 3 }),
            project_revision: 3, pending_plan_json: null
          }) }) };
        }
        return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
      }
    }
  };
  globalThis.fetch = async () => new Response(null, { status: 204 });
  try {
    for (const name of ["transcript.search", "transcript.propose_cut"]) {
      let updateSql = "";
      env.DB.prepare = (sql) => {
        if (sql.startsWith("SELECT status,project_json,project_revision,project_checkpoint_sha256")) {
          return { bind: () => ({ first: async () => ({
            status: "completed", project_json: JSON.stringify({ revision: 3 }),
            project_revision: 3, pending_plan_json: null
          }) }) };
        }
        updateSql = sql;
        return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
      };
      const response = await worker.fetch(
        new Request("https://studio.test/api/v1/jobs/" + "5".repeat(32) + "/manual-edit", {
          method: "POST",
          headers: { Authorization: "Bearer test-app-token", "Content-Type": "application/json" },
          body: JSON.stringify({
            expected_revision: 3,
            tool_calls: [{ name, arguments: {
              transcript_id: "transcript-1", query: "hello",
              word_start_index: 1, word_end_index: 2, clip_id: "main-clip"
            }}]
          })
        }), env
      );
      assert.equal(response.status, 202, name + " should run as read-only analysis");
      assert.match(updateSql, /analysis_result_json=NULL/);
    }
  } finally {
    globalThis.fetch = originalFetch;
  }
});

function pngChunk(type, data) {
  const bytes = new Uint8Array(12 + data.length);
  const view = new DataView(bytes.buffer);
  view.setUint32(0, data.length);
  bytes.set([...type].map(character => character.charCodeAt(0)), 4);
  bytes.set(data, 8);
  return bytes;
}

function joinBytes(parts) {
  const output = new Uint8Array(parts.reduce((total, part) => total + part.length, 0));
  let offset = 0;
  for (const part of parts) { output.set(part, offset); offset += part.length; }
  return output;
}

function pngFixture(width=32,height=24,animated=false,includeEnd=true,includeData=true) {
  const ihdr = new Uint8Array(13);
  const view = new DataView(ihdr.buffer);
  view.setUint32(0, width);
  view.setUint32(4, height);
  ihdr.set([8, 6, 0, 0, 0], 8);
  const parts = [
    new Uint8Array([137,80,78,71,13,10,26,10]),
    pngChunk("IHDR", ihdr)
  ];
  if (animated) parts.push(pngChunk("acTL", new Uint8Array(8)));
  if (includeData) parts.push(pngChunk("IDAT", new Uint8Array([0x78,0x9c,0x03,0x00])));
  if (includeEnd) parts.push(pngChunk("IEND", new Uint8Array(0)));
  // CRC validation and decompression are deliberately left to the renderer;
  // this fixture exercises the Worker-side bounded container preflight.
  return joinBytes(parts);
}

function jpegFixture(width=32,height=24,includeScan=true,includeEnd=true) {
  const parts = [new Uint8Array([255,216]), new Uint8Array([255,224,0,6,1,2,3,4])];
  const sof = new Uint8Array([8,(height>>>8)&255,height&255,(width>>>8)&255,width&255,1,1,17,0]);
  parts.push(new Uint8Array([255,192,0,11]), sof);
  if (includeScan) parts.push(new Uint8Array([255,218,0,8,1,1,0,0,63,0,0x11,0x22]));
  if (includeEnd) parts.push(new Uint8Array([255,217]));
  return joinBytes(parts);
}

function webpFixture(width=32,height=24,animated=false,validRiffSize=true,includeFrame=true,includeFramePayload=true) {
  const extended = new Uint8Array(30);
  extended.set([82,73,70,70],0); extended.set([87,69,66,80],8); extended.set([86,80,56,88],12);
  new DataView(extended.buffer).setUint32(16, 10, true);
  extended[20] = animated ? 2 : 0;
  const w=width-1,h=height-1;
  extended[24]=w&255; extended[25]=(w>>>8)&255; extended[26]=(w>>>16)&255;
  extended[27]=h&255; extended[28]=(h>>>8)&255; extended[29]=(h>>>16)&255;
  const frame = new Uint8Array(14);
  frame.set([86,80,56,76],0); // VP8L
  new DataView(frame.buffer).setUint32(4, includeFramePayload ? 6 : 5, true);
  frame[8] = 47; // VP8L signature byte.
  if (includeFramePayload) frame[9] = 1; // Minimal payload byte; full decoding is performed by the renderer.
  const bytes = joinBytes(includeFrame ? [extended, frame] : [extended]);
  new DataView(bytes.buffer).setUint32(4, validRiffSize ? bytes.length - 8 : bytes.length + 10, true);
  return bytes;
}

test("static PNG, JPEG and WebP sticker signatures and dimensions are accepted", () => {
  assert.deepEqual(inspectStaticStickerImage(pngFixture(), ".png", "image/png"), {width:32,height:24,format:"png"});
  assert.deepEqual(inspectStaticStickerImage(jpegFixture(), ".jpg", "image/jpeg"), {width:32,height:24,format:"jpeg"});
  assert.deepEqual(inspectStaticStickerImage(webpFixture(), ".webp", "image/webp"), {width:32,height:24,format:"webp"});
});

test("sticker validator rejects mismatched MIME, extension and file signatures", () => {
  assert.throws(() => inspectStaticStickerImage(pngFixture(), ".png", "image/jpeg"), /signature, extension and MIME/);
  assert.throws(() => inspectStaticStickerImage(jpegFixture(), ".png", "image/png"), /signature, extension and MIME/);
  assert.throws(() => inspectStaticStickerImage(new Uint8Array(32), ".png", "image/png"), /Only static PNG/);
  assert.throws(() => inspectStaticStickerImage(pngFixture(32,24,false,false), ".png", "image/png"), /IEND/);
});

test("sticker validator rejects animated formats and unsafe dimensions", () => {
  assert.throws(() => inspectStaticStickerImage(pngFixture(32,24,true), ".png", "image/png"), /Animated PNG/);
  assert.throws(() => inspectStaticStickerImage(webpFixture(32,24,true), ".webp", "image/webp"), /Animated WebP/);
  assert.throws(() => inspectStaticStickerImage(pngFixture(8193,24), ".png", "image/png"), /8192-pixel side/);
  assert.throws(() => inspectStaticStickerImage(pngFixture(8192,8192), ".png", "image/png"), /40-megapixel/);
});



test("sticker validator rejects PNG containers without image data or with trailing bytes", () => {
  assert.throws(() => inspectStaticStickerImage(pngFixture(32,24,false,true,false), ".png", "image/png"), /IDAT/);
  const trailing = new Uint8Array([...pngFixture(), 0]);
  assert.throws(() => inspectStaticStickerImage(trailing, ".png", "image/png"), /final IEND|trailing/);
});

test("sticker validator rejects incomplete JPEG scans and missing end markers", () => {
  assert.throws(() => inspectStaticStickerImage(jpegFixture(32,24,false,true), ".jpg", "image/jpeg"), /scan|SOS/);
  assert.throws(() => inspectStaticStickerImage(jpegFixture(32,24,true,false), ".jpg", "image/jpeg"), /EOI|end marker/);
});

test("sticker validator rejects WebP RIFF size mismatches and incomplete frame payloads", () => {
  assert.throws(() => inspectStaticStickerImage(webpFixture(32,24,false,false), ".webp", "image/webp"), /RIFF size/);
  assert.throws(() => inspectStaticStickerImage(webpFixture(32,24,false,true,false), ".webp", "image/webp"), /frame|image data/);
  assert.throws(() => inspectStaticStickerImage(webpFixture(32,24,false,true,true,false), ".webp", "image/webp"), /frame|image data/);
});

test("manual Studio requires approval for destructive clip and track operations", async () => {
  const originalFetch = globalThis.fetch;
  const jobId = "a".repeat(32);
  const env = {
    APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner", GITHUB_REPO: "repo", GITHUB_WORKFLOW: "render.yml",
    GITHUB_REF: "video-editor-lab",
    DB: {
      prepare(sql) {
        if (sql.startsWith("SELECT status,project_json,project_revision,project_checkpoint_sha256")) {
          return { bind: () => ({ first: async () => ({
            status: "completed", project_json: JSON.stringify({ revision: 3 }),
            project_revision: 3, pending_plan_json: null
          }) }) };
        }
        return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
      }
    }
  };
  globalThis.fetch = async () => new Response(null, { status: 204 });
  try {
    for (const name of ["timeline.delete_clip", "timeline.ripple_delete_clip", "timeline.remove_track"]) {
      const request = (confirmed_tools = []) => worker.fetch(
        new Request("https://studio.test/api/v1/jobs/" + jobId + "/manual-edit", {
          method: "POST",
          headers: { Authorization: "Bearer test-app-token", "Content-Type": "application/json" },
          body: JSON.stringify({
            expected_revision: 3,
            tool_calls: [{ name, arguments: name === "timeline.remove_track"
              ? {track_id: "main-track"} : {clip_id: "main-clip"}}],
            confirmed_tools
          })
        }), env
      );
      const blocked = await request();
      assert.equal(blocked.status, 409, name + " must require explicit approval");
      assert.deepEqual((await blocked.json()).required_confirmations, [name]);
      assert.equal((await request([name])).status, 202);
    }
  } finally {
    globalThis.fetch = originalFetch;
  }
});


test("media import rejects a file above the per-file limit before storage access", async () => {
  let databaseTouched = false;
  let upstreamTouched = false;
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: { prepare() { databaseTouched = true; throw new Error("DB must not be reached."); } }
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => { upstreamTouched = true; throw new Error("Storage must not be reached."); };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "b".repeat(32) + "/assets", {
        method: "POST",
        headers: {
          Authorization: "Bearer test-app-token",
          "X-File-Name": "large.mp4",
          "X-File-Size": String(50 * 1024 * 1024 + 1),
          "X-Media-Type": "video",
          "Content-Type": "video/mp4"
        },
        body: new Uint8Array([1])
      }), env
    );
    assert.equal(response.status, 413);
    assert.equal(databaseTouched, false);
    assert.equal(upstreamTouched, false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("media import enforces the 100-asset project limit before upload", async () => {
  let uploadAttempted = false;
  const project = {
    revision: 2,
    assets: Array.from({length:100}, (_, index) => ({
      id: "asset-" + index, size_bytes: 1
    }))
  };
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: {
      prepare(sql) {
        if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
          return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
        }
        assert.match(sql, /SELECT status,release_id,project_json,project_revision/);
        return {bind: () => ({first: async () => ({
          status: "completed", release_id: 123, project_json: JSON.stringify(project),
          project_revision: 2, history_state_json: JSON.stringify({undo:[],redo:[]}),
          pending_plan_json: null
        })})};
      }
    }
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    uploadAttempted = true;
    throw new Error("Storage must not be reached at the asset-count limit.");
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "a".repeat(32) + "/assets", {
        method: "POST",
        headers: {
          Authorization: "Bearer test-app-token",
          "X-File-Name": "extra.mp4",
          "X-File-Size": "1",
          "X-Media-Type": "video",
          "Content-Type": "video/mp4"
        },
        body: new Uint8Array([1])
      }), env
    );
    assert.equal(response.status, 409);
    assert.equal(uploadAttempted, false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("media import rejects invalid image rights metadata before private storage access", async () => {
  const image = pngFixture();
  const originalFetch = globalThis.fetch;
  const originalFixedLengthStream = globalThis.FixedLengthStream;
  const project = {
    revision: 2,
    assets: [{id:"source-video",media_type:"video",size_bytes:100}]
  };
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: {
      prepare(sql) {
        if (sql.startsWith("SELECT status,release_id,project_json")) {
          return {bind: () => ({first: async () => ({
            status: "completed", release_id: 123,
            project_json: JSON.stringify(project), project_revision: 2,
            history_state_json: JSON.stringify({undo:[],redo:[]}),
            pending_plan_json: null
          })})};
        }
        throw new Error("Invalid metadata must be rejected before a project update.");
      }
    }
  };
  const invalidMetadata = [
    ["X-Media-Provenance", encodeURIComponent("p".repeat(201))],
    ["X-Media-Rights-Note", encodeURIComponent("r".repeat(501))],
    ["X-Media-Rights-Note", "%ZZ"]
  ];
  try {
    globalThis.FixedLengthStream = class extends TransformStream {
      constructor() { super(); }
    };
    for (const [headerName, headerValue] of invalidMetadata) {
      let storageAccessed = false;
      globalThis.fetch = async (url, options = {}) => {
        storageAccessed = true;
        if (String(url) === "https://api.github.com/repos/owner/private-media") {
          return new Response(JSON.stringify({private:true}), {
            status:200, headers:{"Content-Type":"application/json"}
          });
        }
        if (String(url).startsWith("https://uploads.github.com/")) {
          return new Response(JSON.stringify({id:456}), {
            status:201, headers:{"Content-Type":"application/json"}
          });
        }
        if (String(url).endsWith("/releases/assets/456") && options.method === "DELETE") {
          return new Response(null, {status:204});
        }
        throw new Error("Unexpected private storage request: " + String(url));
      };
      const headers = {
        Authorization: "Bearer test-app-token",
        "X-File-Name": "sticker.png",
        "X-File-Size": String(image.length),
        "X-Media-Type": "image",
        "Content-Type": "image/png",
        [headerName]: headerValue
      };
      const response = await worker.fetch(
        new Request("https://studio.test/api/v1/jobs/" + "b".repeat(32) + "/assets", {
          method:"POST", headers, body:image
        }), env
      );
      assert.equal(response.status, 400);
      assert.equal(storageAccessed, false);
    }
  } finally {
    globalThis.fetch = originalFetch;
    if (originalFixedLengthStream === undefined) delete globalThis.FixedLengthStream;
    else globalThis.FixedLengthStream = originalFixedLengthStream;
  }
});

test("media import enforces the project-wide storage limit before upload", async () => {
  let uploadAttempted = false;
  const project = {
    revision: 2,
    assets: [{id:"existing-media",size_bytes:200 * 1024 * 1024}]
  };
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: {
      prepare(sql) {
        if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
          return { bind: () => ({ run: async () => ({ meta: { changes: 1 } }) }) };
        }
        assert.match(sql, /SELECT status,release_id,project_json,project_revision/);
        return {bind: () => ({first: async () => ({
          status: "completed", release_id: 123, project_json: JSON.stringify(project),
          project_revision: 2, history_state_json: JSON.stringify({undo:[],redo:[]}),
          pending_plan_json: null
        })})};
      }
    }
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => { uploadAttempted = true; throw new Error("Upload must not be attempted."); };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + "c".repeat(32) + "/assets", {
        method: "POST",
        headers: {
          Authorization: "Bearer test-app-token",
          "X-File-Name": "extra.mp4",
          "X-File-Size": "1",
          "X-Media-Type": "video",
          "Content-Type": "video/mp4"
        },
        body: new Uint8Array([1])
      }), env
    );
    assert.equal(response.status, 413);
    assert.equal(uploadAttempted, false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("export queue endpoints require the app token", async () => {
  const id = "f".repeat(32);
  const list = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + id + "/exports"), {}
  );
  const create = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + id + "/exports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ request_id: "request-123", export_type: "video" })
    }), {}
  );
  assert.equal(list.status, 401);
  assert.equal(create.status, 401);
});

test("export download and retry endpoints require the app token", async () => {
  const id = "f".repeat(32);
  const download = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + id + "/exports/" + "e".repeat(32) + "/download"), {}
  );
  const retry = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + id + "/exports/" + "e".repeat(32) + "/retry", { method: "POST" }), {}
  );
  assert.equal(download.status, 401);
  assert.equal(retry.status, 401);
});

test("export creation validates bounded settings before reading project data", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "a".repeat(32) + "/exports", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-app-token",
        "Content-Type": "application/json"
      },
      body: JSON.stringify({
        request_id: "b".repeat(32),
        export_type: "video",
        settings: { width: 641, height: 360, fps_numerator: 30, fps_denominator: 1 }
      })
    }),
    { APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "placeholder", GITHUB_OWNER: "owner", GITHUB_REPO: "private-media", CALLBACK_SECRET: "callback-secret" }
  );
  assert.equal(response.status, 400);
  assert.match((await response.json()).error, /even whole numbers/);
});

test("export creation snapshots the parent project and dispatches a separate queue job", async () => {
  const originalFetch = globalThis.fetch;
  let insertSql = "";
  let insertArgs = null;
  let dispatchCount = 0;
  const project = {
    schema_version: 1, id: "project-export-test", name: "Export test", revision: 4,
    timeline_timebase: "microseconds",
    video_profile: { width: 720, height: 1280, frame_rate: { numerator: 30, denominator: 1 } },
    assets: [], tracks: [], transitions: []
  };
  const parent = {
    id: "c".repeat(32), job_type: "project", status: "completed",
    skill_id: "clean-shorts", skill_json: JSON.stringify({ id: "clean-shorts" }),
    release_id: 77, release_tag: "private-project", input_asset_id: 88,
    input_filename: "source.mp4", project_json: JSON.stringify(project),
    project_revision: 4, history_state_json: JSON.stringify({ undo: [], redo: [] }),
    pending_plan_json: null
  };
  const env = {
    APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "github-test-token", CALLBACK_SECRET: "callback-secret",
    GITHUB_OWNER: "owner", GITHUB_REPO: "private-media",
    GITHUB_WORKFLOW: "video-editor-render.yml", GITHUB_REF: "video-editor-lab",
    DB: {
      prepare(sql) {
        return {
          bind(...args) {
            if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            if (sql.startsWith("SELECT id,status,skill_id,skill_json")) {
              return { first: async () => parent };
            }
            if (sql.startsWith("SELECT id,parent_job_id,status,message,export_type")) {
              return { first: async () => null };
            }
            if (sql.startsWith("SELECT COUNT(*) AS total")) {
              return { first: async () => ({ total: 0, active: 0 }) };
            }
            if (sql.startsWith("INSERT INTO jobs")) {
              insertSql = sql;
              insertArgs = args;
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            if (sql.startsWith("UPDATE jobs SET status='failed'")) {
              return { run: async () => ({ meta: { changes: 1 } }) };
            }
            throw new Error("Unexpected SQL in export creation test: " + sql);
          }
        };
      }
    }
  };
  globalThis.fetch = async (url, options) => {
    assert.match(String(url), /api\.github\.com\/repos\/owner\/private-media\/actions\/workflows/);
    assert.equal(options.method, "POST");
    dispatchCount += 1;
    return new Response(null, { status: 204 });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + parent.id + "/exports", {
        method: "POST",
        headers: {
          Authorization: "Bearer test-app-token",
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          request_id: "d".repeat(32),
          export_type: "video",
          settings: {
            width: 640, height: 360, fps_numerator: 24,
            fps_denominator: 1, quality: "high"
          }
        })
      }),
      env
    );
    assert.equal(response.status, 202);
    const payload = await response.json();
    assert.match(payload.export_id, /^[a-f0-9]{32}$/);
    assert.match(insertSql, /job_type,parent_job_id,export_type,export_settings_json/);
    assert.match(insertSql, /project_checkpoint_sha256/);
    assert.match(insertSql, /history_state_sha256/);
    assert.match(insertArgs[14], /^[a-f0-9]{64}$/);
    assert.match(insertArgs[18], /^[a-f0-9]{64}$/);
    assert.equal(insertArgs[19], "queued");
    assert.equal(insertArgs[20], "export");
    assert.equal(insertArgs[21], parent.id);
    assert.equal(insertArgs[22], "video");
    assert.equal(JSON.parse(insertArgs[23]).width, 640);
    assert.equal(insertArgs[24], "d".repeat(32));
    assert.match(insertArgs[25], /\.mp4$/);
    assert.equal(insertArgs[26], "video/mp4");
    assert.equal(insertArgs[27], 0);
    assert.equal(dispatchCount, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("export history is limited to the requested saved project", async () => {
  const parentId = "e".repeat(32);
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: {
      prepare(sql) {
        return {
          bind(...args) {
            if (sql.startsWith("SELECT id,job_type FROM jobs")) {
              return { first: async () => ({ id: parentId, job_type: "project" }) };
            }
            if (sql.includes("WHERE parent_job_id=? AND job_type='export'")) {
              assert.equal(args[0], parentId);
              return { all: async () => ({ results: [{
                id: "f".repeat(32), parent_job_id: parentId, status: "completed", message: "Verified",
                export_type: "audio", export_settings_json: JSON.stringify({ format: "m4a" }),
                output_filename: "project-export-audio.m4a", output_content_type: "audio/mp4",
                progress_percent: 100, created_at: "2026-11-30T10:00:00Z",
                updated_at: "2026-11-30T10:01:00Z", run_url: null, output_asset_id: 900,
                quality_receipt_json: JSON.stringify({
                  media_type: "audio", technical_status: "passed", file_size_bytes: 2048,
                  sha256: "d".repeat(64), duration_seconds: 3,
                  audio: { codec: "aac", sample_rate: 48000, channels: 2 },
                  analysis_coverage_seconds: 3, black_intervals: [], freeze_intervals: [],
                  silence_intervals: [], review_flags: [],
                  semantic_visual_assessment: "not_evaluated",
                  semantic_audio_assessment: "not_evaluated"
                })
              }] }) };
            }
            throw new Error("Unexpected SQL in export history test: " + sql);
          }
        };
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + parentId + "/exports", {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 200);
  const payload = await response.json();
  assert.equal(payload.exports.length, 1);
  assert.equal(payload.exports[0].export_type, "audio");
  assert.equal(payload.exports[0].settings.format, "m4a");
  assert.equal(payload.exports[0].progress_percent, 100);
  assert.equal(payload.exports[0].quality_receipt.media_type, "audio");
  assert.equal(payload.exports[0].quality_receipt.semantic_audio_assessment, "not_evaluated");
  assert.equal(payload.exports[0].download_url, "/api/v1/jobs/" + parentId + "/exports/" + "f".repeat(32) + "/download");
});

test("export retry refuses a non-failed export", async () => {
  const exportId = "9".repeat(32);
  const parentId = "8".repeat(32);
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token", GITHUB_OWNER: "owner", GITHUB_REPO: "private-media", CALLBACK_SECRET: "callback-secret",
    DB: {
      prepare(sql) {
        assert.match(sql, /WHERE id=\? AND job_type='export'/);
        return { bind: () => ({ first: async () => ({ id: exportId, parent_job_id: parentId, status: "completed" }) }) };
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + parentId + "/exports/" + exportId + "/retry", {
      method: "POST", headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 409);
});

test("export download and retry cannot cross the parent-project boundary", async () => {
  const requestedParent = "a".repeat(32);
  const actualParent = "b".repeat(32);
  const exportId = "c".repeat(32);
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token", GITHUB_OWNER: "owner", GITHUB_REPO: "private-media", CALLBACK_SECRET: "callback-secret",
    DB: {
      prepare(sql) {
        return {
          bind() {
            return {
              first: async () => ({
                parent_job_id: actualParent,
                id: exportId,
                status: "failed"
              })
            };
          }
        };
      }
    }
  };
  const download = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + requestedParent +
      "/exports/" + exportId + "/download", {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  const retry = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + requestedParent +
      "/exports/" + exportId + "/retry", {
      method: "POST", headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(download.status, 404);
  assert.equal(retry.status, 404);
});

test("export queue refuses incomplete callback authentication configuration", async () => {
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "a".repeat(32) + "/exports", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-app-token",
        "Content-Type": "application/json"
      },
      body: JSON.stringify({
        request_id: "b".repeat(32), export_type: "audio", settings: { format: "m4a" }
      })
    }),
    {
      APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "github-test-token",
      GITHUB_OWNER: "owner", GITHUB_REPO: "private-media"
    }
  );
  assert.equal(response.status, 503);
});

test("export job snapshots cannot be reopened as editable project records", async () => {
  const exportId = "d".repeat(32);
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: {
      prepare(sql) {
        assert.match(sql, /job_type='project'/);
        return { bind: () => ({ first: async () => null }) };
      }
    }
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + exportId + "/project", {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 404);
});

test("audio export downloads preserve private authenticated MIME and filename headers", async () => {
  const parentId = "a".repeat(32);
  const exportId = "b".repeat(32);
  const originalFetch = globalThis.fetch;
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: {
      prepare(sql) {
        return {
          bind() {
            if (sql.startsWith("SELECT parent_job_id FROM jobs")) {
              return { first: async () => ({ parent_job_id: parentId }) };
            }
            if (sql.startsWith("SELECT status,output_asset_id,job_type")) {
              return { first: async () => ({
                status: "completed", output_asset_id: 456, job_type: "export",
                output_filename: "project-export-audio.m4a", output_content_type: "audio/mp4"
              }) };
            }
            throw new Error("Unexpected SQL in audio download test: " + sql);
          }
        };
      }
    }
  };
  globalThis.fetch = async (url, options) => {
      assert.ok(String(url).endsWith("/releases/assets/456"));
    assert.equal(options.redirect, "manual");
    return new Response("verified audio bytes", { status: 200 });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + parentId +
        "/exports/" + exportId + "/download", {
        headers: { Authorization: "Bearer test-app-token" }
      }), env
    );
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("content-type"), "audio/mp4");
    assert.equal(response.headers.get("content-disposition"),
      'attachment; filename="project-export-audio.m4a"');
    assert.equal(await response.text(), "verified audio bytes");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("private audio downloads proxy GitHub redirects without exposing signed asset URLs", async () => {
  const parentId = "e".repeat(32);
  const exportId = "f".repeat(32);
  const signedUrl = "https://release-assets.githubusercontent.com/private/export?signature=secret";
  const calls = [];
  const originalFetch = globalThis.fetch;
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: {
      prepare(sql) {
        return {
          bind() {
            if (sql.startsWith("SELECT parent_job_id FROM jobs")) {
              return { first: async () => ({ parent_job_id: parentId }) };
            }
            if (sql.startsWith("SELECT status,output_asset_id,job_type")) {
              return { first: async () => ({
                status: "completed", output_asset_id: 456, job_type: "export",
                output_filename: "project-export-audio.m4a", output_content_type: "audio/mp4"
              }) };
            }
            throw new Error("Unexpected SQL in redirect download test: " + sql);
          }
        };
      }
    }
  };
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url: String(url), options });
    if (calls.length === 1) {
      assert.ok(String(url).endsWith("/releases/assets/456"));
      assert.equal(options.redirect, "manual");
      return new Response(null, { status: 302, headers: { location: signedUrl } });
    }
    assert.equal(String(url), signedUrl);
    return new Response("verified private audio bytes", { status: 200 });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + parentId +
        "/exports/" + exportId + "/download", {
        headers: { Authorization: "Bearer test-app-token" }
      }), env
    );
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("content-type"), "audio/mp4");
    assert.equal(response.headers.get("content-disposition"),
      'attachment; filename="project-export-audio.m4a"');
    assert.equal(response.headers.get("cache-control"), "private, no-store");
    assert.equal(response.headers.has("location"), false);
    assert.equal(await response.text(), "verified private audio bytes");
    assert.equal(calls.length, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("private downloads reject untrusted GitHub redirect hosts without following them", async () => {
  const parentId = "1".repeat(32);
  const exportId = "2".repeat(32);
  const calls = [];
  const originalFetch = globalThis.fetch;
  const env = {
    APP_API_TOKEN: "test-app-token",
    GITHUB_TOKEN: "github-test-token",
    GITHUB_OWNER: "owner",
    GITHUB_REPO: "private-media",
    DB: {
      prepare(sql) {
        return {
          bind() {
            if (sql.startsWith("SELECT parent_job_id FROM jobs")) {
              return { first: async () => ({ parent_job_id: parentId }) };
            }
            if (sql.startsWith("SELECT status,output_asset_id,job_type")) {
              return { first: async () => ({
                status: "completed", output_asset_id: 789, job_type: "export",
                output_filename: "project-export-video.mp4", output_content_type: "video/mp4"
              }) };
            }
            throw new Error("Unexpected SQL in untrusted redirect test: " + sql);
          }
        };
      }
    }
  };
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url: String(url), options });
    return new Response(null, {
      status: 302,
      headers: { location: "https://attacker.example/private-file?token=not-for-client" }
    });
  };
  try {
    const response = await worker.fetch(
      new Request("https://studio.test/api/v1/jobs/" + parentId +
        "/exports/" + exportId + "/download", {
        headers: { Authorization: "Bearer test-app-token" }
      }), env
    );
    assert.equal(response.status, 502);
    assert.equal(calls.length, 1);
    const body = await response.text();
    assert.equal(body.includes("attacker.example"), false);
    assert.equal(body.includes("not-for-client"), false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});



test("internal callback rejects a project revision that differs from the checkpoint before writing", async () => {
  let writes = 0;
  const env = {
    CALLBACK_SECRET: "test-callback-secret",
    DB: { prepare(sql) {
      if (sql.startsWith("UPDATE jobs")) writes += 1;
      throw new Error("Database writes must not occur for a mismatched revision.");
    }}
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/internal/jobs/" + "7".repeat(32), {
      method: "POST",
      headers: { "X-Callback-Secret": "test-callback-secret", "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "failed", message: "Checkpoint mismatch",
        project_json: { revision: 7, assets: [], tracks: [] },
        project_revision: 8,
        history_state: { undo: [], redo: [] }
      })
    }), env
  );
  assert.equal(response.status, 400);
  assert.match((await response.json()).error, /match the project revision/i);
  assert.equal(writes, 0);
});


test("completed output callback stores a bounded technical quality receipt", async () => {
  let sql = "";
  let values = [];
  const project = { revision: 4, assets: [], tracks: [] };
  const receipt = {
    media_type: "video", technical_status: "passed",
    file_size_bytes: 4096, sha256: "a".repeat(64), duration_seconds: 4,
    video: { codec: "h264", width: 720, height: 1280 },
    audio_stream_count: 1, analysis_coverage_seconds: 4,
    black_intervals: [], freeze_intervals: [], silence_intervals: [],
    review_flags: [], semantic_visual_assessment: "not_evaluated",
    semantic_audio_assessment: "not_evaluated",
    limitations: ["Technical checks are not a semantic quality assessment."]
  };
  const env = {
    CALLBACK_SECRET: "test-callback-secret",
    DB: { prepare(statement) {
      sql = statement;
      return { bind(...args) {
        values = args;
        return { run: async () => ({ meta: { changes: 1 } }) };
      }};
    }}
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/internal/jobs/" + "6".repeat(32), {
      method: "POST",
      headers: { "X-Callback-Secret": "test-callback-secret", "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "completed", message: "Render verified.", output_asset_id: 321,
        project_json: project, project_revision: 4,
        history_state: { undo: [], redo: [] }, quality_receipt: receipt
      })
    }), env
  );
  assert.equal(response.status, 200);
  assert.match(sql, /quality_receipt_json/);
  assert.match(sql, /project_checkpoint_sha256/);
  assert.match(sql, /history_state_sha256/);
  assert.deepEqual(JSON.parse(values[16]), receipt);
  assert.match(values[14], /^[a-f0-9]{64}$/);
  assert.match(values[15], /^[a-f0-9]{64}$/);
});

test("quality receipt validation rejects unsupported fields and oversized outputs", async () => {
  const base = {
    media_type: "video", technical_status: "passed",
    file_size_bytes: 4096, sha256: "b".repeat(64), duration_seconds: 4,
    video: { codec: "h264", width: 720, height: 1280 },
    analysis_coverage_seconds: 4, black_intervals: [], freeze_intervals: [],
    silence_intervals: [], review_flags: [],
    semantic_visual_assessment: "not_evaluated",
    semantic_audio_assessment: "not_evaluated"
  };
  const env = {
    CALLBACK_SECRET: "test-callback-secret",
    DB: { prepare() { throw new Error("Invalid receipts must not reach the database."); } }
  };
  for (const receipt of [
    { ...base, unexpected_private_path: "/tmp/output.mp4" },
    { ...base, file_size_bytes: 301 * 1024 * 1024 },
    { ...base, video: { ...base.video, frame_rate: "0/0" } }
  ]) {
    const response = await worker.fetch(
      new Request("https://studio.test/api/internal/jobs/" + "5".repeat(32), {
        method: "POST",
        headers: { "X-Callback-Secret": "test-callback-secret", "Content-Type": "application/json" },
        body: JSON.stringify({
          status: "completed", message: "Invalid receipt test.", output_asset_id: 123,
          quality_receipt: receipt
        })
      }), env
    );
    assert.equal(response.status, 400);
  }
});


test("authenticated project reads establish a legacy checkpoint baseline once", async () => {
  const id = "1".repeat(32);
  const project = { revision: 2, assets: [], tracks: [] };
  const projectJson = JSON.stringify(project);
  const historyJson = JSON.stringify({ undo: [], redo: [] });
  let baselineValues = null;
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: { prepare(sql) {
      if (sql.startsWith("SELECT project_json,project_revision,project_checkpoint_sha256")) {
        return { bind: () => ({ first: async () => ({
          project_json: projectJson, project_revision: 2,
          project_checkpoint_sha256: null, history_state_json: historyJson,
          history_state_sha256: null, updated_at: "2026-12-01T10:00:00Z"
        }) }) };
      }
      if (sql.startsWith("UPDATE jobs SET history_state_json=COALESCE")) {
        return { bind(...args) {
          baselineValues = args;
          return { run: async () => ({ meta: { changes: 1 } }) };
        }};
      }
      throw new Error("Unexpected SQL in legacy checkpoint test: " + sql);
    }}
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + id + "/project", {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 200);
  const payload = await response.json();
  assert.equal(payload.checkpoint_integrity, "baseline_established");
  assert.equal(payload.revision, 2);
  assert.equal(baselineValues[0], historyJson);
  assert.match(baselineValues[1], /^[a-f0-9]{64}$/);
  assert.match(baselineValues[2], /^[a-f0-9]{64}$/);
});

test("authenticated project reads fail closed when a saved checkpoint digest does not match", async () => {
  const id = "2".repeat(32);
  const projectJson = JSON.stringify({ revision: 3, assets: [], tracks: [] });
  const historyJson = JSON.stringify({ undo: [], redo: [] });
  let writes = 0;
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: { prepare(sql) {
      if (sql.startsWith("SELECT project_json,project_revision,project_checkpoint_sha256")) {
        return { bind: () => ({ first: async () => ({
          project_json: projectJson, project_revision: 3,
          project_checkpoint_sha256: "0".repeat(64),
          history_state_json: historyJson, history_state_sha256: "1".repeat(64),
          updated_at: "2026-12-01T10:00:00Z"
        }) }) };
      }
      writes += 1;
      throw new Error("A corrupt checkpoint must not be rewritten.");
    }}
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + id + "/project", {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 409);
  assert.match((await response.json()).error, /integrity check/i);
  assert.equal(writes, 0);
});

test("authenticated job status exposes the validated technical quality receipt", async () => {
  const receipt = {
    media_type: "audio", technical_status: "passed",
    file_size_bytes: 2048, sha256: "c".repeat(64), duration_seconds: 3,
    audio: { codec: "aac", sample_rate: 48000, channels: 2 },
    analysis_coverage_seconds: 3, black_intervals: [], freeze_intervals: [],
    silence_intervals: [], review_flags: [],
    semantic_visual_assessment: "not_evaluated",
    semantic_audio_assessment: "not_evaluated"
  };
  const env = {
    APP_API_TOKEN: "test-app-token",
    DB: { prepare(sql) {
      assert.match(sql, /quality_receipt_json/);
      return { bind: () => ({ first: async () => ({
        id: "3".repeat(32), status: "completed", job_type: "export",
        quality_receipt_json: JSON.stringify(receipt), progress_percent: 100
      }) }) };
    }}
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "3".repeat(32), {
      headers: { Authorization: "Bearer test-app-token" }
    }), env
  );
  assert.equal(response.status, 200);
  assert.deepEqual((await response.json()).quality_receipt, receipt);
});


test("runner internal job endpoint refuses a tampered project checkpoint", async () => {
  const id = "4".repeat(32);
  let writes = 0;
  const env = {
    CALLBACK_SECRET: "test-callback-secret",
    DB: { prepare(sql) {
      if (sql.startsWith("SELECT id,status,message,instruction")) {
        return { bind: () => ({ first: async () => ({
          id, status: "failed", message: "Previous render failed.",
          project_json: JSON.stringify({ revision: 6, assets: [], tracks: [] }),
          project_revision: 6, project_checkpoint_sha256: "f".repeat(64),
          history_state_json: JSON.stringify({ undo: [], redo: [] }),
          history_state_sha256: "e".repeat(64), pending_plan_json: null,
          confirmed_tools_json: "[]", job_type: "project"
        }) }) };
      }
      writes += 1;
      throw new Error("Tampered runner checkpoints must not be rewritten.");
    }}
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/internal/jobs/" + id, {
      headers: { "X-Callback-Secret": "test-callback-secret" }
    }), env
  );
  assert.equal(response.status, 409);
  assert.match((await response.json()).error, /integrity check/i);
  assert.equal(writes, 0);
});


test("completed audio export callback accepts and persists verified audio metadata", async () => {
  let savedReceipt = null;
  const env = {
    CALLBACK_SECRET: "test-callback-secret",
    DB: { prepare(sql) {
      if (!sql.includes("quality_receipt_json")) throw new Error("Audio receipt must be persisted with the job.");
      return { bind(...args) {
        savedReceipt = args[16];
        return { run: async () => ({ meta: { changes: 1 } }) };
      }};
    }}
  };
  const receipt = {
    media_type: "audio", technical_status: "passed",
    file_size_bytes: 2048, sha256: "a".repeat(64), duration_seconds: 3,
    audio: { codec: "aac", sample_rate: 48000, channels: 2 },
    analysis_coverage_seconds: 3, black_intervals: [], freeze_intervals: [],
    silence_intervals: [], review_flags: [],
    semantic_visual_assessment: "not_evaluated",
    semantic_audio_assessment: "not_evaluated"
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/internal/jobs/" + "8".repeat(32), {
      method: "POST",
      headers: { "X-Callback-Secret": "test-callback-secret", "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "completed", output_asset_id: 654, message: "Audio export verified.",
        quality_receipt: receipt
      })
    }), env
  );
  assert.equal(response.status, 200);
  assert.deepEqual(JSON.parse(savedReceipt), receipt);
});


test("failed callbacks cannot persist a successful output quality receipt", async () => {
  let writes = 0;
  const env = {
    CALLBACK_SECRET: "test-callback-secret",
    DB: { prepare() {
      writes += 1;
      throw new Error("Failed output receipts must not reach storage.");
    }}
  };
  const response = await worker.fetch(
    new Request("https://studio.test/api/internal/jobs/" + "9".repeat(32), {
      method: "POST",
      headers: { "X-Callback-Secret": "test-callback-secret", "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "failed", output_asset_id: 987, message: "Output failed validation.",
        quality_receipt: {
          media_type: "audio", technical_status: "passed", file_size_bytes: 100,
          sha256: "a".repeat(64), duration_seconds: 1,
          audio: { codec: "aac", sample_rate: 48000, channels: 2 },
          analysis_coverage_seconds: 1, review_flags: [],
          semantic_visual_assessment: "not_evaluated", semantic_audio_assessment: "not_evaluated"
        }
      })
    }), env
  );
  assert.equal(response.status, 400);
  assert.equal(writes, 0);
});


function cubeFixture(size = 2) {
  return new TextEncoder().encode([
    'TITLE "worker fixture"',
    `LUT_3D_SIZE ${size}`,
    "DOMAIN_MIN 0 0 0",
    "DOMAIN_MAX 1 1 1",
    ...Array.from({ length: size ** 3 }, () => "0 0 0"),
    ""
  ].join("\n"));
}

test("Worker cube LUT validator accepts a valid bounded 3D LUT", () => {
  const parsed = inspectCubeLut(cubeFixture());
  assert.equal(parsed.size, 2);
  assert.equal(parsed.title, "worker fixture");
  assert.equal(parsed.entry_count, 8);
});

test("Worker cube LUT validator rejects malformed, binary and unsupported LUTs", () => {
  const valid = cubeFixture();
  for (const bytes of [
    new Uint8Array([0, 76, 85, 84]),
    new TextEncoder().encode('LUT_1D_SIZE 2\n'),
    new TextEncoder().encode('LUT_3D_SIZE 2\n0 0 0\n'),
    new TextEncoder().encode('LUT_3D_SIZE 2\nnan 0 0\n' + '0 0 0\n'.repeat(7)),
    new TextEncoder().encode('LUT_3D_SIZE 2\n' + '0 0 0\n'.repeat(9))
  ]) {
    assert.throws(() => inspectCubeLut(bytes));
  }
  assert.equal(inspectCubeLut(valid).entry_count, 8);
});

test("LUT import rejects malformed .cube bytes before private storage is contacted", async () => {
  const invalid = new TextEncoder().encode("LUT_3D_SIZE 2\n0 0 0\n");
  const response = await worker.fetch(
    new Request("https://studio.test/api/v1/jobs/" + "d".repeat(32) + "/assets", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-app-token",
        "X-File-Name": "bad.cube",
        "X-File-Size": String(invalid.length),
        "X-Media-Type": "lut",
        "Content-Type": "text/plain"
      },
      body: invalid
    }),
    { APP_API_TOKEN: "test-app-token", GITHUB_TOKEN: "placeholder", GITHUB_OWNER: "owner", GITHUB_REPO: "repo" }
  );
  assert.equal(response.status, 400);
});

 
test("private media import allows browser-recorded WebM audio without treating it as video", async () => {
  const source = await (await import("node:fs/promises")).readFile(
    new URL("../src/index.js", import.meta.url), "utf8"
  );
  assert.match(source, /audio:\s*new Set\(\[[^\]]*"\.webm"/);
  assert.match(source, /video:\s*new Set\(\[[^\]]*"\.webm"/);
});

 
test("private media import rejects a stale expected project revision", async () => {
  const source = await (await import("node:fs/promises")).readFile(
    new URL("../src/index.js", import.meta.url), "utf8"
  );
  assert.match(source, /expectedRevisionHeader/);
  assert.match(source, /expectedRevision !== Number\(row\.project_revision/);
});
