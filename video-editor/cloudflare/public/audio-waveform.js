(function (root) {
  "use strict";

  function buildAudioWaveformSamples(channel, requestedBins = 96) {
    if (!channel || !Number.isSafeInteger(channel.length) || channel.length < 1) {
      throw new TypeError("Waveform analysis requires a non-empty audio channel.");
    }
    if (!Number.isInteger(requestedBins) || requestedBins < 1 || requestedBins > 128) {
      throw new RangeError("Waveform bins must be an integer from 1 to 128.");
    }

    const binCount = Math.min(channel.length, requestedBins);
    const peaks = [];
    let maximum = 0;

    for (let bin = 0; bin < binCount; bin += 1) {
      const start = Math.floor((bin * channel.length) / binCount);
      const end = Math.floor(((bin + 1) * channel.length) / binCount);
      let peak = 0;
      for (let index = start; index < end; index += 1) {
        const sample = Number(channel[index]);
        if (Number.isFinite(sample)) peak = Math.max(peak, Math.abs(sample));
      }
      peaks.push(peak);
      maximum = Math.max(maximum, peak);
    }

    return peaks.map((peak) => maximum > 0
      ? Math.round(Math.min(1, peak / maximum) * 1000) / 1000
      : 0);
  }

  root.buildAudioWaveformSamples = buildAudioWaveformSamples;
})(globalThis);
