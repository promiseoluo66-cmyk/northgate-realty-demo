"use strict";

export function createVoiceoverRecorder(options = {}) {
    const mediaDevices = options.mediaDevices === undefined
      ? globalThis.navigator?.mediaDevices : options.mediaDevices;
    const Recorder = options.MediaRecorderClass === undefined
      ? globalThis.MediaRecorder : options.MediaRecorderClass;
    const onState = typeof options.onState === "function" ? options.onState : () => {};
    const onComplete = typeof options.onComplete === "function" ? options.onComplete : () => {};
    const maxDurationMs = Number.isFinite(options.maxDurationMs)
      ? Math.min(600000, Math.max(1000, options.maxDurationMs)) : 600000;
    const maxBytes = Number.isSafeInteger(options.maxBytes)
      ? Math.min(50 * 1024 * 1024, Math.max(1, options.maxBytes)) : 45 * 1024 * 1024;
    const schedule = options.setTimer || globalThis.setTimeout;
    const cancelTimer = options.clearTimer || globalThis.clearTimeout;
    let stream = null;
    let recorder = null;
    let chunks = [];
    let byteCount = 0;
    let timer = null;
    let recording = false;
    let startPending = false;
    let cancelRequested = false;
    let sizeExceeded = false;
    let recorderFailure = null;
    let stopReason = "manual";
    let generation = 0;

    function state(name, detail = {}) {
      try { onState(name, detail); } catch (_) {}
    }

    function stopTracks(target = stream) {
      if (!target || typeof target.getTracks !== "function") return;
      for (const track of target.getTracks()) {
        try { track.stop(); } catch (_) {}
      }
      if (target === stream) stream = null;
    }

    function clearLimitTimer() {
      if (timer !== null) cancelTimer(timer);
      timer = null;
    }

    function cleanup() {
      clearLimitTimer();
      stopTracks();
      recording = false;
      startPending = false;
      recorder = null;
    }

    function finish() {
      const completedRecorder = recorder;
      clearLimitTimer();
      stopTracks();
      recording = false;
      startPending = false;
      recorder = null;
      if (cancelRequested) {
        chunks = [];
        byteCount = 0;
        state("cancelled");
        return;
      }
      if (recorderFailure || sizeExceeded) {
        chunks = [];
        byteCount = 0;
        state("error", { message: recorderFailure || "Recording exceeded the 45 MB safety limit." });
        return;
      }
      const mimeType = completedRecorder?.mimeType ||
        chunks.find(chunk => chunk.type)?.type || "audio/webm";
      const blob = new Blob(chunks, { type: mimeType });
      chunks = [];
      byteCount = 0;
      if (!blob.size || blob.size > maxBytes) {
        state("error", { message: "The recording is empty or exceeds the 45 MB safety limit." });
        return;
      }
      try {
        onComplete(blob, mimeType, { stop_reason: stopReason });
        state("ready", { size_bytes: blob.size, stop_reason: stopReason });
      } catch (error) {
        state("error", { message: error?.message || "Could not prepare the recording." });
      }
    }

    function stop(reason = "manual") {
      if (!recorder || recorder.state !== "recording") return false;
      stopReason = reason;
      state("stopping", { reason });
      try { recorder.stop(); }
      catch (error) {
        recorderFailure = error?.message || "The browser could not stop the recording.";
        cleanup();
        state("error", { message: recorderFailure });
      }
      return true;
    }

    async function start() {
      if (recording || startPending) throw new Error("A voiceover recording is already active.");
      if (!mediaDevices?.getUserMedia || typeof Recorder !== "function") {
        state("unavailable");
        throw new Error("Voice recording is not supported by this browser.");
      }
      startPending = true;
      cancelRequested = false;
      sizeExceeded = false;
      recorderFailure = null;
      stopReason = "manual";
      chunks = [];
      byteCount = 0;
      const session = ++generation;
      state("requesting");
      try {
        const pendingStream = mediaDevices.getUserMedia({ audio: true });
        const acquiredStream = await pendingStream;
        if (session !== generation || cancelRequested) {
          stopTracks(acquiredStream);
          startPending = false;
          return false;
        }
        stream = acquiredStream;
        const candidates = [
          "audio/webm;codecs=opus",
          "audio/ogg;codecs=opus",
          "audio/webm",
          "audio/ogg"
        ];
        const supported = typeof Recorder.isTypeSupported === "function"
          ? candidates.find(type => Recorder.isTypeSupported(type)) : "";
        recorder = supported ? new Recorder(stream, { mimeType: supported }) : new Recorder(stream);
        const actualMime = String(recorder.mimeType || supported || "").toLowerCase();
        if (actualMime && !actualMime.startsWith("audio/webm") && !actualMime.startsWith("audio/ogg")) {
          throw new Error("This browser's recording format is not supported for private audio import.");
        }
        recorder.ondataavailable = event => {
          if (cancelRequested || sizeExceeded || !event?.data || !event.data.size) return;
          if (byteCount + event.data.size > maxBytes) {
            sizeExceeded = true;
            stop("size_limit");
            return;
          }
          chunks.push(event.data);
          byteCount += event.data.size;
        };
        recorder.onerror = event => {
          recorderFailure = event?.error?.message || "The browser reported a microphone recording error.";
          stop("error");
        };
        recorder.onstop = finish;
        recorder.start(1000);
        recording = true;
        startPending = false;
        state("recording", { max_duration_ms: maxDurationMs, max_bytes: maxBytes });
        timer = schedule(() => stop("duration_limit"), maxDurationMs);
        return true;
      } catch (error) {
        if (session !== generation || cancelRequested) {
          cleanup();
          return false;
        }
        cleanup();
        state("error", { message: error?.message || "Microphone access failed." });
        throw error;
      }
    }

    function cancel() {
      cancelRequested = true;
      generation += 1;
      clearLimitTimer();
      if (recorder && recorder.state === "recording") {
        stop("cancel");
      } else {
        cleanup();
        chunks = [];
        byteCount = 0;
        state("cancelled");
      }
    }

    return {
      start,
      stop: () => stop("manual"),
      cancel,
      destroy: cancel,
      isRecording: () => recording || startPending
    };
  }

  if (typeof document !== "undefined") {
  const startButton = document.getElementById("studio-voiceover-start");
  if (startButton) {
    startButton.disabled = !(
      globalThis.navigator?.mediaDevices?.getUserMedia &&
      typeof globalThis.MediaRecorder === "function"
    );
    if (startButton.disabled) {
      const status = document.getElementById("studio-voiceover-status");
      if (status) status.textContent = "Voice recording is unavailable in this browser. You can still import an existing audio file.";
    }
  }
}
globalThis.VideoEditorVoiceover = { createVoiceoverRecorder };
