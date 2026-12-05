import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { runInNewContext } from "node:vm";

const helperUrl = new URL("../public/audio-waveform.js", import.meta.url);
const htmlUrl = new URL("../public/index.html", import.meta.url);
const [helperSource, html] = await Promise.all([
  readFile(helperUrl, "utf8"),
  readFile(htmlUrl, "utf8")
]);
const sandbox = {};
runInNewContext(helperSource, sandbox);
const buildAudioWaveformSamples = sandbox.buildAudioWaveformSamples;

test("waveform peaks cover every sample and normalize deterministically", () => {
  assert.deepEqual(
    Array.from(buildAudioWaveformSamples(Float32Array.from([0, -0.25, 0.5, 0.1, -1, 0.2]), 3)),
    [0.25, 0.5, 1]
  );
});

test("short audio buffers use only non-empty waveform bins", () => {
  assert.deepEqual(Array.from(buildAudioWaveformSamples(Float32Array.from([0.2, -0.4, 0.1]), 96)), [0.5, 1, 0.25]);
  assert.deepEqual(Array.from(buildAudioWaveformSamples(Float32Array.from([-0.75]), 96)), [1]);
});

test("silent audio returns bounded zero peaks", () => {
  assert.deepEqual(Array.from(buildAudioWaveformSamples(new Float32Array(8), 96)), Array(8).fill(0));
});

test("waveform output is capped at 128 normalized peaks", () => {
  const samples = Array.from(buildAudioWaveformSamples(new Float32Array(1024).fill(0.5), 128));
  assert.equal(samples.length, 128);
  assert.ok(samples.every((peak) => peak === 1));
});

test("non-finite samples do not poison waveform output", () => {
  assert.deepEqual(Array.from(buildAudioWaveformSamples([NaN, Infinity, -0.5, 0], 2)), [0, 1]);
});

test("empty buffers and invalid bin limits are rejected", () => {
  assert.throws(() => buildAudioWaveformSamples([], 96), /non-empty/);
  assert.throws(() => buildAudioWaveformSamples([1], 0), /1 to 128/);
  assert.throws(() => buildAudioWaveformSamples([1], 129), /1 to 128/);
  assert.throws(() => buildAudioWaveformSamples([1], 1.5), /1 to 128/);
});

test("Studio loads the shared waveform helper before media import can use it", () => {
  assert.match(html, /<script src="\/audio-waveform\.js"><\/script>/);
  assert.match(html, /buildAudioWaveformSamples\(channel/);
});
