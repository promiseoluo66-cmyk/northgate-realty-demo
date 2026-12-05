import test from "node:test";
import assert from "node:assert/strict";
import { createVoiceoverRecorder } from "../public/voiceover.js";

function fakeRecorderFactory() {
  const recorders = [];
  class FakeRecorder {
    static isTypeSupported(type) { return type.startsWith("audio/webm"); }
    constructor(stream, options = {}) {
      this.stream = stream;
      this.mimeType = options.mimeType || "audio/webm";
      this.state = "inactive";
      recorders.push(this);
    }
    start() { this.state = "recording"; }
    stop() {
      if (this.state !== "recording") return;
      this.state = "inactive";
      this.ondataavailable?.({ data: new Blob(["voice"], { type: this.mimeType }) });
      this.onstop?.();
    }
  }
  return { FakeRecorder, recorders };
}

function fakeStream() {
  const track = { stopped: false, stop() { this.stopped = true; } };
  return { track, stream: { getTracks: () => [track] } };
}

test("recorder requests microphone only on start and cleans tracks after stop", async () => {
  const { FakeRecorder, recorders } = fakeRecorderFactory();
  const { track, stream } = fakeStream();
  let completed = null;
  const states = [];
  const recorder = createVoiceoverRecorder({
    mediaDevices: { getUserMedia: async constraints => {
      assert.deepEqual(constraints, { audio: true });
      return stream;
    }},
    MediaRecorderClass: FakeRecorder,
    onState: state => states.push(state),
    onComplete: blob => { completed = blob; }
  });
  assert.equal(recorders.length, 0);
  await recorder.start();
  assert.equal(recorders.length, 1);
  assert.equal(recorders[0].state, "recording");
  recorder.stop();
  assert.equal(track.stopped, true);
  assert.equal(completed.size, 5);
  assert.ok(states.includes("recording"));
  assert.ok(states.includes("ready"));
});

test("permission denial reports an error without leaving a live stream", async () => {
  const states = [];
  const recorder = createVoiceoverRecorder({
    mediaDevices: { getUserMedia: async () => { throw new Error("denied"); } },
    MediaRecorderClass: fakeRecorderFactory().FakeRecorder,
    onState: state => states.push(state)
  });
  await assert.rejects(recorder.start(), /denied/);
  assert.ok(states.includes("error"));
  assert.equal(recorder.isRecording(), false);
});

test("cancel discards the recording and stops every microphone track", async () => {
  const { FakeRecorder } = fakeRecorderFactory();
  const { track, stream } = fakeStream();
  let completed = false;
  const recorder = createVoiceoverRecorder({
    mediaDevices: { getUserMedia: async () => stream },
    MediaRecorderClass: FakeRecorder,
    onComplete: () => { completed = true; }
  });
  await recorder.start();
  recorder.cancel();
  assert.equal(track.stopped, true);
  assert.equal(completed, false);
  assert.equal(recorder.isRecording(), false);
});

test("recording stops and discards data when its byte limit is exceeded", async () => {
  const { FakeRecorder, recorders } = fakeRecorderFactory();
  const { track, stream } = fakeStream();
  const states = [];
  const recorder = createVoiceoverRecorder({
    mediaDevices: { getUserMedia: async () => stream },
    MediaRecorderClass: FakeRecorder,
    maxBytes: 2,
    onState: state => states.push(state)
  });
  await recorder.start();
  recorders[0].ondataavailable({ data: new Blob(["too large"]) });
  assert.equal(track.stopped, true);
  assert.ok(states.includes("error"));
  assert.equal(recorder.isRecording(), false);
});

test("recorder refuses to start when browser capture APIs are unavailable", async () => {
  const recorder = createVoiceoverRecorder({ mediaDevices: null, MediaRecorderClass: null });
  await assert.rejects(recorder.start(), /not supported/);
});
