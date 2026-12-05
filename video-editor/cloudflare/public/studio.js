(() => {
  "use strict";

  let currentProject = null;
  let currentRevision = null;
  let selectedClipId = "";
  let selectedClipIds = new Set();
  let activeView = "timeline";
  let playheadUs = 0;
  let timelinePixelsPerSecond = 46;
  let skipClipClickUntil = 0;
  let keyframeClipboard = [];
  const TRANSCRIPT_PAGE_SIZE = 50;
  let transcriptPage = 0;
  let transcriptSelection = null;
  let pendingTranscriptCut = null;
  let beatAnalysisClipId = "";

  const byId = (id) => document.getElementById(id);

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatTime(microseconds) {
    const totalSeconds = Math.max(0, Math.floor(Number(microseconds || 0) / 1000000));
    const hours = Math.floor(totalSeconds / 3600);
    const minutes = Math.floor((totalSeconds % 3600) / 60);
    const seconds = totalSeconds % 60;
    return hours > 0
      ? [hours, minutes, seconds].map((value) => String(value).padStart(2, "0")).join(":")
      : [minutes, seconds].map((value) => String(value).padStart(2, "0")).join(":");
  }

  function formatBytes(value) {
    const bytes = Number(value || 0);
    if (!Number.isFinite(bytes) || bytes <= 0) return "Size unavailable";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }

  function flattenClips(project) {
    const rows = [];
    (Array.isArray(project.tracks) ? project.tracks : []).forEach((track) => {
      (Array.isArray(track.clips) ? track.clips : []).forEach((clip) => {
        rows.push({ track, clip });
      });
    });
    return rows;
  }

  function findSelectedClip() {
    if (!currentProject || !selectedClipId) return null;
    return flattenClips(currentProject).find((item) => item.clip.id === selectedClipId) || null;
  }

  function secondsToUs(value) {
    const seconds = Number(value);
    if (!Number.isFinite(seconds) || seconds < 0) throw new Error("Enter a valid time in seconds.");
    return Math.round(seconds * 1000000);
  }

  function setPlayhead(value, syncPreview = true) {
    const maxUs = timelineEndUs();
    playheadUs = Math.max(0, Math.min(Number(value) || 0, maxUs || Number(value) || 0));
    const slider = byId("timeline-seek");
    const output = byId("playhead-time");
    if (slider) {
      slider.max = String(Math.max(1000000, maxUs));
      slider.value = String(playheadUs);
    }
    if (output) output.textContent = formatTime(playheadUs);
    document.querySelectorAll(".timeline-playhead").forEach((line) => {
      line.style.left = (playheadUs / 1000000 * timelinePixelsPerSecond) + "px";
    });
    if (syncPreview) {
      const video = byId("studio-preview");
      if (video && Number.isFinite(video.duration)) {
        const previewMediaId = video.dataset.mediaId || "source-video";
        const mainClip = flattenClips(currentProject || {}).find(({clip}) =>
          clip.kind === "video" && clip.media_id === previewMediaId &&
          playheadUs >= Number(clip.start_us || 0) &&
          playheadUs <= Number(clip.start_us || 0) + Number(clip.duration_us || 0));
        const desired = video.dataset.previewMode === "composite"
          ? playheadUs / 1000000
          : mainClip
            ? (Number(mainClip.clip.source_in_us || 0) +
              (playheadUs - Number(mainClip.clip.start_us || 0)) *
              Number(mainClip.clip.playback_rate || 1)) / 1000000
            : 0;
        const safeTime = Math.max(0, Math.min(Math.max(0, video.duration - 0.04), desired));
        if (Math.abs(video.currentTime - safeTime) > 0.08) video.currentTime = safeTime;
      }
    }
  }

  function timelineEndUs() {
    const clipEnd = flattenClips(currentProject || {}).reduce((end, item) =>
      Math.max(end, Number(item.clip.start_us || 0) + Number(item.clip.duration_us || 0)), 0);
    const markerEnd = (currentProject?.markers || []).reduce((end, marker) =>
      Math.max(end, Number(marker.time_us || 0)), 0);
    return Math.max(0, clipEnd, markerEnd);
  }

  function navigateTimelineEdit(direction) {
    if (!currentProject || (direction !== -1 && direction !== 1)) return;
    const points = flattenClips(currentProject).flatMap(({clip}) => [
      Number(clip.start_us || 0),
      Number(clip.start_us || 0) + Number(clip.duration_us || 0)
    ]).concat((currentProject.markers || []).map((marker) => Number(marker.time_us || 0)))
      .filter((value) => Number.isFinite(value) && value >= 0);
    const candidates = points.filter((value) =>
      direction < 0 ? value < playheadUs : value > playheadUs);
    if (!candidates.length) return;
    const target = direction < 0
      ? Math.max(...candidates)
      : Math.min(...candidates);
    setPlayhead(target);
  }

  function fitTimelineToViewport() {
    const zoomInput = byId("timeline-zoom");
    if (!zoomInput || !currentProject) return;
    const endUs = timelineEndUs();
    if (endUs <= 0) {
      zoomInput.value = "100";
    } else {
      const viewport = byId("timeline-scroll");
      const viewportWidth = Number(viewport?.clientWidth) ||
        Number(document.documentElement?.clientWidth) || 360;
      const availableLaneWidth = Math.max(1, viewportWidth - 116);
      const rawZoom = (availableLaneWidth * 100) / (46 * (endUs / 1000000));
      const steppedZoom = Math.floor(rawZoom / 10) * 10;
      zoomInput.value = String(Math.max(50, Math.min(200, steppedZoom)));
    }
    zoomInput.dispatchEvent(new Event("input", {bubbles: true}));
  }

  function handleTimelineKeydown(event) {
    const surface = byId("timeline-scroll");
    if (!surface || event.target !== surface) return;
    const tagName = String(event.target.tagName || "").toUpperCase();
    if (["INPUT", "SELECT", "TEXTAREA", "BUTTON"].includes(tagName) ||
        event.target.isContentEditable) return;
    const profile = currentProject?.video_profile || {};
    const frameRate = profile.frame_rate || {};
    const numerator = Number(frameRate.numerator);
    const denominator = Number(frameRate.denominator);
    const fps = Number.isFinite(numerator) && numerator > 0 &&
      Number.isFinite(denominator) && denominator > 0
        ? numerator / denominator : 30;
    const frameDurationUs = Math.max(1, Math.round(1000000 / fps));
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setPlayhead(Math.max(0, playheadUs - frameDurationUs));
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      setPlayhead(Math.min(timelineEndUs(), playheadUs + frameDurationUs));
    } else if (event.key === "Home") {
      event.preventDefault();
      setPlayhead(0);
    } else if (event.key === "End") {
      event.preventDefault();
      setPlayhead(timelineEndUs());
    }
  }

  async function submitOperations(toolCalls, confirmedTools = [], expectedRevision = null) {
    if (!Array.isArray(toolCalls) || !toolCalls.length) return;
    if (typeof window.applyStudioOperations !== "function") {
      throw new Error("The authenticated Studio editing connection is not ready.");
    }
    return window.applyStudioOperations(toolCalls, confirmedTools, expectedRevision);
  }

  function refreshBilingualTrackSelectors() {
    if (!currentProject) return;
    const languageTrackIds = (currentProject.tracks || [])
      .filter((track) => track.type === "text" && Boolean(track.language))
      .slice().sort((a, b) => Number(a.order || 0) - Number(b.order || 0));
    const first = byId("studio-bilingual-first-track");
    const second = byId("studio-bilingual-second-track");
    if (!first || !second) return;
    const previousFirst = first.value;
    const previousSecond = second.value;
    const populate = (select) => {
      select.replaceChildren();
      languageTrackIds.forEach((track) => {
        const option = element("option", "", (track.name || "Text track") + " · " + track.language);
        option.value = track.id;
        select.append(option);
      });
      select.disabled = languageTrackIds.length < 2;
    };
    populate(first);
    populate(second);
    const valid = (id) => languageTrackIds.some((track) => track.id === id);
    first.value = valid(previousFirst) ? previousFirst : (languageTrackIds[0]?.id || "");
    const fallbackSecond = languageTrackIds.find((track) => track.id !== first.value)?.id || "";
    second.value = valid(previousSecond) && previousSecond !== first.value
      ? previousSecond : fallbackSecond;
  }

  function fillTrackSelector() {
    const select = byId("manage-track");
    if (!select || !currentProject) return;
    const previous = select.value;
    select.replaceChildren();
    (currentProject.tracks || []).slice()
      .sort((a, b) => Number(a.order || 0) - Number(b.order || 0))
      .forEach((track) => {
        const option = element("option", "",
          track.name + " · " + track.type + (track.language ? " · " + track.language : "") +
          (track.solo ? " · SOLO" : "") +
          (track.visible === false ? " · HIDDEN" : "") +
          (track.muted ? " · MUTED" : "") +
          (track.enabled === false ? " · OFF" : ""));
        option.value = track.id;
        select.append(option);
      });
    if ((currentProject.tracks || []).some((track) => track.id === previous)) select.value = previous;
    select.dispatchEvent(new Event("change"));
  }

  function selectedTrack() {
    if (!currentProject) return null;
    const id = byId("manage-track")?.value;
    return (currentProject.tracks || []).find((track) => track.id === id) || null;
  }

  function snapStart(proposedUs, trackId, clipId) {
    if (byId("timeline-snap-toggle")?.checked === false || !currentProject) return proposedUs;
    let best = proposedUs;
    let bestDistance = 150000;
    const selected = flattenClips(currentProject).find((item) => item.clip.id === clipId);
    const groupId = selected?.clip.group_id;
    const excluded = new Set([clipId]);
    if (groupId) (currentProject.clip_groups || []).filter((g) => g.id === groupId)
      .forEach((g) => (g.clip_ids || []).forEach((id) => excluded.add(id)));
    const candidates = [playheadUs, ...(currentProject.markers || []).map((m) => Number(m.time_us || 0))];
    (currentProject.tracks || []).filter((track) => track.locked !== true).forEach((track) => {
      (track.clips || []).filter((clip) => !excluded.has(clip.id)).forEach((clip) => {
        candidates.push(Number(clip.start_us || 0));
        candidates.push(Number(clip.start_us || 0) + Number(clip.duration_us || 0));
      });
    });
    candidates.forEach((candidate) => {
      const distance = Math.abs(candidate - proposedUs);
      if (distance < bestDistance) { best = candidate; bestDistance = distance; }
    });
    return best;
  }

  function bindClipDrag(button, clip, originalTrack, lane) {
    let gesture = null;
    button.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || originalTrack.locked) return;
      const handle = event.target.closest(".clip-handle");
      gesture = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        mode: handle?.classList.contains("clip-handle-left") ? "trim-left" :
          handle?.classList.contains("clip-handle-right") ? "trim-right" : "move",
        moved: false,
        originalStart: Number(clip.start_us || 0),
        originalDuration: Number(clip.duration_us || 0),
        sourceIn: Number(clip.source_in_us || 0),
        sourceOut: Number(clip.source_out_us ??
          (clip.source_in_us || 0) + Number(clip.duration_us || 0) * Number(clip.playback_rate || 1)),
        trackId: originalTrack.id,
        startLeft: Number(clip.start_us || 0) / 1000000 * timelinePixelsPerSecond,
        startWidth: Number(clip.duration_us || 0) / 1000000 * timelinePixelsPerSecond
      };
      try { button.setPointerCapture(event.pointerId); } catch (_) {}
    });
    button.addEventListener("pointermove", (event) => {
      if (!gesture || gesture.pointerId !== event.pointerId) return;
      const dx = event.clientX - gesture.startX;
      if (!gesture.moved && Math.abs(dx) < 4) return;
      gesture.moved = true;
      event.preventDefault();
      if (gesture.mode === "move") button.style.left = Math.max(0, gesture.startLeft + dx) + "px";
      else if (gesture.mode === "trim-left") {
        const width = Math.max(20, gesture.startWidth - dx);
        button.style.left = Math.max(0, gesture.startLeft + dx) + "px";
        button.style.width = width + "px";
      } else button.style.width = Math.max(20, gesture.startWidth + dx) + "px";
    });
    button.addEventListener("pointerup", async (event) => {
      if (!gesture || gesture.pointerId !== event.pointerId) return;
      const state = gesture;
      gesture = null;
      if (!state.moved) return;
      event.preventDefault();
      skipClipClickUntil = Date.now() + 500;
      const deltaUs = Math.round((event.clientX - state.startX) / timelinePixelsPerSecond * 1000000);
      const drop = document.elementFromPoint(event.clientX, event.clientY)?.closest(".timeline-lane");
      const targetTrackId = drop?.dataset.trackId || state.trackId;
      try {
        if (state.mode === "move") {
          const startUs = snapStart(Math.max(0, state.originalStart + deltaUs), targetTrackId, clip.id);
          await submitOperations([{
            name: "timeline.move_clip",
            arguments: { clip_id: clip.id, start_us: startUs, track_id: targetTrackId }
          }]);
        } else {
          if (clip.kind === "text") throw new Error("Text clips cannot be source-trimmed.");
          const rate = Number(clip.playback_rate || 1);
          if (state.mode === "trim-left") {
            const sourceIn = Math.max(0, state.sourceIn + Math.round(deltaUs * rate));
            const actualDelta = Math.round((sourceIn - state.sourceIn) / rate);
            const sourceOut = state.sourceOut;
            if (sourceOut <= sourceIn || state.originalStart + actualDelta < 0) {
              throw new Error("That trim would create an invalid clip range.");
            }
            await submitOperations([
              { name: "timeline.trim_clip", arguments: {
                clip_id: clip.id, source_in_us: sourceIn, source_out_us: sourceOut
              }},
              { name: "timeline.move_clip", arguments: {
                clip_id: clip.id, start_us: state.originalStart + actualDelta
              }}
            ]);
          } else {
            const asset = (currentProject.assets || []).find((item) => item.id === clip.media_id);
            const cap = asset?.duration_us ? Number(asset.duration_us) : Number.MAX_SAFE_INTEGER;
            const sourceOut = Math.min(cap, state.sourceOut + Math.round(deltaUs * rate));
            if (sourceOut <= state.sourceIn) throw new Error("That trim would make the clip shorter than its source in point.");
            await submitOperations([{ name: "timeline.trim_clip", arguments: {
              clip_id: clip.id, source_in_us: state.sourceIn, source_out_us: sourceOut
            }}]);
          }
        }
      } catch (error) {
        const status = byId("render-status");
        if (status) {
          status.textContent = error.message;
          status.className = "status error";
        }
        renderTimeline();
      }
    });
    button.addEventListener("pointercancel", () => {
      gesture = null;
      renderTimeline();
    });
  }

  function renderKeyframeGraph() {
    const host = byId("keyframe-graph");
    if (!host) return;
    host.replaceChildren();
    const item = findSelectedClip();
    const property = byId("keyframe-property")?.value || "scale_x";
    if (!item) {
      host.append(element("p", "graph-hint", "Select a clip to inspect or edit its keyframe curve."));
      return;
    }
    const clip = item.clip;
    const keyframes = (clip.keyframes || [])
      .filter((frame) => frame.property === property)
      .slice().sort((a, b) => Number(a.time_us) - Number(b.time_us));
    const duration = Math.max(1, Number(clip.duration_us || 1));
    const zoomControl = byId("keyframe-graph-zoom");
    const panControl = byId("keyframe-graph-pan");
    const zoom = Math.max(1, Number(zoomControl?.value || 100) / 100);
    const panRatio = Math.max(0, Math.min(1, Number(panControl?.value || 0) / 100));
    const visibleDuration = duration / zoom;
    const panUs = Math.max(0, duration - visibleDuration) * panRatio;
    const limits = {
      position_x: [-1000, 1000], position_y: [-1000, 1000],
      scale_x: [0, 4], scale_y: [0, 4], rotation_deg: [-180, 180],
      opacity: [0, 1], playback_rate: [0.05, 16], volume_db: [-96, 24],
      crop_x: [0, 1], crop_y: [0, 1], crop_width: [0.001, 1], crop_height: [0.001, 1]
    };
    let [minValue, maxValue] = limits[property] || [0, 1];
    const values = keyframes.map((frame) => Number(frame.value)).filter(Number.isFinite);
    if (values.length) {
      minValue = Math.min(minValue, ...values);
      maxValue = Math.max(maxValue, ...values);
    }
    if (maxValue <= minValue) maxValue = minValue + 1;
    const width = 560, height = 190, left = 38, right = 14, top = 14, bottom = 28;
    const plotWidth = width - left - right, plotHeight = height - top - bottom;
    const xFor = (time) => left + ((Number(time) - panUs) / visibleDuration) * plotWidth;
    const yFor = (value) => top + ((maxValue - Number(value)) / (maxValue - minValue)) * plotHeight;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", property + " keyframe graph for " + clip.id);
    const svgNode = (tag, attributes = {}) => {
      const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
      Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, String(value)));
      return node;
    };
    for (let index = 0; index <= 4; index += 1) {
      const y = top + plotHeight * index / 4;
      svg.append(svgNode("line", {x1:left,y1:y,x2:width-right,y2:y,class:"graph-grid"}));
      const value = maxValue - (maxValue - minValue) * index / 4;
      const label = svgNode("text", {x:left-6,y:y+3,"text-anchor":"end",class:"graph-label"});
      label.textContent = Number(value.toFixed(2)).toString();
      svg.append(label);
    }
    for (let index = 0; index <= 4; index += 1) {
      const x = left + plotWidth * index / 4;
      svg.append(svgNode("line", {x1:x,y1:top,x2:x,y2:height-bottom,class:"graph-grid"}));
      const seconds = (panUs + visibleDuration * index / 4) / 1000000;
      const label = svgNode("text", {x,y:height-8,"text-anchor":"middle",class:"graph-label"});
      label.textContent = formatTime(seconds * 1000000);
      svg.append(label);
    }
    if (keyframes.length) {
      const easing=(t,mode,leftBezier)=>{
        t=Math.max(0,Math.min(1,t));if(mode==="hold")return 0;
        if(mode==="ease_in"||mode==="ease_in_cubic")return t*t*t;
        if(mode==="ease_out"||mode==="ease_out_cubic")return 1-Math.pow(1-t,3);
        if(mode==="ease_in_out"||mode==="ease_in_out_cubic")return t<.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2;
        if(mode==="ease_in_quad")return t*t;if(mode==="ease_out_quad")return 1-(1-t)*(1-t);
        if(mode==="ease_in_out_quad")return t<.5?2*t*t:1-Math.pow(-2*t+2,2)/2;
        if(mode==="ease_in_quart")return t*t*t*t;if(mode==="ease_out_quart")return 1-Math.pow(1-t,4);
        if(mode==="ease_in_out_quart")return t<.5?8*t*t*t*t:1-Math.pow(-2*t+2,4)/2;
        if(mode==="smoothstep")return t*t*(3-2*t);
        if(mode==="bezier"){
          const curve=leftBezier||{x1:.25,y1:.1,x2:.25,y2:1};
          const cubic=(u,a,b)=>3*(1-u)*(1-u)*u*a+3*(1-u)*u*u*b+u*u*u;
          let low=0,high=1;
          for(let n=0;n<24;n++){const mid=(low+high)/2;if(cubic(mid,curve.x1,curve.x2)<t)low=mid;else high=mid;}
          return cubic((low+high)/2,curve.y1,curve.y2);
        }
        return t;
      };
      const samples=[];
      for(let i=0;i<keyframes.length-1;i++){
        const left=keyframes[i],right=keyframes[i+1],mode=left.interpolation||"linear";
        for(let step=0;step<=24;step++){if(i&&step===0)continue;const t=step/24,e=easing(t,mode,left.bezier);
          const time=Number(left.time_us)+(Number(right.time_us)-Number(left.time_us))*t;
          const value=Number(left.value)+(Number(right.value)-Number(left.value))*e;
          samples.push(xFor(time)+","+yFor(value));}
      }
      if(keyframes.length===1)samples.push(xFor(keyframes[0].time_us)+","+yFor(keyframes[0].value));
      svg.append(svgNode("polyline",{points:samples.join(" "),class:"graph-line"}));
    }
    const playheadLocal=Math.max(0,Math.min(duration,playheadUs-Number(clip.start_us||0)));
    if(playheadLocal>=panUs&&playheadLocal<=panUs+visibleDuration){
      const markerX=xFor(playheadLocal);
      svg.append(svgNode("line",{x1:markerX,y1:top,x2:markerX,y2:height-bottom,stroke:"#ffcf70","stroke-width":2,"stroke-dasharray":"4 3","aria-hidden":"true"}));
    }
    keyframes.forEach((frame) => {
      const point = svgNode("circle", {
        cx:xFor(frame.time_us),cy:yFor(frame.value),r:7,class:"graph-point",
        tabindex:0,role:"slider",
        "aria-label":property+" at "+formatTime(frame.time_us)+", value "+frame.value,
        "aria-valuemin":minValue,"aria-valuemax":maxValue,"aria-valuenow":frame.value
      });
      point.addEventListener("click", () => {
        if (byId("keyframe-time")) byId("keyframe-time").value = String(Number(frame.time_us) / 1000000);
        if (byId("keyframe-value")) byId("keyframe-value").value = String(frame.value);
      });
      point.addEventListener("pointerdown", (event) => {
        event.stopPropagation();
        event.preventDefault();
        try { point.setPointerCapture(event.pointerId); } catch (_) {}
        const update = (moveEvent) => {
          const rect = svg.getBoundingClientRect();
          const scaleX = width / Math.max(1, rect.width);
          const scaleY = height / Math.max(1, rect.height);
          const localX = (moveEvent.clientX - rect.left) * scaleX;
          const localY = (moveEvent.clientY - rect.top) * scaleY;
          const boundedX = Math.max(left, Math.min(width-right, localX));
          const boundedY = Math.max(top, Math.min(height-bottom, localY));
          const nextTime = Math.round(Math.max(0, Math.min(duration,
            panUs+((boundedX-left)/plotWidth)*visibleDuration)));
          const nextValue = maxValue - ((boundedY-top)/plotHeight)*(maxValue-minValue);
          point.setAttribute("cx", String(boundedX));
          point.setAttribute("cy", String(boundedY));
          point.setAttribute("aria-valuenow", String(nextValue));
          point.dataset.nextValue = String(nextValue);
          point.dataset.nextTime = String(nextTime);
        };
        const finish = async (upEvent) => {
          point.removeEventListener("pointermove", update);
          point.removeEventListener("pointerup", finish);
          point.removeEventListener("pointercancel", cancel);
          const nextValue = Number(point.dataset.nextValue);
          const nextTime = Number(point.dataset.nextTime);
          delete point.dataset.nextValue;
          delete point.dataset.nextTime;
          const movedTime = Number.isSafeInteger(nextTime) && nextTime !== Number(frame.time_us);
          const changedValue = Number.isFinite(nextValue) && Math.abs(nextValue-Number(frame.value)) > 0.0001;
          if (movedTime || changedValue) {
            if(movedTime&&keyframes.some(other=>other!==frame&&Number(other.time_us)===nextTime)){
              const status=byId("render-status");
              if(status){status.textContent="A keyframe already exists at that time. Move to an empty time to avoid replacing it.";status.className="status error";}
              renderKeyframeGraph();return;
            }
            const calls = [];
            if (movedTime) calls.push({name:"animation.remove_keyframe",arguments:{
              clip_id:clip.id,property,time_us:Number(frame.time_us),
              sync_linked:property === "playback_rate" && Boolean(byId("keyframe-sync-linked-speed")?.checked)
            }});
            const args = {
              clip_id:clip.id,property,time_us:movedTime?nextTime:Number(frame.time_us),
              value:changedValue?Number(nextValue.toFixed(4)):Number(frame.value),
              interpolation:frame.interpolation || "linear"
            };
            if (property === "playback_rate") {
              args.sync_linked = Boolean(byId("keyframe-sync-linked-speed")?.checked);
              args.preserve_pitch = Boolean(byId("clip-preserve-pitch")?.checked ?? true);
            }
            if (frame.bezier) args.bezier = frame.bezier;
            calls.push({name:"animation.set_keyframe",arguments:args});
            try { await submitOperations(calls); }
            catch (error) {
              const status = byId("render-status");
              if (status) { status.textContent=error.message; status.className="status error"; }
              renderKeyframeGraph();
            }
          } else renderKeyframeGraph();
        };
        const cancel = () => {
          point.removeEventListener("pointermove", update);
          point.removeEventListener("pointerup", finish);
          point.removeEventListener("pointercancel", cancel);
          renderKeyframeGraph();
        };
        point.addEventListener("pointermove", update);
        point.addEventListener("pointerup", finish);
        point.addEventListener("pointercancel", cancel);
      });
      point.addEventListener("keydown", async (event) => {
        if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
        event.preventDefault();
        const step = property === "opacity" ? 0.01 : property === "playback_rate" ? 0.05 : 1;
        const delta = event.key === "ArrowUp" ? step : -step;
        const nextValue = Math.max(minValue, Math.min(maxValue, Number(frame.value)+delta));
        const args = {clip_id:clip.id,property,time_us:Number(frame.time_us),
          value:Number(nextValue.toFixed(4)),interpolation:frame.interpolation || "linear"};
        if (property === "playback_rate") {
              args.sync_linked = Boolean(byId("keyframe-sync-linked-speed")?.checked);
              args.preserve_pitch = Boolean(byId("clip-preserve-pitch")?.checked ?? true);
            }
        if (frame.bezier) args.bezier=frame.bezier;
        try { await submitOperations([{name:"animation.set_keyframe",arguments:args}]); }
        catch (error) {
          const status=byId("render-status");
          if(status){status.textContent=error.message;status.className="status error";}
        }
      });
      svg.append(point);
    });
    svg.addEventListener("pointerup", async (event) => {
      if (event.target !== svg && event.target.tagName.toLowerCase() !== "line" &&
          event.target.tagName.toLowerCase() !== "text") return;
      if (event.target.tagName.toLowerCase() === "text") return;
      const rect = svg.getBoundingClientRect();
      const scaleX = width / Math.max(1, rect.width);
      const scaleY = height / Math.max(1, rect.height);
      const x = Math.max(left, Math.min(width-right, (event.clientX-rect.left)*scaleX));
      const y = Math.max(top, Math.min(height-bottom, (event.clientY-rect.top)*scaleY));
      const time = Math.max(0, Math.min(duration, panUs+((x-left)/plotWidth)*visibleDuration));
      const value = maxValue - ((y-top)/plotHeight)*(maxValue-minValue);
      const args={clip_id:clip.id,property,time_us:Math.round(time),
        value:Number(value.toFixed(4)),interpolation:byId("keyframe-interpolation")?.value || "linear"};
      if (property === "playback_rate") {
              args.sync_linked = Boolean(byId("keyframe-sync-linked-speed")?.checked);
              args.preserve_pitch = Boolean(byId("clip-preserve-pitch")?.checked ?? true);
            }
      try { await submitOperations([{name:"animation.set_keyframe",arguments:args}]); }
      catch(error) {
        const status=byId("render-status");
        if(status){status.textContent=error.message;status.className="status error";}
      }
    });
    host.append(svg);
    if (!keyframes.length) {
      host.append(element("p","graph-hint","No points yet. Tap the graph to create the first keyframe."));
    }
  }

  function syncKeyframeInterpolationControl() {
    const selected = findSelectedClip();
    const property = byId("keyframe-property")?.value || "scale_x";
    const control = byId("keyframe-interpolation");
    if (!control) return;
    const linearOnly = selected?.clip.kind === "text" && property === "opacity";
    Array.from(control.options).forEach((option) => {
      option.disabled = linearOnly && option.value !== "linear";
    });
    if (linearOnly) control.value = "linear";
  }

  function renderColourEffectStack(selectedItem) {
    const host = byId("studio-colour-effects");
    if (!host) return;
    host.replaceChildren();
    const resetButton = byId("studio-reset-colour-effects");
    const lutSelect=byId("studio-lut-asset");
    if(lutSelect){
      const previous=lutSelect.value;lutSelect.replaceChildren();
      const placeholder=element("option","","Select an imported .cube LUT");placeholder.value="";lutSelect.append(placeholder);
      (currentProject?.assets||[]).filter(asset=>asset.media_type==="lut").forEach(asset=>{
        const option=element("option","",asset.file_name+" · "+asset.id);option.value=asset.id;lutSelect.append(option);
      });
      if([...lutSelect.options].some(option=>option.value===previous))lutSelect.value=previous;
    }
    const supportedTypes = new Set([
      "brightness", "contrast", "saturation", "exposure",
      "temperature", "hue", "color_balance", "curves", "vibrance", "hsl_range",
      "lut3d",
      "film_grain",
      "vignette",
      "sharpen"
    ]);
    const visual = selectedItem && ["video", "image"].includes(selectedItem.clip.kind);
    const effects = visual && Array.isArray(selectedItem.clip.effects)
      ? selectedItem.clip.effects.filter(effect => supportedTypes.has(effect.type))
      : [];
    if (resetButton) {
      resetButton.disabled = !visual || !effects.length || selectedItem.track.locked === true;
    }
    if (!visual) {
      host.append(element("p", "hint", "Select a video or image clip to manage its colour effects."));
      return;
    }
    if (!effects.length) {
      host.append(element("p", "hint", "No colour effects are applied to this clip."));
      return;
    }
    effects.forEach(effect => {
      const row = element("div", "edit-actions");
      const enabled = effect.enabled !== false;
      row.append(element("span", "hint", effect.type.replace("_", " ") + " · " + (enabled ? "Enabled" : "Disabled")));
      const toggle = element("button", "btn secondary", enabled ? "Disable" : "Enable");
      toggle.type = "button";
      toggle.disabled = selectedItem.track.locked === true;
      toggle.addEventListener("click", async () => {
        await run([{
          name: "effect.set_enabled",
          arguments: {clip_id: selectedItem.clip.id, effect_id: effect.id, enabled: !enabled}
        }]);
      });
      const remove = element("button", "btn secondary", "Remove");
      remove.type = "button";
      remove.disabled = selectedItem.track.locked === true;
      remove.addEventListener("click", async () => {
        if (!window.confirm("Remove this colour effect? Undo can restore it.")) return;
        await run([{
          name: "effect.remove",
          arguments: {clip_id: selectedItem.clip.id, effect_id: effect.id}
        }]);
      });
      row.append(toggle, remove);
      host.append(row);
    });
  }

  function updateInspector() {
    const host = byId("studio-clip-inspector");
    const scope = byId("edit-scope");
    if (!host) return;
    host.replaceChildren();
    populateFreezeTrackSelector();
    document.querySelectorAll(".timeline-clip").forEach((button) => {
      const isSelected = selectedClipIds.has(button.dataset.clipId) || button.dataset.clipId === selectedClipId;
      button.classList.toggle("selected", isSelected);
      button.setAttribute("aria-pressed", isSelected ? "true" : "false");
    });
    const groupButton = byId("studio-group-clips");
    const ungroupButton = byId("studio-ungroup-clips");
    if (groupButton) groupButton.disabled = selectedClipIds.size < 2;
    if (ungroupButton) {
      const grouped = currentProject ? flattenClips(currentProject).some((item) =>
        selectedClipIds.has(item.clip.id) && Boolean(item.clip.group_id)) : false;
      ungroupButton.disabled = !grouped;
    }

    const selected = findSelectedClip();
    renderColourEffectStack(selected);
    if (byId("studio-update-graphic")) byId("studio-update-graphic").disabled = !selected || selected.clip.kind !== "graphic";
    const textControlIds = [
      "studio-text-content", "studio-text-family", "studio-text-size",
      "studio-text-fgcolour", "studio-text-highlight-colour", "studio-text-olcolour", "studio-text-outline",
      "studio-text-weight", "studio-text-background-fill", "studio-text-bgcolour",
      "studio-text-bgopacity", "studio-text-pad", "studio-text-shadow-color",
      "studio-text-shadow-x", "studio-text-shadow-y", "studio-text-shadow-opacity",
      "studio-text-shadow-blur", "studio-text-letter-spacing", "studio-text-line-spacing",
      "studio-text-halign", "studio-text-valign", "studio-text-x", "studio-text-y",
      "studio-text-width", "studio-text-height", "studio-save-text"
    ];
    textControlIds.forEach((id) => {
      if (byId(id)) byId(id).disabled = !selected || selected.clip.kind !== "text";
    });
    const rippleDeleteButton = byId("studio-ripple-delete-clip");
    if (rippleDeleteButton) {
      rippleDeleteButton.disabled = !selected || selected.track.locked === true;
      rippleDeleteButton.title = !selected
        ? "Select a clip first."
        : selected.track.locked === true
          ? "Unlock this track before ripple deleting."
          : "Delete this clip and move later clips on the same track left to close the gap.";
    }
    const clipControls = [
      "clip-start-seconds", "clip-speed", "clip-preserve-pitch", "clip-sync-linked-speed",
      "clip-source-in", "clip-source-out", "clip-slip-offset",
      "studio-move-clip", "studio-trim-clip", "studio-slip-clip", "studio-apply-speed", "studio-split-clip",
      "studio-create-freeze-frame", "freeze-duration-seconds", "freeze-track",
      "studio-duplicate-clip", "studio-delete-clip", "studio-remove-keyframe",
      "studio-toggle-track-enabled", "studio-toggle-track-muted",
      "studio-copy-keyframes", "studio-paste-keyframes", "studio-apply-motion-preset", "clip-framing",
      "clip-horizontal", "clip-vertical",
      "clip-crop-x", "clip-crop-y", "clip-crop-width", "clip-crop-height",
      "studio-apply-crop", "studio-reset-crop",
      "clip-position-x", "clip-position-y",
      "clip-scale-x", "clip-scale-y", "clip-rotation",
      "clip-opacity", "clip-anchor-x", "clip-anchor-y",
      "clip-flip-horizontal", "clip-flip-vertical",
      "studio-apply-framing", "studio-apply-transform", "studio-reset-transform", "studio-render-3d-scene",
      "keyframe-property", "keyframe-value", "keyframe-interpolation",
      "keyframe-time", "keyframe-sync-linked-speed", "studio-add-keyframe"
    ];
    clipControls.forEach((id) => { if (byId(id)) byId(id).disabled = !selected; });
    if (!selected) {
      host.append(element("p", "hint", "Select a clip on the timeline to inspect and edit it."));
      if (scope) scope.textContent = "No clip selected. Your next AI request will apply to the project generally.";
      return;
    }

    const clip = selected.clip;
    const track = selected.track;
    const linkedGroup = (currentProject.clip_groups || []).find(group => group.id === clip.group_id);
    const linkedMembers = linkedGroup
      ? flattenClips(currentProject).filter(entry => linkedGroup.clip_ids.includes(entry.clip.id))
      : [];
    const canSyncLinkedSpeed = linkedMembers.length > 1 &&
      linkedMembers.every(entry => ["video", "audio"].includes(entry.clip.kind));
    const asset = (currentProject.assets || []).find((item) => item.id === clip.media_id);
    const transform = clip.transform || {};
    const position = transform.position || {};
    const scale = transform.scale || {};
    const details = [
      ["Clip ID", clip.id],
      ["Type", clip.kind],
      ["Track", track.name + " ( " + track.type + " )"],
      ["Start", formatTime(clip.start_us)],
      ["Duration", formatTime(clip.duration_us)],
      ["Source media", asset ? asset.file_name : (clip.media_id || "Text clip")],
      ["Playback speed", clip.playback_rate ? Number(clip.playback_rate).toFixed(2) + "×" : "1.00×"],
      ...(["video", "audio"].includes(clip.kind)
        ? [["Pitch", (clip.preserve_pitch ?? true) ? "Preserved" : "Speed-shifted"]]
        : []),
      ["Effects", Array.isArray(clip.effects) ? String(clip.effects.length) : "0"],
      ["Keyframes", Array.isArray(clip.keyframes) ? String(clip.keyframes.length) : "0"]
    ];
    if (clip.text && clip.text.content) details.push(["Text", clip.text.content]);
    if (clip.framing) details.push(["Framing", clip.framing.mode]);
    if (clip.crop) details.push(["Manual crop", [
      Math.round(clip.crop.x * 100) + "% left",
      Math.round(clip.crop.y * 100) + "% top",
      Math.round(clip.crop.width * 100) + "% width",
      Math.round(clip.crop.height * 100) + "% height"
    ].join(" · ")]);
    if (transform.flip_horizontal || transform.flip_vertical) {
      details.push(["Flip", [
        transform.flip_horizontal ? "Horizontal" : "",
        transform.flip_vertical ? "Vertical" : ""
      ].filter(Boolean).join(" + ")]);
    }
    if (Number(transform.anchor_x ?? 0.5) !== 0.5 ||
        Number(transform.anchor_y ?? 0.5) !== 0.5) {
      details.push(["Rotation pivot",
        Math.round(Number(transform.anchor_x ?? 0.5) * 100) + "% X · " +
        Math.round(Number(transform.anchor_y ?? 0.5) * 100) + "% Y"]);
    }
    const grid = element("dl", "inspector-grid");
    details.forEach(([label, value]) => {
      grid.append(element("dt", "", label));
      grid.append(element("dd", "", value));
    });
    host.append(grid);

    const setValue = (id, value) => { if (byId(id) && value !== undefined && value !== null) byId(id).value = String(value); };
    if (clip.kind === "graphic" && clip.graphic) {
      const graphic = clip.graphic;
      setValue("studio-graphic-type", graphic.type);
      setValue("studio-graphic-duration", Number(clip.duration_us || 0) / 1000000);
      setValue("studio-graphic-x", Number(graphic.x) * 100);
      setValue("studio-graphic-y", Number(graphic.y) * 100);
      setValue("studio-graphic-width", Number(graphic.width) * 100);
      setValue("studio-graphic-height", Number(graphic.height) * 100);
      setValue("studio-graphic-fill", graphic.fill);
      setValue("studio-graphic-stroke", graphic.stroke);
      setValue("studio-graphic-opacity", Number(graphic.opacity) * 100);
      setValue("studio-graphic-rotation", Number(graphic.rotation_deg || 0));
      setValue("studio-graphic-stroke-width", graphic.stroke_width);
    }
    setValue("clip-start-seconds", Number(clip.start_us || 0) / 1000000);
    setValue("clip-speed", Number(clip.playback_rate || 1));
    if (byId("clip-preserve-pitch")) byId("clip-preserve-pitch").checked = Boolean(clip.preserve_pitch ?? true);
    setValue("clip-source-in", Number(clip.source_in_us || 0) / 1000000);
    setValue("clip-source-out", Number(clip.source_out_us ??
      (Number(clip.source_in_us || 0) + Number(clip.duration_us || 0) * Number(clip.playback_rate || 1))) / 1000000);
    setValue("clip-framing", clip.framing?.mode || "none");
    setValue("clip-horizontal", clip.framing?.horizontal_alignment || "center");
    setValue("clip-vertical", clip.framing?.vertical_alignment || "middle");
    setValue("clip-crop-x", Number(clip.crop?.x ?? 0) * 100);
    setValue("clip-crop-y", Number(clip.crop?.y ?? 0) * 100);
    setValue("clip-crop-width", Number(clip.crop?.width ?? 1) * 100);
    setValue("clip-crop-height", Number(clip.crop?.height ?? 1) * 100);
    setValue("clip-position-x", Number(position.x ?? 0));
    setValue("clip-position-y", Number(position.y ?? 0));
    setValue("clip-scale-x", Number(scale.x ?? 1));
    setValue("clip-scale-y", Number(scale.y ?? 1));
    setValue("clip-rotation", Number(transform.rotation_deg ?? 0));
    setValue("clip-opacity", Number(transform.opacity ?? 1));
    setValue("clip-anchor-x", Number(transform.anchor_x ?? 0.5) * 100);
    setValue("clip-anchor-y", Number(transform.anchor_y ?? 0.5) * 100);
    const textData = clip.text || {};
    setValue("studio-text-content", textData.content || "");
    setValue("studio-text-family", textData.family || "Sans");
    setValue("studio-text-size", textData.size ?? 48);
    setValue("studio-text-fgcolour", textData.fgcolour || "#FFFFFF");
    setValue("studio-text-highlight-colour", textData.highlight_colour || "#FFD700");
    setValue("studio-text-olcolour", textData.olcolour || "#000000");
    setValue("studio-text-outline", textData.outline ?? 1);
    setValue("studio-text-weight", textData.weight ?? 400);
    if (byId("studio-text-background-fill")) byId("studio-text-background-fill").checked = Boolean(textData.background_fill);
    setValue("studio-text-bgcolour", textData.bgcolour || "#000000");
    setValue("studio-text-bgopacity", textData.bgopacity ?? 0.45);
    setValue("studio-text-pad", textData.pad ?? 12);
    setValue("studio-text-shadow-color", textData.shadow_color || "#000000");
    setValue("studio-text-shadow-x", textData.shadow_x ?? 0);
    setValue("studio-text-shadow-y", textData.shadow_y ?? 0);
    setValue("studio-text-shadow-opacity", textData.shadow_opacity ?? 0.7);
    setValue("studio-text-shadow-blur", textData.shadow_blur ?? 0);
    setValue("studio-text-letter-spacing", textData.letter_spacing_px ?? 0);
    setValue("studio-text-line-spacing", textData.line_spacing_px ?? 0);
    setValue("studio-text-halign", textData.halign || textData.align || "center");
    setValue("studio-text-valign", textData.valign || "middle");
    setValue("studio-text-x", textData.x_percent ?? 5);
    setValue("studio-text-y", textData.y_percent ?? 68);
    setValue("studio-text-width", textData.width_percent ?? 90);
    setValue("studio-text-height", textData.height_percent ?? 25);
    if (byId("clip-flip-horizontal")) byId("clip-flip-horizontal").checked = Boolean(transform.flip_horizontal);
    if (byId("clip-flip-vertical")) byId("clip-flip-vertical").checked = Boolean(transform.flip_vertical);
    const keyframeTime = Math.max(0, playheadUs - Number(clip.start_us || 0));
    setValue("keyframe-time", keyframeTime / 1000000);
    const setDisabled = (id, value) => { if (byId(id)) byId(id).disabled = value; };
    const visual = ["video", "image"].includes(clip.kind);
    const keyframeProperty = byId("keyframe-property");
    if (keyframeProperty) {
      const textAnimationProperties = new Set([
        "position_x", "position_y", "scale_x", "scale_y", "rotation_deg", "opacity"
      ]);
      const audioProperties = new Set(["playback_rate", "volume_db"]);
      Array.from(keyframeProperty.options).forEach((option) => {
        option.disabled = clip.kind === "text"
          ? !textAnimationProperties.has(option.value)
          : clip.kind === "audio"
            ? !audioProperties.has(option.value)
            : clip.kind === "image" && option.value === "playback_rate"
              || clip.kind === "video" && option.value === "volume_db"
              || clip.kind === "graphic" && ["playback_rate", "volume_db"].includes(option.value);
      });
      if (clip.kind === "text") keyframeProperty.value = "opacity";
      if (clip.kind === "audio") keyframeProperty.value = "playback_rate";
    }
    syncKeyframeInterpolationControl();
    ["clip-crop-x", "clip-crop-y", "clip-crop-width", "clip-crop-height",
      "studio-apply-crop", "studio-reset-crop"].forEach((id) => setDisabled(id, !visual));
    setDisabled("clip-framing", !visual);
    setDisabled("clip-horizontal", !visual);
    ["clip-position-x","clip-position-y","clip-scale-x","clip-scale-y","clip-rotation","clip-opacity","studio-apply-transform"]
      .forEach((id) => setDisabled(id, !visual));
    const avClip = ["video", "audio"].includes(clip.kind);
    setDisabled("clip-speed", !avClip);
    setDisabled("clip-preserve-pitch", !avClip);
    setDisabled("clip-sync-linked-speed", !avClip || !canSyncLinkedSpeed);
    setDisabled("keyframe-sync-linked-speed", !avClip || !canSyncLinkedSpeed);
    if (byId("clip-sync-linked-speed")) byId("clip-sync-linked-speed").checked = canSyncLinkedSpeed;
    if (byId("keyframe-sync-linked-speed")) byId("keyframe-sync-linked-speed").checked = canSyncLinkedSpeed;
    const hasFreezeTrack = Boolean(byId("freeze-track")?.value);
    setDisabled("freeze-track", clip.kind !== "video" || !hasFreezeTrack);
    setDisabled("freeze-duration-seconds", clip.kind !== "video");
    setDisabled("studio-create-freeze-frame", clip.kind !== "video" || !hasFreezeTrack);
    setDisabled("studio-slip-clip", !avClip);
    ["clip-source-in","clip-source-out","studio-trim-clip"].forEach((id) =>
      setDisabled(id, clip.kind === "text"));
    if (byId("studio-delete-clip")) byId("studio-delete-clip").textContent = "Delete clip";
    if (scope) {
      scope.textContent = "Selected clip: " + clip.id +
        ". AI requests will include this clip as the intended target. Direct controls apply registered operations to this clip.";
    }
    renderKeyframeGraph();
  }

  function populateFreezeTrackSelector() {
    const select = byId("freeze-track");
    if (!select || !currentProject) return;
    const previous = select.value;
    const tracks = (currentProject.tracks || []).filter(track =>
      track.type === "overlay" && track.locked !== true
    );
    select.replaceChildren();
    tracks.forEach(track => {
      const option = document.createElement("option");
      option.value = track.id;
      option.textContent = track.name;
      select.append(option);
    });
    if (tracks.some(track => track.id === previous)) select.value = previous;
  }

  function populate3DTrackSelector() {
    const select=byId("scene3d-track");
    if(!select||!currentProject)return;
    const tracks=(currentProject.tracks||[]).filter(track=>
      ["video","overlay"].includes(track.type)&&!track.locked);
    select.replaceChildren();
    tracks.forEach(track=>{
      const option=document.createElement("option");
      option.value=track.id;option.textContent=track.name;
      select.append(option);
    });
    populateFreezeTrackSelector();
  }

  function renderTimeline() {
    if (!currentProject) return;
    const canvas = byId("timeline-canvas");
    const ruler = byId("timeline-ruler");
    const trackHost = byId("timeline-tracks");
    const empty = byId("studio-timeline-empty");
    if (!canvas || !ruler || !trackHost) return;

    const tracks = (Array.isArray(currentProject.tracks) ? currentProject.tracks : [])
      .slice().sort((a, b) => Number(a.order || 0) - Number(b.order || 0));
    const entries = flattenClips(currentProject);
    const endUs = timelineEndUs();
    const durationSeconds = Math.max(5, endUs / 1000000);
    const zoomInput = byId("timeline-zoom");
    const zoom = zoomInput ? Math.max(50, Math.min(200, Number(zoomInput.value || 100))) : 100;
    timelinePixelsPerSecond = 46 * zoom / 100;
    const pixelsPerSecond = timelinePixelsPerSecond;
    const laneWidth = Math.min(12000, Math.max(680, Math.ceil(durationSeconds * pixelsPerSecond)));
    const labelWidth = 104;

    canvas.style.width = (labelWidth + laneWidth + 12) + "px";
    canvas.style.setProperty("--lane-width", laneWidth + "px");
    ruler.replaceChildren();
    trackHost.replaceChildren();

    const rulerLabel = element("div", "timeline-label-cell", "TIME");
    const rulerLane = element("div", "timeline-ruler-lane");
    const step = durationSeconds > 900 ? 60 : durationSeconds > 240 ? 30 : durationSeconds > 60 ? 10 : 5;
    for (let second = 0; second <= durationSeconds; second += step) {
      const tick = element("span", "timeline-tick", formatTime(second * 1000000));
      tick.style.left = (second * pixelsPerSecond) + "px";
      rulerLane.append(tick);
    }
    const rulerPlayhead = element("span", "timeline-playhead");
    rulerPlayhead.setAttribute("aria-hidden", "true");
    rulerLane.append(rulerPlayhead);
    (currentProject.markers || []).forEach((marker) => {
      const pin = element("button", "timeline-marker", marker.label || "Marker");
      pin.type = "button";
      pin.title = (marker.label || "Marker") + " · " + formatTime(marker.time_us);
      pin.style.left = (Number(marker.time_us || 0) / 1000000 * pixelsPerSecond) + "px";
      pin.style.borderColor = marker.colour || "#F5C542";
      pin.addEventListener("click", () => setPlayhead(Number(marker.time_us || 0)));
      rulerLane.append(pin);
    });
    ruler.append(rulerLabel, rulerLane);
    const markerList = byId("studio-marker-list");
    if (markerList) {
      markerList.replaceChildren();
      (currentProject.markers || []).forEach((marker) => {
        const item = element("div", "marker-chip");
        const jump = element("button", "btn secondary", (marker.label || "Marker") + " · " + formatTime(marker.time_us));
        jump.type = "button";
        jump.addEventListener("click", () => setPlayhead(Number(marker.time_us || 0)));
        const move = element("button", "btn secondary", "Move to playhead");
        move.type = "button";
        move.addEventListener("click", () => submitOperations([{
          name: "timeline.move_marker",
          arguments: {marker_id: marker.id, time_us: Math.max(0, Math.round(playheadUs))}
        }]).catch((error) => {
          const status = byId("render-status");
          if (status) { status.textContent = error.message; status.className = "status error"; }
        }));
        const remove = element("button", "btn secondary", "Remove");
        remove.type = "button";
        remove.addEventListener("click", () => submitOperations([{name:"timeline.remove_marker",arguments:{marker_id:marker.id}}]).catch((error) => {
          const status = byId("render-status");
          if (status) { status.textContent = error.message; status.className = "status error"; }
        }));
        item.append(jump, move, remove); markerList.append(item);
      });
    }

    tracks.forEach((track) => {
      const row = element("div", "timeline-track-row");
      row.dataset.trackId = track.id;
      const label = element("div", "timeline-label-cell track-label");
      label.dataset.trackId = track.id;
      label.setAttribute("role", "button");
      label.tabIndex = 0;
      label.setAttribute("aria-label", "Select track " + (track.name || "Untitled track"));
      label.setAttribute("aria-pressed", byId("manage-track")?.value === track.id ? "true" : "false");
      const selectTrack = () => {
        const selector = byId("manage-track");
        if (!selector) return;
        selector.value = track.id;
        selector.dispatchEvent(new Event("change", {bubbles: true}));
      };
      label.addEventListener("click", selectTrack);
      label.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        selectTrack();
      });
      label.append(
        element("strong", "", track.name || "Untitled track"),
        element("span", "track-type", String(track.type || "track").toUpperCase() +
          (track.language ? " · " + track.language : "") + (track.locked ? " · LOCKED" : ""))
      );
      const lane = element("div", "timeline-lane");
      lane.dataset.trackId = track.id;
      lane.style.backgroundSize = pixelsPerSecond + "px 100%";
      lane.addEventListener("pointerdown", (event) => {
        if (event.target.closest(".timeline-clip")) return;
        const rect = lane.getBoundingClientRect();
        const localX = Math.max(0, event.clientX - rect.left);
        setPlayhead(Math.round(localX / pixelsPerSecond * 1000000));
      });
      (track.clips || []).slice().sort((a, b) => Number(a.start_us || 0) - Number(b.start_us || 0))
        .forEach((clip) => {
          const asset = (currentProject.assets || []).find((item) => item.id === clip.media_id);
          const labelText = clip.kind === "text"
            ? ((clip.text && clip.text.content) || "Text clip")
            : ((asset && asset.file_name) || clip.kind || "Clip");
          const button = element("button", "timeline-clip kind-" + String(clip.kind || "video"),
            String(labelText).slice(0, 32));
          button.type = "button";
          button.dataset.clipId = clip.id;
          button.title = labelText + " · " + formatTime(clip.start_us) + " · " + formatTime(clip.duration_us);
          button.setAttribute("aria-label", "Select " + clip.kind + " clip " + labelText +
            ". Drag the body to move or the edges to trim.");
          button.setAttribute("aria-pressed", clip.id === selectedClipId ? "true" : "false");
          const left = Math.max(0, Number(clip.start_us || 0) / 1000000 * pixelsPerSecond);
          const width = Math.max(38, Number(clip.duration_us || 0) / 1000000 * pixelsPerSecond);
          button.style.left = left + "px";
          button.style.width = Math.max(0, Math.min(width, laneWidth - left)) + "px";
          if (selectedClipIds.has(clip.id) || clip.id === selectedClipId) button.classList.add("selected");
          if (clip.kind !== "text") {
            const leftHandle = element("span", "clip-handle clip-handle-left");
            const rightHandle = element("span", "clip-handle clip-handle-right");
            leftHandle.setAttribute("aria-hidden", "true");
            rightHandle.setAttribute("aria-hidden", "true");
            button.append(leftHandle, rightHandle);
          }
          button.addEventListener("click", (event) => {
            if (Date.now() < skipClipClickUntil) return;
            if (event.shiftKey) {
              if (selectedClipIds.has(clip.id)) selectedClipIds.delete(clip.id);
              else selectedClipIds.add(clip.id);
              selectedClipId = selectedClipIds.has(clip.id)
                ? clip.id : ([...selectedClipIds].pop() || "");
              if (!selectedClipIds.size) {
                selectedClipIds.add(clip.id);
                selectedClipId = clip.id;
              }
            } else {
              selectedClipIds = new Set([clip.id]);
              selectedClipId = clip.id;
            }
            updateInspector();
            renderMediaBin();
          });
          bindClipDrag(button, clip, track, lane);
          lane.append(button);
        });
      const playheadLine = element("span", "timeline-playhead");
      playheadLine.setAttribute("aria-hidden", "true");
      lane.append(playheadLine);
      if (!(track.clips || []).length) lane.append(element("span", "lane-empty", "Empty track"));
      row.append(label, lane);
      trackHost.append(row);
    });

    if (empty) {
      empty.textContent = entries.length
        ? tracks.length + " track(s) · " + entries.length + " clip(s)"
        : "This project has no timeline clips yet.";
    }
    const durationLabel = byId("studio-duration");
    if (durationLabel) durationLabel.textContent = "Timeline length " + formatTime(endUs);
    const seek = byId("timeline-seek");
    if (seek) seek.max = String(Math.max(1000000, endUs));
    fillTrackSelector();
    refreshBilingualTrackSelectors();
    const subtitleTrack = byId("studio-subtitle-track");
    if (subtitleTrack) {
      const prior = subtitleTrack.value;
      subtitleTrack.replaceChildren();
      (currentProject.tracks || []).filter((track) => track.type === "text" && track.locked !== true)
        .sort((a,b) => Number(a.order || 0) - Number(b.order || 0)).forEach((track) => {
          const languageLabel = track.language ? " · " + track.language : " · language unspecified";
          const option = element("option", "", (track.name || "Text track") + languageLabel);
          option.value = track.id;
          subtitleTrack.append(option);
        });
      if ([...subtitleTrack.options].some((option) => option.value === prior)) subtitleTrack.value = prior;
      subtitleTrack.disabled = subtitleTrack.options.length === 0;
    }
    const profile = currentProject.video_profile || {};
    const frameRate = profile.frame_rate || {};
    const setValue = (id, value) => { if (byId(id) && value !== undefined) byId(id).value = String(value); };
    setValue("profile-width", profile.width);
    setValue("profile-height", profile.height);
    setValue("profile-fps-num", frameRate.numerator);
    setValue("profile-fps-den", frameRate.denominator);
    const stage=byId("studio-preview-stage");
    if(stage && profile.width && profile.height) stage.style.aspectRatio=String(profile.width)+" / "+String(profile.height);
    setPlayhead(playheadUs, false);
    updateInspector();
    renderKeyframeGraph();
  }

  function renderMediaBin() {
    const host = byId("studio-media-bin");
    if (!host || !currentProject) return;
    host.replaceChildren();
    const assets = Array.isArray(currentProject.assets) ? currentProject.assets : [];
    const query = String(byId("media-bin-search")?.value || "").trim().toLowerCase();
    const folderFilter = byId("media-bin-folder-filter");
    const previousFolder = folderFilter?.value || "";
    if (folderFilter) {
      const folders = [...new Set(assets.map((asset) => asset.folder || "Unsorted"))].sort();
      folderFilter.replaceChildren();
      const all = document.createElement("option");
      all.value = ""; all.textContent = "All folders";
      folderFilter.append(all);
      folders.forEach((folder) => {
        const option = document.createElement("option");
        option.value = folder; option.textContent = folder;
        folderFilter.append(option);
      });
      if (folders.includes(previousFolder)) folderFilter.value = previousFolder;
    }
    const activeFolder = folderFilter?.value || "";
    const filtered = assets.filter((asset) => {
      const folder = asset.folder || "Unsorted";
      const tags = Array.isArray(asset.tags) ? asset.tags : [];
      const matchesQuery = !query ||
        String(asset.file_name || "").toLowerCase().includes(query) ||
        String(asset.media_type || "").toLowerCase().includes(query) ||
        folder.toLowerCase().includes(query) ||
        tags.some((tag) => String(tag).toLowerCase().includes(query));
      return matchesQuery && (!activeFolder || folder === activeFolder);
    });
    if (!filtered.length) {
      host.append(element("p", "hint", assets.length
        ? "No project media matches these filters."
        : "No media assets are listed in this project."));
      return;
    }
    filtered.forEach((asset) => {
      const used = flattenClips(currentProject).filter((item) => item.clip.media_id === asset.id).length;
      const existingProxy = assets.find((item) => item.proxy_for_media_id === asset.id);
      const proxyStatus = asset.proxy_for_media_id
        ? element("p", "hint", "Low-resolution proxy for " + asset.proxy_for_media_id)
        : existingProxy
          ? element("p", "hint", "Proxy ready · " + existingProxy.file_name)
          : null;
      const proxyButton = asset.media_type === "video" && !asset.proxy_for_media_id && !existingProxy
        ? element("button", "btn secondary", "Create 640×360 proxy")
        : null;
      if (proxyButton) {
        proxyButton.type = "button";
        proxyButton.addEventListener("click", async () => {
          proxyButton.disabled = true;
          proxyButton.textContent = "Generating proxy…";
          try {
            await submitOperations([{name:"media.create_proxy",arguments:{media_id:asset.id}}]);
          } catch (error) {
            const status = byId("render-status");
            if (status) { status.textContent = error.message; status.className = "status error"; }
            proxyButton.disabled = false;
            proxyButton.textContent = "Create 640×360 proxy";
          }
        });
      }
      const card = element("article", "media-bin-item");
      const title = element("strong", "", asset.file_name || asset.id || "Media asset");
      const preview = element("div", "media-preview");
      if (asset.thumbnail_data_url) {
        const image = element("img", "media-thumbnail");
        image.src = asset.thumbnail_data_url;
        image.alt = "Preview of " + (asset.file_name || "media asset");
        image.loading = "lazy";
        preview.append(image);
      } else {
        preview.append(element("span", "media-thumbnail-placeholder", String(asset.media_type || "MEDIA").toUpperCase() + " · preview unavailable"));
      }
      if (asset.waveform && Array.isArray(asset.waveform.samples)) {
        const waveform = element("div", "media-waveform");
        waveform.setAttribute("aria-label", "Audio waveform preview");
        asset.waveform.samples.forEach((peak) => {
          const bar = element("span", "media-waveform-bar");
          bar.style.height = Math.max(3, Math.round(Number(peak) * 28)) + "px";
          waveform.append(bar);
        });
        preview.append(waveform);
      }
      const tags = Array.isArray(asset.tags) ? asset.tags : [];
      const meta = element("p", "hint", [
        String(asset.media_type || "media").toUpperCase(),
        asset.duration_us ? formatTime(asset.duration_us) : "Duration n/a",
        formatBytes(asset.size_bytes),
        "Folder: " + (asset.folder || "Unsorted"),
        tags.length ? "Tags: " + tags.join(", ") : "No tags",
        used + (used === 1 ? " timeline use" : " timeline uses")
      ].join(" · "));
      const editor = element("div", "media-organize-controls");
      const folderLabel = element("label", "", "Folder");
      const folderInput = document.createElement("input");
      folderInput.type = "text";
      folderInput.maxLength = 64;
      folderInput.value = asset.folder || "Unsorted";
      folderInput.setAttribute("aria-label", "Folder for " + (asset.file_name || asset.id));
      folderLabel.append(folderInput);
      const tagsLabel = element("label", "", "Tags (comma separated)");
      const tagsInput = document.createElement("input");
      tagsInput.type = "text";
      tagsInput.maxLength = 400;
      tagsInput.value = tags.join(", ");
      tagsInput.setAttribute("aria-label", "Tags for " + (asset.file_name || asset.id));
      tagsLabel.append(tagsInput);
      const saveOrganization = element("button", "btn secondary", "Save folder and tags");
      saveOrganization.type = "button";
      saveOrganization.addEventListener("click", async () => {
        const folder = folderInput.value.trim() || "Unsorted";
        if (folder.length > 64 || /[\\/]/.test(folder) || folder === "." || folder === "..") {
          const status = byId("render-status");
          if (status) { status.textContent = "Use a simple folder name up to 64 characters."; status.className = "status error"; }
          return;
        }
        const nextTags = tagsInput.value.split(",").map((tag) => tag.trim()).filter(Boolean);
        if (nextTags.length > 12 || nextTags.some((tag) => tag.length > 32) ||
            new Set(nextTags.map((tag) => tag.toLowerCase())).size !== nextTags.length) {
          const status = byId("render-status");
          if (status) { status.textContent = "Use up to 12 unique tags, each no longer than 32 characters."; status.className = "status error"; }
          return;
        }
        try {
          await submitOperations([{name:"media.organize_asset",arguments:{
            media_id:asset.id,folder,tags:nextTags
          }}]);
        } catch (error) {
          const status = byId("render-status");
          if (status) { status.textContent = error.message; status.className = "status error"; }
        }
      });
      editor.append(folderLabel, tagsLabel, saveOrganization);
      const replace = element("button", "btn secondary", "Replace selected clip source");
      replace.type = "button";
      const target = findSelectedClip();
      replace.disabled = !target || target.track.locked === true ||
        target.clip.kind !== asset.media_type;
      replace.title = !target
        ? "Select a clip on the timeline first."
        : target.track.locked
          ? "Unlock the selected clip's track before replacing its source."
          : target.clip.kind !== asset.media_type
            ? "Choose an asset with the same media type as the selected clip."
            : "Replace the selected clip's source while preserving its timeline position and supported properties.";
      replace.addEventListener("click", async () => {
        try {
          const selected = findSelectedClip();
          if (!selected) throw new Error("Select a clip on the timeline first.");
          if (selected.track.locked) throw new Error("Unlock the selected clip's track before replacing its source.");
          if (selected.clip.kind !== asset.media_type) {
            throw new Error("Choose an asset with the same media type as the selected clip.");
          }
          await submitOperations([{name:"timeline.replace_clip_media",arguments:{
            clip_id:selected.clip.id,media_id:asset.id
          }}]);
        } catch (error) {
          const status = byId("render-status");
          if (status) { status.textContent = error.message; status.className = "status error"; }
        }
      });
      const overwrite = element("button", "btn secondary", "Replace & ripple");
      overwrite.type = "button";
      overwrite.disabled = !target || target.track.locked === true || target.clip.kind !== asset.media_type;
      overwrite.title = overwrite.disabled
        ? "Select an unlocked clip and a same-type media asset."
        : "Replace the selected clip and shift later clips by the duration difference.";
      overwrite.addEventListener("click", async () => {
        try {
          const selected = findSelectedClip();
          if (!selected) throw new Error("Select a clip on the timeline first.");
          if (selected.track.locked || selected.clip.kind !== asset.media_type) {
            throw new Error("Choose an unlocked clip and same-type replacement media.");
          }
          const args = {clip_id:selected.clip.id,media_id:asset.id};
          if (Number.isSafeInteger(Number(asset.duration_us)) && Number(asset.duration_us) > 0) {
            args.duration_us = Number(asset.duration_us);
          }
          await submitOperations([{name:"timeline.ripple_overwrite_clip",arguments:args}]);
        } catch (error) {
          const status = byId("render-status");
          if (status) { status.textContent = error.message; status.className = "status error"; }
        }
      });
      const insert = element("button", "btn secondary", "Insert & ripple");
      insert.type = "button";
      const compatibleTypes = asset.media_type === "audio"
        ? ["audio"]
        : asset.media_type === "image"
          ? ["overlay"]
          : asset.media_type === "video"
            ? ["video", "overlay"] : [];
      const orderedTracks = (currentProject.tracks || []).slice()
        .sort((a, b) => Number(a.order || 0) - Number(b.order || 0));
      const activeTrackId = byId("manage-track")?.value || "";
      const activeTrack = orderedTracks.find((track) => track.id === activeTrackId);
      const targetTrack = activeTrack &&
        compatibleTypes.includes(activeTrack.type) &&
        activeTrack.locked !== true && activeTrack.enabled !== false
          ? activeTrack
          : orderedTracks.find((track) =>
              compatibleTypes.includes(track.type) &&
              track.locked !== true && track.enabled !== false);
      const insertDurationUs = asset.media_type === "image"
        ? 5000000 : Number(asset.duration_us || 0);
      insert.disabled = !targetTrack || !Number.isSafeInteger(insertDurationUs) || insertDurationUs < 1;
      insert.title = !targetTrack
        ? "Add an unlocked compatible track before ripple insertion."
        : !Number.isSafeInteger(insertDurationUs) || insertDurationUs < 1
          ? "This media asset needs a verified duration before it can be inserted."
          : "Insert at the playhead and shift later clips on the selected track forward.";
      insert.addEventListener("click", async () => {
        try {
          if (!targetTrack) throw new Error("Add an unlocked compatible track first.");
          if (!Number.isSafeInteger(insertDurationUs) || insertDurationUs < 1) {
            throw new Error("This media asset has no verified duration.");
          }
          const args = {
            track_id:targetTrack.id,
            ripple_track_ids:orderedTracks.filter((track) => track.locked !== true).map((track) => track.id),
            kind:asset.media_type,
            media_id:asset.id,
            start_us:Math.max(0, Math.round(playheadUs)),
            duration_us:insertDurationUs,
            source_in_us:0,
            playback_rate:1
          };
          if (asset.media_type !== "image") args.source_out_us=insertDurationUs;
          await submitOperations([{name:"timeline.ripple_insert_clip",arguments:args}]);
        } catch (error) {
          const status = byId("render-status");
          if (status) { status.textContent = error.message; status.className = "status error"; }
        }
      });
      const relinkInput = document.createElement("input");
      relinkInput.type = "file";
      relinkInput.hidden = true;
      relinkInput.accept = asset.media_type === "video" ? "video/*" :
        asset.media_type === "audio" ? "audio/*" : "image/*";
      const relink = element("button", "btn secondary", "Relink missing file");
      relink.type = "button";
      relink.addEventListener("click", () => relinkInput.click());
      relinkInput.addEventListener("change", async () => {
        const file = relinkInput.files && relinkInput.files[0];
        if (!file) return;
        try {
          const extension = (file.name.split(".").pop() || "").toLowerCase();
          const supported = asset.media_type === "video"
            ? ["mp4","mov","m4v","webm","mkv"]
            : asset.media_type === "audio"
              ? ["mp3","wav","m4a","aac","ogg","flac"]
              : ["jpg","jpeg","png","webp"];
          if (!supported.includes(extension)) throw new Error("Choose a supported " + asset.media_type + " file.");
          if (file.size < 1 || file.size > 50 * 1024 * 1024) throw new Error("The replacement must be 1 byte to 50 MB.");
          const jobId = window.getActiveStudioJobId();
          const projectResponse = await window.api("/api/v1/jobs/" + jobId + "/project");
          const headers = {
            "Content-Type":file.type || "application/octet-stream",
            "X-File-Name":encodeURIComponent(file.name),
            "X-File-Size":String(file.size),
            "X-Media-Type":asset.media_type,
            "X-Expected-Revision":String(projectResponse.revision)
          };
          if (asset.media_type !== "image") {
            const duration = await window.readBrowserMediaDuration(file, asset.media_type);
            headers["X-Media-Duration-Us"] = String(duration);
          }
          const relinkResult = await window.api("/api/v1/jobs/" + jobId + "/assets/" + encodeURIComponent(asset.id) + "/relink", {
            method:"PUT", headers, body:file
          });
          let previewWarning = "";
          try {
            const preview = await window.createMediaPreview(file, asset.media_type);
            if (Object.keys(preview).length) {
              await window.api("/api/v1/jobs/" + jobId + "/assets/" + encodeURIComponent(asset.id) + "/preview", {
                method:"POST", headers:{"Content-Type":"application/json"},
                body:JSON.stringify({expected_revision:relinkResult.project_revision,...preview})
              });
            }
          } catch (previewError) { previewWarning = " Preview regeneration was unavailable."; }
          await window.loadProject(false);
          const status = byId("render-status");
          if (status) { status.textContent = "Media file relinked. Existing clip references were preserved." + previewWarning; status.className = previewWarning ? "status error" : "status success"; }
        } catch (error) {
          const status = byId("render-status");
          if (status) { status.textContent = error.message; status.className = "status error"; }
        } finally { relinkInput.value = ""; }
      });
      const place = element("button", "btn secondary", "Place at playhead");
      place.type = "button";
      place.addEventListener("click", async () => {
        try {
          if (typeof window.studioAddMediaAtPlayhead !== "function") {
            throw new Error("Timeline media placement is not ready.");
          }
          await window.studioAddMediaAtPlayhead(asset.id);
        } catch (error) {
          const status = byId("render-status");
          if (status) { status.textContent = error.message; status.className = "status error"; }
        }
      });
      if (proxyStatus) card.append(proxyStatus);
      card.append(title, preview, meta, editor, replace, overwrite, insert, relinkInput, relink, place);
      if (proxyButton) card.append(proxyButton);
      host.append(card);
    });
  }

  async function addMediaAtPlayhead(mediaId) {
    const asset = (currentProject?.assets || []).find((item) => item.id === mediaId);
    if (!asset) throw new Error("The selected media is not in this project.");
    const kind = asset.media_type;
    if (!["video","image","audio"].includes(kind)) throw new Error("This asset type cannot be placed on the timeline.");
    const preferredTypes = kind === "audio" ? ["audio"] : ["overlay","video"];
    const tracks = (currentProject.tracks || []).slice().sort((a,b)=>Number(a.order||0)-Number(b.order||0));
    let track = null;
    for (const type of preferredTypes) {
      track = tracks.find((item)=>item.type===type && item.locked!==true && item.enabled!==false);
      if (track) break;
    }
    if (!track) {
      throw new Error(kind==="audio"
        ? "Add an audio track before placing this media."
        : "Add an overlay or video track before placing this media.");
    }
    const durationUs = Number(asset.duration_us || (kind==="image" ? 5000000 : 0));
    if (!Number.isSafeInteger(durationUs) || durationUs<1) {
      throw new Error("This media has no verified duration yet. Re-import it or inspect the source before placing it.");
    }
    const args={
      track_id:track.id,kind,media_id:asset.id,
      start_us:Math.max(0,Math.round(playheadUs)),duration_us:durationUs,
      source_in_us:0,playback_rate:1
    };
    if (kind!=="image") args.source_out_us=durationUs;
    return submitOperations([{name:"timeline.add_clip",arguments:args}]);
  }
  window.studioAddMediaAtPlayhead = addMediaAtPlayhead;

  function setView(view) {
    activeView = view === "media" ? "media" : "timeline";
    const timeline = byId("studio-timeline-view");
    const media = byId("studio-media-view");
    const timelineTab = byId("studio-tab-timeline");
    const mediaTab = byId("studio-tab-media");
    if (timeline) timeline.classList.toggle("hidden", activeView !== "timeline");
    if (media) media.classList.toggle("hidden", activeView !== "media");
    if (timelineTab) timelineTab.setAttribute("aria-pressed", activeView === "timeline" ? "true" : "false");
    if (mediaTab) mediaTab.setAttribute("aria-pressed", activeView === "media" ? "true" : "false");
  }

  function refreshTitleTemplateTracks() {
    const select = byId("studio-title-track");
    const button = byId("studio-insert-title");
    if (!select || !currentProject) {
      if (button) button.disabled = true;
      return;
    }
    const previous = select.value;
    select.replaceChildren();
    const placeholder = element("option", "", "Choose an unlocked text track");
    placeholder.value = "";
    select.append(placeholder);
    (currentProject.tracks || [])
      .filter((track) => track.type === "text" && track.locked !== true)
      .slice().sort((a, b) => Number(a.order || 0) - Number(b.order || 0))
      .forEach((track) => {
        const option = element("option", "", track.name || "Text track");
        option.value = track.id;
        select.append(option);
      });
    if ((currentProject.tracks || []).some((track) =>
      track.id === previous && track.type === "text" && track.locked !== true
    )) select.value = previous;
    if (button) button.disabled = !select.value;
    const status = byId("studio-title-status");
    if (status && select.options.length === 1) {
      status.textContent = "Add an unlocked text track before inserting a title.";
    }
  }

  function refreshGraphicTracks() {
    const select = byId("studio-graphic-track");
    const button = byId("studio-insert-graphic");
    if (!select || !currentProject) { if (button) button.disabled = true; return; }
    const previous = select.value;
    select.replaceChildren();
    const placeholder = element("option", "", "Choose an unlocked overlay track");
    placeholder.value = "";
    select.append(placeholder);
    (currentProject.tracks || [])
      .filter((track) => track.type === "overlay" && track.locked !== true)
      .slice().sort((a, b) => Number(a.order || 0) - Number(b.order || 0))
      .forEach((track) => {
        const option = element("option", "", track.name || "Overlay track");
        option.value = track.id;
        select.append(option);
      });
    if ((currentProject.tracks || []).some((track) => track.id === previous && track.type === "overlay" && track.locked !== true)) select.value = previous;
    if (button) button.disabled = !select.value;
    const status = byId("studio-graphic-status");
    if (status && select.options.length === 1) status.textContent = "Add an unlocked overlay track before inserting a shape.";
  }

  function refreshTransitionSelectors() {
    if (!currentProject) return;
    const clips = flattenClips(currentProject).filter(({track, clip}) =>
      ["video", "overlay"].includes(track.type) && ["video", "image"].includes(clip.kind));
    const fill = (id, rows, labelFor) => {
      const select = byId(id); if (!select) return;
      const previous = select.value;
      select.replaceChildren();
      const placeholder = element("option", "", "Choose…");
      placeholder.value = ""; select.append(placeholder);
      rows.forEach((row) => {
        const option = element("option", "", labelFor(row));
        option.value = row.id; select.append(option);
      });
      if (rows.some((row) => row.id === previous)) select.value = previous;
    };
    fill("transition-from-clip", clips, ({track,clip}) => (track.name || track.id) + " · " + (clip.name || clip.id));
    fill("transition-to-clip", clips, ({track,clip}) => (track.name || track.id) + " · " + (clip.name || clip.id));
    const transitions = currentProject.transitions || [];
    fill("transition-existing", transitions, (item) => {
      const from = clips.find(({clip}) => clip.id === item.from_clip_id)?.clip;
      const to = clips.find(({clip}) => clip.id === item.to_clip_id)?.clip;
      return item.type + " · " + (from?.name || item.from_clip_id) + " → " + (to?.name || item.to_clip_id);
    });
  }

  function renderProject(project, revision) {
    if (!project || typeof project !== "object" || !Array.isArray(project.tracks)) return;
    currentProject = project;
    currentRevision = revision || project.revision || 1;
    refreshSavedColourPresets();
    refreshTitleTemplateTracks();
    refreshGraphicTracks();
    refreshTransitionSelectors();
    populate3DTrackSelector();
    const liveIds = new Set(flattenClips(project).map(({clip}) => clip.id));
    selectedClipIds = new Set([...selectedClipIds].filter((id) => liveIds.has(id)));
    if (!liveIds.has(selectedClipId)) selectedClipId = "";
    if (!selectedClipId && selectedClipIds.size) selectedClipId = [...selectedClipIds][0];
    const meta = byId("studio-project-meta");
    if (meta) {
      const profile = project.video_profile || {};
      const frameRate = profile.frame_rate || {};
      const fps = frameRate.numerator && frameRate.denominator
        ? (Number(frameRate.numerator) / Number(frameRate.denominator)).toFixed(2) + " fps"
        : "frame rate unavailable";
      meta.textContent = (project.name || "Untitled project") + " · Revision " + currentRevision +
        " · " + (profile.width || "?") + "×" + (profile.height || "?") + " · " + fps;
    }
    const editor = byId("studio-editor");
    if (editor) editor.classList.remove("hidden");
    renderTimeline();
    renderMediaBin();
    renderTranscriptReview();
    renderSilenceTranscriptSelector();
    setView(activeView);
  }

  function getSelectedTranscript() {
    const transcriptId = byId("studio-transcript-select")?.value;
    return (currentProject?.transcripts || []).find((item) => item.id === transcriptId) || null;
  }

  function renderTranscriptReview() {
    const select = byId("studio-transcript-select");
    const host = byId("studio-transcript-words");
    const status = byId("studio-transcript-status");
    if (!select || !host || !currentProject) return;
    const previous = select.value;
    const transcripts = Array.isArray(currentProject.transcripts) ? currentProject.transcripts : [];
    select.replaceChildren();
    transcripts.forEach((transcript) => {
      const option = element("option", "",
        (transcript.name || "Transcript") +
        (transcript.language ? " · " + transcript.language : "") +
        " · " + (transcript.words || []).length + " words");
      option.value = transcript.id;
      select.append(option);
    });
    select.disabled = !transcripts.length;
    select.value = transcripts.some((item) => item.id === previous)
      ? previous : (transcripts[0]?.id || "");
    const transcript = getSelectedTranscript();
    host.replaceChildren();
    if (!transcript) {
      if (status) status.textContent = "Import or add a timed transcript to review its words.";
      for (const id of ["studio-transcript-search-button","studio-transcript-previous-page",
        "studio-transcript-next-page","studio-transcript-save-correction","studio-transcript-preview-cut"]) {
        const button = byId(id);
        if (button) button.disabled = true;
      }
      transcriptSelection = null;
      return;
    }
    const words = transcript.words || [];
    const pageCount = Math.max(1, Math.ceil(words.length / TRANSCRIPT_PAGE_SIZE));
    transcriptPage = Math.max(0, Math.min(pageCount - 1, transcriptPage));
    const first = transcriptPage * TRANSCRIPT_PAGE_SIZE;
    const last = Math.min(words.length, first + TRANSCRIPT_PAGE_SIZE);
    if (status) status.textContent = words.length + " timed word(s) · showing " +
      (words.length ? (first + 1) + "–" + last : "0") + " · page " +
      (transcriptPage + 1) + " of " + pageCount + " · project revision " + currentRevision;
    for (let index = first; index < last; index++) {
      const word = words[index];
      const card = element("article", "silence-candidate transcript-word");
      const selected = transcriptSelection &&
        index >= transcriptSelection.start && index <= transcriptSelection.end;
      const title = element("strong", "", (index + 1) + ". " + word.text);
      const detail = element("p", "hint",
        formatTime(word.start_us) + "–" + formatTime(word.end_us) +
        (word.speaker_id ? " · " + word.speaker_id : "") +
        (Number.isFinite(word.confidence) ? " · " + Math.round(word.confidence * 100) + "% confidence" : ""));
      const start = element("button", "btn secondary", "Start range");
      start.type = "button";
      start.addEventListener("click", () => setTranscriptSelection(index, index));
      const end = element("button", "btn secondary", "End range");
      end.type = "button";
      end.addEventListener("click", () => {
        if (!transcriptSelection) setTranscriptSelection(index, index);
        else setTranscriptSelection(transcriptSelection.start, index);
      });
      if (selected) card.setAttribute("aria-current", "true");
      card.append(title, detail, start, end);
      host.append(card);
    }
    const previousButton = byId("studio-transcript-previous-page");
    const nextButton = byId("studio-transcript-next-page");
    if (previousButton) previousButton.disabled = transcriptPage <= 0;
    if (nextButton) nextButton.disabled = transcriptPage >= pageCount - 1;
    const searchButton = byId("studio-transcript-search-button");
    if (searchButton) searchButton.disabled = false;
    refreshTranscriptSelectionControls();
  }

  function setTranscriptSelection(first, last) {
    const transcript = getSelectedTranscript();
    const words = transcript?.words || [];
    if (!Number.isInteger(first) || !Number.isInteger(last) ||
        first < 0 || last < 0 || first >= words.length || last >= words.length) {
      transcriptSelection = null;
    } else {
      const start = Math.min(first, last);
      const end = Math.max(first, last);
      transcriptSelection = {start, end};
      byId("studio-transcript-correction").value =
        words.slice(start, end + 1).map((word) => word.text).join(" ");
      const firstPage = Math.floor(start / TRANSCRIPT_PAGE_SIZE);
      const lastPage = Math.floor(end / TRANSCRIPT_PAGE_SIZE);
      transcriptPage = lastPage !== firstPage ? lastPage : firstPage;
    }
    const selection = byId("studio-transcript-selection");
    if (selection) selection.textContent = transcriptSelection
      ? "Selected words " + (transcriptSelection.start + 1) + "–" +
        (transcriptSelection.end + 1) + " (indexes " + transcriptSelection.start + "–" +
        transcriptSelection.end + "). " + (transcriptSelection.end - transcriptSelection.start + 1) +
        " word(s); selection includes both ends."
      : "Choose a start word, then an end word. Selection is inclusive.";
    renderTranscriptReview();
    refreshTranscriptSelectionControls();
  }

  function refreshTranscriptSelectionControls() {
    const hasSelection = Boolean(transcriptSelection);
    const save = byId("studio-transcript-save-correction");
    const preview = byId("studio-transcript-preview-cut");
    const correction = byId("studio-transcript-correction");
    if (save) save.disabled = !hasSelection || !correction?.value.trim();
    if (preview) {
      const item = selected();
      preview.disabled = !hasSelection || !item || !["video","audio"].includes(item.clip.kind);
    }
  }

  function renderTranscriptMatches(payload) {
    const host = byId("studio-transcript-matches");
    const status = byId("studio-transcript-status");
    if (!host || !status) return;
    host.replaceChildren();
    const matches = Array.isArray(payload.matches) ? payload.matches : [];
    status.textContent = payload.match_count + " exact match(es)" +
      (payload.truncated ? " (showing " + matches.length + ")." : ".");
    matches.forEach((match) => {
      const card = element("article", "silence-candidate");
      card.append(element("strong", "", match.text));
      card.append(element("p", "hint",
        "Words " + (match.word_start_index + 1) + "–" + (match.word_end_index + 1) +
        " · " + formatTime(match.start_us) + "–" + formatTime(match.end_us)));
      (match.timeline_locations || []).forEach((location) => {
        card.append(element("p", "hint", location.mapping_supported
          ? "Timeline " + formatTime(location.timeline_start_us) + "–" + formatTime(location.timeline_end_us)
          : "Timeline mapping unavailable: " + String(location.reason || "unsupported")));
      });
      const choose = element("button", "btn secondary", "Select matching range");
      choose.type = "button";
      choose.addEventListener("click", () => setTranscriptSelection(
        match.word_start_index, match.word_end_index
      ));
      card.append(choose);
      host.append(card);
    });
    if (!matches.length) host.append(element("p", "hint", "No exact word or phrase matches."));
  }

  function renderTranscriptCutReview(payload) {
    const host = byId("studio-transcript-cut-review");
    if (!host) return;
    host.replaceChildren();
    pendingTranscriptCut = payload?.can_apply ? payload : null;
    const card = element("article", "silence-candidate");
    card.append(element("strong", "", "Cut preview"));
    card.append(element("p", "hint",
      "Selected text: “" + String(payload.selected_text || "") + "”"));
    card.append(element("p", "hint",
      "Source " + formatTime(payload.source_start_us) + "–" +
      formatTime(payload.source_end_us) + " · timeline " +
      formatTime(payload.timeline_cut_start_us) + "–" +
      formatTime(payload.timeline_cut_end_us)));
    if (payload.blockers?.length || !payload.can_apply) {
      card.append(element("p", "hint", "This range cannot be cut: " +
        (payload.blockers || ["The editor reported an unsupported range."]).join(", ")));
    } else {
      card.append(element("p", "hint",
        "Preview only. The edit has not been applied. Applying the cut requires confirmation."));
      const apply = element("button", "btn secondary", "Approve and apply cut");
      apply.type = "button";
      apply.addEventListener("click", async () => {
        if (!pendingTranscriptCut) return;
        if (!window.confirm("Remove the selected transcript word range and ripple later clips on this track?")) return;
        apply.disabled = true;
        try {
          const proposal = pendingTranscriptCut;
          await submitOperations([{
            name: "transcript.apply_cut",
            arguments: {
              transcript_id: proposal.transcript_id,
              clip_id: proposal.clip_id,
              word_start_index: proposal.word_start_index,
              word_end_index: proposal.word_end_index
            }
          }], ["transcript.apply_cut"], currentRevision);
          host.replaceChildren(element("p", "hint",
            "Approved cut queued. The source transcript remains available and the project saves a new revision."));
          pendingTranscriptCut = null;
        } catch (error) {
          card.append(element("p", "hint", error.message));
          apply.disabled = false;
        }
      });
      card.append(apply);
    }
    host.append(card);
  }

  function renderSilenceTranscriptSelector() {
    const select = byId("studio-silence-transcript");
    const reviewButton = byId("studio-review-silence");
    if (!select || !currentProject) return;
    const previous = select.value;
    const transcripts = Array.isArray(currentProject.transcripts) ? currentProject.transcripts : [];
    select.replaceChildren();
    if (!transcripts.length) {
      const option = element("option", "", "No timed transcript loaded");
      option.value = "";
      select.append(option);
      select.disabled = true;
      if (reviewButton) reviewButton.disabled = true;
      return;
    }
    transcripts.forEach((transcript) => {
      const option = element(
        "option", "",
        (transcript.name || "Transcript") +
          (transcript.language ? " · " + transcript.language : "") +
          " · " + (transcript.words || []).length + " words"
      );
      option.value = transcript.id;
      select.append(option);
    });
    if (transcripts.some((item) => item.id === previous)) select.value = previous;
    select.disabled = false;
    if (reviewButton) reviewButton.disabled = false;
  }

  function handleStudioAnalysisResult(analysisResult) {
    const entries = analysisResult?.results || [];
    const search = entries.find((item) => item.name === "transcript.search")?.result;
    if (search) {
      renderTranscriptMatches(search);
      return;
    }
    const proposal = entries.find((item) => item.name === "transcript.propose_cut")?.result;
    if (proposal) {
      renderTranscriptCutReview(proposal);
      return;
    }
    const beatPayload = entries.find((item) => item.name === "audio.detect_beats")?.result;
    if (beatPayload) {
      renderBeatCandidateReview(beatPayload);
      return;
    }
    const payload = entries.find((item) => item.name === "transcript.review_silence")?.result;
    if (!payload) return;
    const status = byId("studio-silence-status");
    const host = byId("studio-silence-candidates");
    if (!host || !status) return;
    host.replaceChildren();
    const coverage = Number(payload.analysis_coverage_seconds || 0).toFixed(1);
    status.textContent = payload.measurement_status === "measured"
      ? payload.candidate_count + " measured candidate(s). Scanned " + coverage +
        " seconds" + (payload.full_duration_scanned ? " (full source)." : " (partial scan).")
      : "Silence review unavailable: " + String(payload.measurement_status || "unknown") + ".";
    (payload.limitations || []).forEach((limitation) => {
      host.append(element("p", "hint", limitation));
    });
    if (!payload.candidates?.length) {
      host.append(element("p", "hint", "No measured silence gaps between adjacent transcript words met the selected minimum duration."));
      return;
    }
    payload.candidates.forEach((candidate) => {
      const card = element("article", "silence-candidate");
      const heading = element("strong", "", "Measured gap · " +
        formatTime(candidate.source_start_us) + "–" + formatTime(candidate.source_end_us));
      const detail = element("p", "hint",
        "Between “" + candidate.adjacent_words.before + "” and “" +
        candidate.adjacent_words.after + "” · " +
        (Number(candidate.measured_duration_us || 0) / 1000).toFixed(0) + " ms · timeline " +
        formatTime(candidate.timeline_cut_start_us) + "–" +
        formatTime(candidate.timeline_cut_end_us));
      const assessment = element("p", "hint",
        "Semantic assessment: " + String(candidate.semantic_assessment || "not_evaluated") +
        ". This does not decide whether the pause is unwanted.");
      card.append(heading, detail, assessment);
      if (candidate.blockers?.length) {
        card.append(element("p", "hint", "Cannot apply: " + candidate.blockers.join(", ")));
      }
      const approve = element("button", "btn secondary",
        candidate.can_apply ? "Approve and apply this cut" : "Cut unavailable");
      approve.type = "button";
      approve.disabled = !candidate.can_apply;
      approve.addEventListener("click", async () => {
        const seconds = Number(payload.analysis_seconds || 600);
        const threshold = Number(payload.silence_threshold_db ?? -50);
        const minimumUs = Number(payload.minimum_silence_us || 100000);
        const question = "Remove only the measured " +
          (Number(candidate.measured_duration_us || 0) / 1000).toFixed(0) +
          " ms silence between “" + candidate.adjacent_words.before + "” and “" +
          candidate.adjacent_words.after + "”?";
        if (!window.confirm(question)) return;
        approve.disabled = true;
        try {
          await submitOperations([{
            name: "transcript.apply_silence_cut",
            arguments: {
              transcript_id: payload.transcript_id,
              clip_id: payload.clip_id,
              source_start_us: candidate.source_start_us,
              source_end_us: candidate.source_end_us,
              analysis_seconds: seconds,
              silence_threshold_db: threshold,
              minimum_silence_us: minimumUs
            }
          }], ["transcript.apply_silence_cut"]);
          status.textContent = "Approved cut queued. The edited project will be saved and rendered.";
          host.replaceChildren();
        } catch (error) {
          status.textContent = error.message;
          approve.disabled = false;
        }
      });
      card.append(approve);
      host.append(card);
    });
  }

  function renderBeatCandidateReview(payload) {
    const status = byId("studio-beat-status");
    const host = byId("studio-beat-candidates");
    if (!host || !status) return;
    host.replaceChildren();

    const entries = flattenClips(currentProject || {});
    const selected = entries.find(({clip}) =>
      clip.id === beatAnalysisClipId && clip.media_id === payload.media_id
    ) || entries.find(({clip}) => clip.media_id === payload.media_id &&
      ["audio", "video"].includes(clip.kind));
    const clip = selected?.clip || null;
    const coverage = Number(payload.analysis_coverage_seconds || 0).toFixed(1);
    status.textContent = payload.measurement_status === "measured"
      ? payload.candidate_count + " heuristic beat candidate(s)" +
        (payload.estimated_bpm ? " · estimated " + payload.estimated_bpm + " BPM" : "") +
        ". Scanned " + coverage + " seconds" +
        (payload.full_duration_scanned ? " (full source)." : " (partial scan).")
      : payload.measurement_status === "silent"
        ? "No beat candidates found; the scanned audio appears silent."
        : "Beat analysis unavailable: " + String(payload.measurement_status || "unknown") + ".";

    (payload.limitations || []).forEach((limitation) => {
      host.append(element("p", "hint", limitation));
    });
    if (!payload.candidates?.length) {
      host.append(element("p", "hint", "No candidate transients were detected in the scanned section."));
      return;
    }
    if (!clip) {
      host.append(element("p", "hint", "Reload the project and select a clip using this source before adding markers."));
      return;
    }

    const sourceIn = Number(clip.source_in_us || 0);
    const playbackRate = Number(clip.playback_rate || 1);
    const sourceOut = Number(clip.source_out_us ??
      (sourceIn + Math.round(Number(clip.duration_us || 0) * playbackRate)));
    const animatedSpeed = (clip.keyframes || []).some(frame =>
      frame.property === "playback_rate"
    );

    payload.candidates.forEach((candidate) => {
      const sourceTimeUs = Math.round(Number(candidate.time_seconds) * 1000000);
      const canMap = Number.isFinite(sourceTimeUs) && sourceTimeUs >= sourceIn &&
        sourceTimeUs <= sourceOut && playbackRate > 0 && !animatedSpeed;
      const timelineTimeUs = canMap
        ? Math.max(0, Math.round(Number(clip.start_us || 0) +
          (sourceTimeUs - sourceIn) / playbackRate))
        : null;
      const alreadyMarked = canMap && (currentProject.markers || []).some(marker =>
        Math.abs(Number(marker.time_us) - timelineTimeUs) <= 10000
      );
      const card = element("article", "silence-candidate");
      card.append(
        element("strong", "", "Beat candidate · " + formatTime(sourceTimeUs)),
        element("p", "hint", "Heuristic transient · " +
          (payload.estimated_bpm ? "estimated tempo " + payload.estimated_bpm + " BPM" : "tempo not estimated") +
          (canMap ? " · timeline " + formatTime(timelineTimeUs) : " · outside the selected clip or unsupported speed curve"))
      );
      const add = element("button", "btn secondary",
        alreadyMarked ? "Marker already exists" : canMap ? "Add editable timeline marker" : "Marker unavailable");
      add.type = "button";
      add.disabled = !canMap || alreadyMarked;
      add.addEventListener("click", async () => {
        add.disabled = true;
        try {
          await submitOperations([{
            name: "timeline.add_marker",
            arguments: {
              time_us: timelineTimeUs,
              label: "Beat candidate",
              colour: "#6E9BFF"
            }
          }]);
          status.textContent = "Beat marker queued. It will appear in the timeline and marker list after the project refreshes.";
        } catch (error) {
          status.textContent = error.message;
          add.disabled = false;
        }
      });
      card.append(add);
      host.append(card);
    });
  }

  window.handleStudioAnalysisResult = handleStudioAnalysisResult;

  function selectedClipInstruction() {
    const selected = findSelectedClip();
    if (!selected) return "";
    const clip = selected.clip;
    return "Target clip context: clip_id=" + clip.id +
      ", track=" + selected.track.name +
      ", kind=" + clip.kind +
      ", start=" + formatTime(clip.start_us) +
      ", duration=" + formatTime(clip.duration_us) +
      ". Treat this clip as the intended target; do not change other clips unless the user's request requires it.\n";
  }

  window.renderStudioProject = renderProject;
  window.studioSelectedClipInstruction = selectedClipInstruction;
  window.getStudioPreviewMediaId = () => {
    const selected = findSelectedClip();
    return selected && selected.clip.kind === "video"
      ? selected.clip.media_id : "source-video";
  };

  const zoomInput = byId("timeline-zoom");
  if (zoomInput) zoomInput.addEventListener("input", renderTimeline);
  const timelineSurface = byId("timeline-scroll");
  if (timelineSurface) timelineSurface.addEventListener("keydown", handleTimelineKeydown);
  const previousEdit = byId("studio-previous-edit");
  if (previousEdit) previousEdit.addEventListener("click", () => navigateTimelineEdit(-1));
  const nextEdit = byId("studio-next-edit");
  if (nextEdit) nextEdit.addEventListener("click", () => navigateTimelineEdit(1));
  const fitTimeline = byId("studio-fit-timeline");
  if (fitTimeline) fitTimeline.addEventListener("click", fitTimelineToViewport);
  const mediaSearch=byId("media-bin-search");
  if(mediaSearch)mediaSearch.addEventListener("input",renderMediaBin);
  const mediaFolderFilter=byId("media-bin-folder-filter");
  if(mediaFolderFilter)mediaFolderFilter.addEventListener("change",renderMediaBin);
  const seek = byId("timeline-seek");
  if (seek) seek.addEventListener("input", () => setPlayhead(Number(seek.value)));
  const graphProperty = byId("keyframe-property");
  if (graphProperty) graphProperty.addEventListener("change", () => {
    syncKeyframeInterpolationControl();
    renderKeyframeGraph();
  });
  const graphZoom = byId("keyframe-graph-zoom");
  if (graphZoom) graphZoom.addEventListener("input", renderKeyframeGraph);
  const graphPan = byId("keyframe-graph-pan");
  if (graphPan) graphPan.addEventListener("input", renderKeyframeGraph);
  const graphReset = byId("keyframe-graph-reset");
  if (graphReset) graphReset.addEventListener("click", () => {
    if (graphZoom) graphZoom.value = "100";
    if (graphPan) graphPan.value = "0";
    renderKeyframeGraph();
  });
  const preview = byId("studio-preview");
  if (preview) preview.addEventListener("timeupdate", () => {
    if (!currentProject || !Number.isFinite(preview.currentTime)) return;
    const previewMediaId = preview.dataset.mediaId || "source-video";
    const main = flattenClips(currentProject).find(({clip}) =>
      clip.kind === "video" && clip.media_id === previewMediaId);
    const mapped = preview.dataset.previewMode === "composite"
      ? preview.currentTime * 1000000
      : main
        ? Number(main.clip.start_us || 0) +
          (preview.currentTime * 1000000 - Number(main.clip.source_in_us || 0)) /
          Number(main.clip.playback_rate || 1)
        : preview.currentTime * 1000000;
    playheadUs = Math.max(0, mapped);
    if (seek) seek.value = String(Math.round(playheadUs));
    if (byId("playhead-time")) byId("playhead-time").textContent = formatTime(playheadUs);
    document.querySelectorAll(".timeline-playhead").forEach((line) => {
      line.style.left = (playheadUs / 1000000 * timelinePixelsPerSecond) + "px";
    });
  });
  const timelineTab = byId("studio-tab-timeline");
  if (timelineTab) timelineTab.addEventListener("click", () => setView("timeline"));
  const mediaTab = byId("studio-tab-media");
  if (mediaTab) mediaTab.addEventListener("click", () => setView("media"));
  const clearSelection = byId("studio-clear-selection");
  if (clearSelection) clearSelection.addEventListener("click", () => {
    selectedClipId = "";
    selectedClipIds.clear();
    updateInspector();
    renderMediaBin();
  });
  const refresh = byId("refresh-studio-project");
  if (refresh) refresh.addEventListener("click", () => {
    if (typeof window.loadProject === "function") window.loadProject(false);
  });

  const run = async (calls, confirmations = []) => {
    try {
      await submitOperations(calls, confirmations);
      return true;
    } catch (error) {
      const status = byId("render-status");
      if (status) {
        status.textContent = error.message;
        status.className = "status error";
      }
      return false;
    }
  };
  const selected = () => findSelectedClip();
  const numeric = (id) => {
    const value = Number(byId(id)?.value);
    if (!Number.isFinite(value)) throw new Error("Enter a valid number in " + id + ".");
    return value;
  };
  const click = (id, callback) => {
    const button = byId(id);
    if (button) button.addEventListener("click", () => {
      try { Promise.resolve(callback()).catch((error) => {
        const status = byId("render-status");
        if (status) { status.textContent = error.message; status.className = "status error"; }
      }); } catch (error) {
        const status = byId("render-status");
        if (status) { status.textContent = error.message; status.className = "status error"; }
      }
    });
  };

  click("studio-add-transition", async () => {
    const fromId = byId("transition-from-clip")?.value;
    const toId = byId("transition-to-clip")?.value;
    if (!fromId || !toId || fromId === toId) throw new Error("Choose two different visual clips.");
    const from = flattenClips(currentProject).find(({clip}) => clip.id === fromId)?.clip;
    const to = flattenClips(currentProject).find(({clip}) => clip.id === toId)?.clip;
    if (!from || !to) throw new Error("Refresh the project and select existing clips.");
    const durationUs = secondsToUs(numeric("transition-duration"));
    const overlapUs = Number(from.start_us || 0) + Number(from.duration_us || 0) - Number(to.start_us || 0);
    if (durationUs !== overlapUs) throw new Error("Duration must exactly match the selected clips' overlap (" + (overlapUs / 1000000).toFixed(3) + " seconds).");
    const type = byId("transition-type").value;
    const parameters = type === "wipe" ? {
      direction: byId("transition-direction").value,
      softness: numeric("transition-softness")
    } : {};
    const ok=await run([{name:"timeline.add_transition",arguments:{
      from_clip_id:fromId,to_clip_id:toId,transition_type:type,duration_us:durationUs,parameters
    }}]);
    const status=byId("studio-transition-status");
    if(status)status.textContent=ok?"Transition added. Render the project to inspect it.":"Transition operation failed; see the status above.";
  });
  click("studio-update-transition", async () => {
    const id=byId("transition-existing")?.value;
    if(!id)throw new Error("Choose an existing transition first.");
    const type=byId("transition-type").value;
    const parameters=type==="wipe"?{
      direction:byId("transition-direction").value,
      softness:numeric("transition-softness")
    }:{};
    const ok=await run([{name:"timeline.update_transition",arguments:{transition_id:id,transition_type:type,parameters}}]);
    const status=byId("studio-transition-status");
    if(status)status.textContent=ok?"Transition updated. Render the project to inspect it.":"Transition update failed; see the status above.";
  });
  click("studio-remove-transition", async () => {
    const id=byId("transition-existing")?.value;
    if(!id)throw new Error("Choose an existing transition first.");
    if(!window.confirm("Remove this transition? The clips and overlap will remain."))return;
    const ok=await run([{name:"timeline.remove_transition",arguments:{transition_id:id}}]);
    const status=byId("studio-transition-status");
    if(status)status.textContent=ok?"Transition removed. The clip overlap remains.":"Transition removal failed; see the status above.";
  });
  click("studio-add-chroma", async () => {
    const item=selected();
    if(!item||!["video","image"].includes(item.clip.kind))throw new Error("Select a video or image clip first.");
    const parameters={
      key:byId("chroma-key-color").value,
      variance:numeric("chroma-variance"),
      similarity:numeric("chroma-similarity"),
      blend:numeric("chroma-blend"),
      spill_suppression:numeric("chroma-spill"),spill_type:byId("chroma-spill-type").value
    };
    const ok=await run([{name:"effect.add",arguments:{clip_id:item.clip.id,effect_type:"chroma",parameters}}]);
    const status=byId("studio-chroma-status");
    if(status)status.textContent=ok?"Chroma-key effect added. Use Undo to revert; render to inspect the result.":"Chroma-key operation failed; see the status above.";
  });

  const addMask = async (shape) => {
    const item=selected();if(!item||!["video","image"].includes(item.clip.kind))throw new Error("Select a video or image clip first.");
    const parameters={shape,center_x:0.5,center_y:0.5,width:0.75,height:0.75,softness:0.025,invert:false};
    const ok=await run([{name:"effect.add",arguments:{clip_id:item.clip.id,effect_type:"geometric_mask",parameters}}]);
    const status=byId("studio-mask-status");if(status)status.textContent=ok?shape+" mask added; use Undo to remove it.":"Mask operation failed.";
  };
  click("studio-add-circle-mask",()=>addMask("circle"));
  click("studio-add-rectangle-mask",()=>addMask("rectangle"));

  const addColourEffect = async (effectType, parameters) => {
    const item=selected();
    if(!item||!["video","image"].includes(item.clip.kind))throw new Error("Select a video or image clip first.");
    const ok=await run([{name:"effect.add",arguments:{clip_id:item.clip.id,effect_type:effectType,parameters}}]);
    const status=byId("studio-colour-status");
    if(status)status.textContent=ok?effectType.replace("_"," ")+" effect added. Use Undo to revert; render to inspect the result.":"Colour effect failed; see the status above.";
  };
  click("studio-add-brightness",()=>addColourEffect("brightness",{
    level:numeric("colour-brightness")
  }));
  click("studio-add-contrast",()=>addColourEffect("contrast",{
    value:numeric("colour-contrast")
  }));
  click("studio-add-saturation",()=>addColourEffect("saturation",{
    value:numeric("colour-saturation")
  }));
  click("studio-add-exposure",()=>addColourEffect("exposure",{
    exposure:numeric("colour-exposure"),black:numeric("colour-black")
  }));
  click("studio-add-temperature",()=>addColourEffect("temperature",{
    temperature:numeric("colour-temperature"),mix:numeric("colour-temperature-mix"),
    preserve_lightness:byId("colour-temperature-preserve").checked
  }));
  click("studio-add-hue",()=>addColourEffect("hue",{
    hue_degrees:numeric("colour-hue"),saturation:numeric("colour-hue-saturation"),
    brightness:numeric("colour-hue-brightness")
  }));
  click("studio-add-curves",()=>addColourEffect("curves",{
    master:byId("colour-curves-master").value.trim(),
    red:byId("colour-curves-red").value.trim(),
    green:byId("colour-curves-green").value.trim(),
    blue:byId("colour-curves-blue").value.trim()
  }));
  click("studio-add-vibrance",()=>addColourEffect("vibrance",{
    intensity:numeric("colour-vibrance")
  }));
  click("studio-add-hsl-range",()=>addColourEffect("hsl_range",{
    color_range:byId("colour-range-select").value,
    hue_degrees:numeric("colour-range-hue"),
    range_saturation:numeric("colour-range-saturation"),
    range_intensity:numeric("colour-range-intensity")
  }));
  click("studio-apply-lut",()=>addColourEffect("lut3d",{
    asset_id:byId("studio-lut-asset").value,
    interpolation:byId("studio-lut-interpolation").value
  }));
  click("studio-add-grain",()=>addColourEffect("film_grain",{
    strength:numeric("studio-grain-strength"),seed:numeric("studio-grain-seed")
  }));
  click("studio-add-vignette",()=>addColourEffect("vignette",{
    angle:numeric("studio-vignette-angle")
  }));
  click("studio-add-sharpen",()=>addColourEffect("sharpen",{
    amount:numeric("studio-sharpen-amount"),size:numeric("studio-sharpen-size")
  }));
  const builtInColourPresets={
    "warm-film":[
      {type:"temperature",parameters:{temperature:7200,mix:0.35,preserve_lightness:true}},
      {type:"vibrance",parameters:{intensity:0.25}},
      {type:"curves",parameters:{master:"0/0 0.5/0.58 1/1"}}
    ],
    "cool-cinema":[
      {type:"temperature",parameters:{temperature:5000,mix:0.4,preserve_lightness:true}},
      {type:"saturation",parameters:{value:0.9}},
      {type:"vignette",parameters:{angle:0.45}}
    ],
    vivid:[{type:"vibrance",parameters:{intensity:0.7}},{type:"saturation",parameters:{value:1.25}}],
    soft:[{type:"contrast",parameters:{value:0.85}},{type:"vibrance",parameters:{intensity:0.12}}]
  };
  const colourPresetStorageKey=()=>"video-editor-colour-presets:"+(currentProject?.id||"no-project");
  const refreshSavedColourPresets=()=>{
    const select=byId("studio-saved-colour-presets");if(!select)return;
    select.replaceChildren();let saved={};try{saved=JSON.parse(localStorage.getItem(colourPresetStorageKey())||"{}");}catch{}
    Object.keys(saved).sort().forEach(name=>{const option=element("option","",name);option.value=name;select.append(option);});
    if(!select.options.length){const option=element("option","","No saved presets yet");option.value="";select.append(option);}
  };
  click("studio-apply-colour-preset",async()=>{
    const item=selected();if(!item||!["video","image"].includes(item.clip.kind))throw new Error("Select a video or image clip first.");
    const preset=builtInColourPresets[byId("studio-colour-preset").value];if(!preset)throw new Error("Choose a supported built-in preset.");
    await run(preset.map(effect=>({name:"effect.add",arguments:{clip_id:item.clip.id,effect_type:effect.type,parameters:effect.parameters}})));
  });
  click("studio-save-colour-preset",()=>{
    const item=selected();if(!item||!["video","image"].includes(item.clip.kind))throw new Error("Select a video or image clip first.");
    const name=byId("studio-custom-preset-name").value.trim();if(!name||name.length>40)throw new Error("Enter a preset name from 1 to 40 characters.");
    const allowed=new Set(["brightness","contrast","saturation","exposure","temperature","hue","color_balance","curves","vibrance","hsl_range","lut3d","film_grain","vignette","sharpen"]);
    const effects=(item.clip.effects||[]).filter(effect=>allowed.has(effect.type)&&effect.enabled!==false).map(effect=>({type:effect.type,parameters:JSON.parse(JSON.stringify(effect.parameters||{}))}));
    if(!effects.length)throw new Error("Add an enabled supported colour effect before saving.");
    if(effects.length>20)throw new Error("A custom colour preset can contain at most 20 effects.");
    let saved={};try{saved=JSON.parse(localStorage.getItem(colourPresetStorageKey())||"{}");}catch{}saved[name]=effects;
    localStorage.setItem(colourPresetStorageKey(),JSON.stringify(saved));refreshSavedColourPresets();
    const status=byId("studio-colour-status");if(status)status.textContent="Saved as a browser-local preset for this project (not synced to other devices).";
  });
  click("studio-apply-saved-colour-preset",async()=>{
    const item=selected();if(!item||!["video","image"].includes(item.clip.kind))throw new Error("Select a video or image clip first.");
    const name=byId("studio-saved-colour-presets").value;if(!name)throw new Error("Choose a saved preset.");
    let saved={};try{saved=JSON.parse(localStorage.getItem(colourPresetStorageKey())||"{}");}catch{}
    const effects=saved[name];if(!Array.isArray(effects)||!effects.length||effects.length>20)throw new Error("Saved preset is invalid or exceeds 20 effects.");
    await run(effects.map(effect=>({name:"effect.add",arguments:{clip_id:item.clip.id,effect_type:effect.type,parameters:effect.parameters}})));
  });
  refreshSavedColourPresets();

  click("studio-add-colour-balance",()=>addColourEffect("color_balance",{
    red_shadows:numeric("colour-red-shadows"),green_shadows:numeric("colour-green-shadows"),
    blue_shadows:numeric("colour-blue-shadows"),red_midtones:numeric("colour-red-midtones"),
    green_midtones:numeric("colour-green-midtones"),blue_midtones:numeric("colour-blue-midtones"),
    red_highlights:numeric("colour-red-highlights"),green_highlights:numeric("colour-green-highlights"),
    blue_highlights:numeric("colour-blue-highlights"),
    preserve_lightness:byId("colour-balance-preserve").checked
  }));
  click("studio-reset-colour-effects", async () => {
    const item = selected();
    if (!item || !["video", "image"].includes(item.clip.kind)) {
      throw new Error("Select a video or image clip first.");
    }
    const supported = new Set([
      "brightness", "contrast", "saturation", "exposure",
      "temperature", "hue", "color_balance", "curves", "vibrance", "hsl_range",
      "lut3d",
      "film_grain",
      "vignette",
      "sharpen"
    ]);
    const effects = (item.clip.effects || []).filter(effect => supported.has(effect.type));
    if (!effects.length) throw new Error("This clip has no colour effects to reset.");
    if (!window.confirm("Remove all Layer 1 colour effects and Layer 2 colour effects from this clip? Undo can restore them.")) return;
    await run(effects.map(effect => ({
      name: "effect.remove",
      arguments: {clip_id: item.clip.id, effect_id: effect.id}
    })));
    const status = byId("studio-colour-status");
    if (status) status.textContent = "Colour effects removed. Use Undo to restore them.";
  });

  const titleTrackSelect = byId("studio-title-track");
  if (titleTrackSelect) titleTrackSelect.addEventListener("change", () => {
    const button = byId("studio-insert-title");
    if (button) button.disabled = !titleTrackSelect.value;
  });

  click("studio-insert-title", async () => {
    const status = byId("studio-title-status");
    const trackId = byId("studio-title-track")?.value;
    const track = (currentProject?.tracks || []).find((item) =>
      item.id === trackId && item.type === "text" && item.locked !== true
    );
    if (!track) throw new Error("Choose an unlocked text track first.");
    const templateId = byId("studio-title-template")?.value;
    const content = byId("studio-title-content")?.value.trim() || "";
    if (!content) throw new Error("Enter title wording before inserting the template.");
    if (content.length > 20000) throw new Error("Title wording is too long.");
    const durationSeconds = numeric("studio-title-duration");
    if (durationSeconds < 0.1 || durationSeconds > 600) {
      throw new Error("Title duration must be between 0.1 and 600 seconds.");
    }
    const durationUs = Math.round(durationSeconds * 1000000);
    const startUs = Math.max(0, Math.round(playheadUs));
    if (status) {
      status.textContent = "Inserting editable title at " + formatTime(startUs) + "…";
      status.className = "hint";
    }
    await submitOperations([{
      name: "timeline.add_text_clip",
      arguments: {
        track_id: track.id,
        content,
        start_us: startUs,
        duration_us: durationUs,
        template_id: templateId
      }
    }]);
    if (status) {
      status.textContent = "Title insertion queued. Once the project refreshes, select the new text clip to edit its wording, styling and animation.";
      status.className = "status success";
    }
  });

  click("studio-insert-graphic", async () => {
    const trackId = byId("studio-graphic-track")?.value;
    const track = (currentProject?.tracks || []).find((item) => item.id === trackId);
    if (!track || track.type !== "overlay" || track.locked === true) throw new Error("Choose an unlocked overlay track first.");
    const number = (id) => Number(byId(id)?.value);
    const durationSeconds = number("studio-graphic-duration");
    const x = number("studio-graphic-x") / 100;
    const y = number("studio-graphic-y") / 100;
    const width = number("studio-graphic-width") / 100;
    const height = number("studio-graphic-height") / 100;
    const opacity = number("studio-graphic-opacity") / 100;
    const strokeWidth = number("studio-graphic-stroke-width");
    if (!Number.isFinite(durationSeconds) || durationSeconds < 0.1 || durationSeconds > 600) throw new Error("Shape duration must be between 0.1 and 600 seconds.");
    if (x + width > 1 || y + height > 1) throw new Error("Shape must fit inside the video frame.");
    const graphic = {
      type: byId("studio-graphic-type").value, x, y, width, height,
      rotation_deg: number("studio-graphic-rotation"), opacity,
      fill: byId("studio-graphic-fill").value.toUpperCase(),
      stroke: byId("studio-graphic-stroke").value.toUpperCase(),
      stroke_width: strokeWidth
    };
    if (graphic.type === "arrow") {
      graphic.arrow = {x1: x, y1: y, x2: x + width, y2: y + height};
    }
    const status = byId("studio-graphic-status");
    if (status) { status.textContent = "Adding editable shape…"; status.className = "hint"; }
    await submitOperations([{
      name: "graphics.add_clip",
      arguments: {
        track_id: trackId, start_us: Math.max(0, Math.round(playheadUs)),
        duration_us: Math.round(durationSeconds * 1000000), graphic
      }
    }]);
    if (status) { status.textContent = "Shape added to the overlay timeline."; status.className = "status success"; }
  });

  click("studio-update-graphic", async () => {
    const item = selected();
    if (!item || item.clip.kind !== "graphic") throw new Error("Select a native graphic clip on the timeline first.");
    const number = (id) => Number(byId(id)?.value);
    const durationSeconds = number("studio-graphic-duration");
    const x = number("studio-graphic-x") / 100;
    const y = number("studio-graphic-y") / 100;
    const width = number("studio-graphic-width") / 100;
    const height = number("studio-graphic-height") / 100;
    if (!Number.isFinite(durationSeconds) || durationSeconds < 0.1 || durationSeconds > 600) throw new Error("Shape duration must be between 0.1 and 600 seconds.");
    if (x + width > 1 || y + height > 1) throw new Error("Shape must fit inside the video frame.");
    const graphic = {
      type: byId("studio-graphic-type").value, x, y, width, height,
      rotation_deg: number("studio-graphic-rotation"), opacity: number("studio-graphic-opacity") / 100,
      fill: byId("studio-graphic-fill").value.toUpperCase(),
      stroke: byId("studio-graphic-stroke").value.toUpperCase(),
      stroke_width: number("studio-graphic-stroke-width")
    };
    if (graphic.type === "arrow") graphic.arrow = {x1:x,y1:y,x2:x+width,y2:y+height};
    await submitOperations([{
      name: "graphics.update_clip",
      arguments: {clip_id:item.clip.id, duration_us:Math.round(durationSeconds*1000000), graphic}
    }]);
    const status = byId("studio-graphic-status");
    if (status) { status.textContent = "Selected shape updated."; status.className = "status success"; }
  });

  click("studio-transcript-search-button", async () => {
    const transcript = getSelectedTranscript();
    const query = byId("studio-transcript-search")?.value.trim() || "";
    if (!transcript) throw new Error("Choose a timed transcript first.");
    if (!query) throw new Error("Enter a word or phrase to search.");
    pendingTranscriptCut = null;
    byId("studio-transcript-matches").replaceChildren();
    byId("studio-transcript-status").textContent = "Searching transcript…";
    await submitOperations([{
      name: "transcript.search",
      arguments: {
        transcript_id: transcript.id,
        query,
        limit: 100
      }
    }], [], currentRevision);
  });

  click("studio-transcript-save-correction", async () => {
    const transcript = getSelectedTranscript();
    const correction = byId("studio-transcript-correction")?.value || "";
    if (!transcript || !transcriptSelection) throw new Error("Select a transcript word range first.");
    const words = correction.trim().split(/\\s+/);
    const expected = transcriptSelection.end - transcriptSelection.start + 1;
    if (!correction.trim() || words.length !== expected || words.some((word) => !word || word.length > 100 || !/[\p{L}\p{N}]/u.test(word))) {
      throw new Error("Enter exactly " + expected + " corrected word(s), each containing letters or numbers and no more than 100 characters.");
    }
    await submitOperations([{
      name: "transcript.update_words",
      arguments: {
        transcript_id: transcript.id,
        word_start_index: transcriptSelection.start,
        word_end_index: transcriptSelection.end,
        text: correction.trim()
      }
    }], [], currentRevision);
    const status = byId("studio-transcript-status");
    if (status) status.textContent = "Correction queued. Word timestamps and speaker metadata are preserved; Undo can restore the previous text.";
  });

  click("studio-transcript-preview-cut", async () => {
    const transcript = getSelectedTranscript();
    const selectedItem = selected();
    if (!transcript || !transcriptSelection) throw new Error("Select a transcript word range first.");
    if (!selectedItem || !["video","audio"].includes(selectedItem.clip.kind)) {
      throw new Error("Select the matching source video or audio clip on the timeline.");
    }
    pendingTranscriptCut = null;
    byId("studio-transcript-cut-review").replaceChildren();
    await submitOperations([{
      name: "transcript.propose_cut",
      arguments: {
        transcript_id: transcript.id,
        clip_id: selectedItem.clip.id,
        word_start_index: transcriptSelection.start,
        word_end_index: transcriptSelection.end
      }
    }], [], currentRevision);
  });

  const transcriptSelect = byId("studio-transcript-select");
  if (transcriptSelect) transcriptSelect.addEventListener("change", () => {
    transcriptPage = 0;
    transcriptSelection = null;
    pendingTranscriptCut = null;
    byId("studio-transcript-matches")?.replaceChildren();
    byId("studio-transcript-cut-review")?.replaceChildren();
    const correction = byId("studio-transcript-correction");
    if (correction) correction.value = "";
    renderTranscriptReview();
  });
  const transcriptSearch = byId("studio-transcript-search");
  if (transcriptSearch) transcriptSearch.addEventListener("keydown", (event) => {
    if (event.key === "Enter") byId("studio-transcript-search-button")?.click();
  });
  const transcriptCorrection = byId("studio-transcript-correction");
  if (transcriptCorrection) transcriptCorrection.addEventListener("input", refreshTranscriptSelectionControls);
  const previousTranscriptPage = byId("studio-transcript-previous-page");
  if (previousTranscriptPage) previousTranscriptPage.addEventListener("click", () => {
    transcriptPage = Math.max(0, transcriptPage - 1);
    renderTranscriptReview();
  });
  const nextTranscriptPage = byId("studio-transcript-next-page");
  if (nextTranscriptPage) nextTranscriptPage.addEventListener("click", () => {
    transcriptPage += 1;
    renderTranscriptReview();
  });

  click("studio-detect-beats", async () => {
    const item = selected();
    if (!item || !["video", "audio"].includes(item.clip.kind)) {
      throw new Error("Select an audio or video source clip first.");
    }
    const seconds = numeric("studio-beat-analysis-seconds");
    if (seconds < 1 || seconds > 600) {
      throw new Error("Beat analysis scan limit must be 1–600 seconds.");
    }
    beatAnalysisClipId = item.clip.id;
    const status = byId("studio-beat-status");
    const host = byId("studio-beat-candidates");
    if (host) host.replaceChildren();
    if (status) status.textContent = "Local beat analysis queued. No video render or project edit will be performed.";
    await submitOperations([{
      name: "audio.detect_beats",
      arguments: {media_id: item.clip.media_id, analysis_seconds: seconds}
    }]);
  });

  click("studio-review-silence", async () => {
    const item = selected();
    if (!item || !["video", "audio"].includes(item.clip.kind)) {
      throw new Error("Select a video or audio source clip first.");
    }
    const transcriptId = byId("studio-silence-transcript")?.value;
    if (!transcriptId) throw new Error("Load or import a timed transcript first.");
    const seconds = numeric("studio-silence-analysis-seconds");
    const threshold = numeric("studio-silence-threshold");
    const minimumUs = Math.round(numeric("studio-silence-minimum-ms") * 1000);
    if (seconds < 1 || seconds > 600) throw new Error("Audio scan limit must be 1–600 seconds.");
    if (threshold < -80 || threshold > -10) throw new Error("Silence threshold must be -80 to -10 dB.");
    if (minimumUs < 20000 || minimumUs > 10000000) throw new Error("Minimum silence must be 20–10,000 milliseconds.");
    const status = byId("studio-silence-status");
    const host = byId("studio-silence-candidates");
    if (host) host.replaceChildren();
    if (status) status.textContent = "Silence measurement queued. This runs in the cloud without rendering a new video.";
    await submitOperations([{
      name: "transcript.review_silence",
      arguments: {
        transcript_id: transcriptId,
        clip_id: item.clip.id,
        analysis_seconds: seconds,
        silence_threshold_db: threshold,
        minimum_silence_us: minimumUs
      }
    }]);
  });

  click("studio-save-text", () => {
    const item = selected();
    if (!item || item.clip.kind !== "text") throw new Error("Select a text or caption clip first.");
    const content = byId("studio-text-content").value;
    if (!content.trim()) throw new Error("Text or caption content cannot be empty.");
    const textStyle = {
      family: byId("studio-text-family").value.trim() || "Sans",
      size: Math.round(numeric("studio-text-size")),
      fgcolour: byId("studio-text-fgcolour").value.trim(),
      highlight_colour: byId("studio-text-highlight-colour").value,
      olcolour: byId("studio-text-olcolour").value.trim(),
      outline: Math.round(numeric("studio-text-outline")),
      weight: Math.round(numeric("studio-text-weight")),
      background_fill: Boolean(byId("studio-text-background-fill").checked),
      bgcolour: byId("studio-text-bgcolour").value,
      bgopacity: numeric("studio-text-bgopacity"),
      pad: Math.round(numeric("studio-text-pad")),
      shadow_color: byId("studio-text-shadow-color").value,
      shadow_x: Math.round(numeric("studio-text-shadow-x")),
      shadow_y: Math.round(numeric("studio-text-shadow-y")),
      shadow_opacity: numeric("studio-text-shadow-opacity"),
      shadow_blur: numeric("studio-text-shadow-blur"),
      letter_spacing_px: numeric("studio-text-letter-spacing"),
      line_spacing_px: Math.round(numeric("studio-text-line-spacing")),
      halign: byId("studio-text-halign").value,
      valign: byId("studio-text-valign").value,
      x_percent: numeric("studio-text-x"),
      y_percent: numeric("studio-text-y"),
      width_percent: numeric("studio-text-width"),
      height_percent: numeric("studio-text-height")
    };
    const colourPattern = /^(#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?|0x[0-9a-fA-F]{8}|white|black|red|green|blue)$/i;
    if (!colourPattern.test(textStyle.fgcolour) || !colourPattern.test(textStyle.highlight_colour) ||
        !colourPattern.test(textStyle.olcolour) || !colourPattern.test(textStyle.bgcolour) ||
        !colourPattern.test(textStyle.shadow_color)) {
      throw new Error("Use a supported colour name or a hex colour such as #FFFFFF.");
    }
    if (textStyle.x_percent + textStyle.width_percent > 100 ||
        textStyle.y_percent + textStyle.height_percent > 100) {
      throw new Error("The text box must stay inside the video frame.");
    }
    return run([{
      name: "text.update_clip",
      arguments: {clip_id: item.clip.id, content, text_style: textStyle}
    }]);
  });

  click("studio-apply-bilingual-preview", () => {
    const firstId = byId("studio-bilingual-first-track")?.value || "";
    const secondId = byId("studio-bilingual-second-track")?.value || "";
    if (!firstId || !secondId) throw new Error("Create two language-tagged text tracks first.");
    if (firstId === secondId) throw new Error("Choose two different language tracks.");
    const mode = byId("studio-bilingual-preview-mode")?.value || "both";
    if (!["both", "first", "second"].includes(mode)) throw new Error("Choose a supported bilingual preview mode.");
    const enabledById = {
      [firstId]: mode === "both" || mode === "first",
      [secondId]: mode === "both" || mode === "second"
    };
    const calls = Object.entries(enabledById).map(([track_id, enabled]) => ({
      name: "track.set_state", arguments: {track_id, enabled}
    }));
    return run(calls).then((result) => {
      message("studio-subtitle-status",
        mode === "both" ? "Both selected language tracks are enabled." :
          mode === "first" ? "Only the first selected language track is enabled." :
            "Only the second selected language track is enabled.",
        "success");
      return result;
    });
  });

  click("studio-export-subtitles", () => {
    const trackId = byId("studio-subtitle-track")?.value;
    const track = (currentProject?.tracks || []).find((item) => item.id === trackId);
    if (!track || track.locked === true) throw new Error("Choose an unlocked text track first.");
    const captionIO = window.VideoEditorCaptionIO;
    if (!captionIO) throw new Error("Subtitle export tools are not ready. Refresh the Studio and try again.");
    const format = byId("studio-subtitle-format")?.value || "srt";
    if (!["srt", "vtt"].includes(format)) throw new Error("Choose SRT or WebVTT subtitle export.");
    const content = captionIO.exportSubtitleTrack(track, format);
    if (typeof content !== "string" || !content.trim() || content.length > 1024 * 1024) {
      throw new Error("The selected subtitle track is empty or exceeds the 1 MB export limit.");
    }
    const blob = new Blob([content], {
      type: format === "vtt" ? "text/vtt;charset=utf-8" : "application/x-subrip;charset=utf-8"
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    const safeName = String(currentProject?.name || "captions")
      .toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 64) || "captions";
    anchor.href = url;
    const safeLanguage = String(track.language || "").toLowerCase()
      .replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 24);
    anchor.download = safeName + (safeLanguage ? "-" + safeLanguage : "") + "." + format;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    const status = byId("studio-subtitle-status");
    if (status) {
      status.textContent = "Exported " + format.toUpperCase() + " from " + track.name + ".";
      status.className = "status success";
    }
  });

  click("studio-group-clips", () => {
    const clipIds = [...selectedClipIds];
    if (clipIds.length < 2) throw new Error("Hold Shift and select at least two clips first.");
    return run([{name:"timeline.group_clips",arguments:{clip_ids:clipIds,name:"Linked clips"}}]);
  });
  click("studio-ungroup-clips", () => {
    const clipIds = [...selectedClipIds];
    if (!clipIds.length) throw new Error("Select grouped clips first.");
    return run([{name:"timeline.ungroup_clips",arguments:{clip_ids:clipIds}}]);
  });
  click("studio-add-marker", () => {
    const label = byId("timeline-marker-label").value.trim();
    if (!label) throw new Error("Enter a marker label.");
    return run([{name:"timeline.add_marker",arguments:{time_us:Math.max(0,Math.round(playheadUs)),label}}]);
  });
  click("studio-move-clip", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    return run([{name:"timeline.move_clip",arguments:{clip_id:item.clip.id,start_us:secondsToUs(numeric("clip-start-seconds"))}}]);
  });
  click("studio-trim-clip", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    const sourceIn = secondsToUs(numeric("clip-source-in"));
    const sourceOut = secondsToUs(numeric("clip-source-out"));
    if (sourceOut <= sourceIn) throw new Error("Source out must be later than source in.");
    return run([{name:"timeline.trim_clip",arguments:{clip_id:item.clip.id,source_in_us:sourceIn,source_out_us:sourceOut}}]);
  });
  click("studio-slip-clip", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    if (!["video", "audio"].includes(item.clip.kind)) {
      throw new Error("Slip editing is currently available for video/audio clips only.");
    }
    const offsetSeconds = numeric("clip-slip-offset");
    const deltaUs = Math.round(offsetSeconds * 1000000);
    if (!Number.isSafeInteger(deltaUs) || deltaUs === 0) {
      throw new Error("Enter a non-zero slip offset in seconds.");
    }
    return run([{name:"timeline.slip_clip",arguments:{
      clip_id:item.clip.id,delta_us:deltaUs
    }}]);
  });
  click("studio-apply-speed", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    return run([{name:"clip.set_speed",arguments:{
      clip_id:item.clip.id,
      playback_rate:numeric("clip-speed"),
      sync_linked:Boolean(byId("clip-sync-linked-speed")?.checked),
      preserve_pitch:Boolean(byId("clip-preserve-pitch")?.checked)
    }}]);
  });
  click("studio-create-freeze-frame", () => {
    const item = selected();
    if (!item || item.clip.kind !== "video") {
      throw new Error("Select a video clip to create a freeze-frame hold.");
    }
    const clip = item.clip;
    if ((clip.keyframes || []).some(frame => frame.property === "playback_rate")) {
      throw new Error("Freeze-frame placement on a speed-ramped clip is not supported yet.");
    }
    const localUs = Math.round(playheadUs - Number(clip.start_us || 0));
    if (localUs < 0 || localUs >= Number(clip.duration_us || 0)) {
      throw new Error("Move the playhead inside the selected video clip first.");
    }
    const trackId = byId("freeze-track")?.value;
    const overlay = (currentProject?.tracks || []).find(track =>
      track.id === trackId && track.type === "overlay" && track.locked !== true
    );
    if (!overlay) throw new Error("Choose an unlocked overlay track for the freeze hold.");
    const durationUs = secondsToUs(numeric("freeze-duration-seconds"));
    if (durationUs < 1 || durationUs > 600000000) {
      throw new Error("Freeze-frame duration must be between 0.000001 and 600 seconds.");
    }
    const sourceTimestampUs = Number(clip.source_in_us || 0) +
      Math.round(localUs * Number(clip.playback_rate || 1));
    return run([{name:"timeline.create_freeze_frame",arguments:{
      media_id:clip.media_id,track_id:overlay.id,timestamp_us:sourceTimestampUs,
      start_us:Math.round(playheadUs),duration_us:durationUs
    }}]);
  });
  click("studio-split-clip", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    const local = playheadUs - Number(item.clip.start_us || 0);
    if (local <= 0 || local >= Number(item.clip.duration_us || 0)) throw new Error("Move the playhead inside the selected clip before splitting.");
    return run([{name:"timeline.split_clip",arguments:{clip_id:item.clip.id,at_us:Math.round(local)}}]);
  });
  click("studio-duplicate-clip", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    return run([{name:"timeline.duplicate_clip",arguments:{
      clip_id:item.clip.id,start_us:Number(item.clip.start_us || 0)+Number(item.clip.duration_us || 0)
    }}]);
  });
  click("studio-delete-clip", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    if (!window.confirm("Delete this clip? This cannot be undone after it is rendered.")) return;
    return run([{name:"timeline.delete_clip",arguments:{clip_id:item.clip.id}}],["timeline.delete_clip"]);
  });
  click("studio-ripple-delete-clip", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    if (item.track.locked === true) throw new Error("Unlock this track before ripple deleting.");
    if (!window.confirm(
      "Ripple delete this clip and close the gap? Later clips on this same track will move left. Other tracks will not move."
    )) return;
    return run([{name:"timeline.ripple_delete_clip",arguments:{clip_id:item.clip.id}}],
      ["timeline.ripple_delete_clip"]);
  });
  click("studio-apply-framing", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    const mode = byId("clip-framing").value;
    const calls = [];
    if (mode !== "none" && item.clip.crop) {
      calls.push({name:"clip.set_crop",arguments:{
        clip_id:item.clip.id,mode:"none"
      }});
    }
    calls.push({name:"clip.set_framing",arguments:{
      clip_id:item.clip.id,mode,
      horizontal_alignment:byId("clip-horizontal").value,
      vertical_alignment:byId("clip-vertical").value
    }});
    return run(calls);
  });
  click("studio-apply-crop", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    if (!["video", "image"].includes(item.clip.kind)) {
      throw new Error("Manual crop is available for video and image clips only.");
    }
    const x = numeric("clip-crop-x") / 100;
    const y = numeric("clip-crop-y") / 100;
    const width = numeric("clip-crop-width") / 100;
    const height = numeric("clip-crop-height") / 100;
    if (x < 0 || y < 0 || width <= 0 || height <= 0 ||
        x + width > 1.000000001 || y + height > 1.000000001) {
      throw new Error("Crop must remain inside the source frame. Adjust left/top or reduce width/height.");
    }
    const calls = [];
    if (item.clip.framing) {
      calls.push({name:"clip.set_framing",arguments:{
        clip_id:item.clip.id,mode:"none"
      }});
    }
    calls.push({name:"clip.set_crop",arguments:{
      clip_id:item.clip.id,mode:"custom",x,y,width,height
    }});
    return run(calls);
  });
  click("studio-reset-crop", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    return run([{name:"clip.set_crop",arguments:{
      clip_id:item.clip.id,mode:"none"
    }}]);
  });
  click("studio-apply-transform", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    return run([{name:"clip.set_transform",arguments:{
      clip_id:item.clip.id,
      position_x:numeric("clip-position-x"),position_y:numeric("clip-position-y"),
      scale_x:numeric("clip-scale-x"),scale_y:numeric("clip-scale-y"),
      rotation_deg:numeric("clip-rotation"),opacity:numeric("clip-opacity"),
      anchor_x:numeric("clip-anchor-x")/100,anchor_y:numeric("clip-anchor-y")/100,
      flip_horizontal:Boolean(byId("clip-flip-horizontal").checked),
      flip_vertical:Boolean(byId("clip-flip-vertical").checked)
    }}]);
  });
  click("studio-reset-transform", () => {
    const item=selected(); if(!item)throw new Error("Select a clip first.");
    if(!["video","image"].includes(item.clip.kind))throw new Error("Only video/image clips support visual transforms.");
    if(!window.confirm("Reset position, scale, rotation, opacity, pivot and flips? Crop, framing and keyframes will be preserved."))return;
    return run([{name:"clip.set_transform",arguments:{
      clip_id:item.clip.id,position_x:0,position_y:0,scale_x:1,scale_y:1,
      rotation_deg:0,opacity:1,anchor_x:0.5,anchor_y:0.5,
      flip_horizontal:false,flip_vertical:false
    }}]);
  });
  click("studio-add-keyframe", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    const property = byId("keyframe-property").value;
    const arguments_ = {
      clip_id:item.clip.id,property,time_us:secondsToUs(numeric("keyframe-time")),
      value:numeric("keyframe-value"),interpolation:byId("keyframe-interpolation").value
    };
    if (property === "playback_rate") {
      arguments_.sync_linked = Boolean(byId("keyframe-sync-linked-speed")?.checked);
      arguments_.preserve_pitch = Boolean(byId("clip-preserve-pitch")?.checked ?? true);
    }
    return run([{name:"animation.set_keyframe",arguments:arguments_}]);
  });
  click("studio-remove-keyframe", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    const property = byId("keyframe-property").value;
    return run([{name:"animation.remove_keyframe",arguments:{
      clip_id:item.clip.id,property,
      time_us:secondsToUs(numeric("keyframe-time")),
      sync_linked:property === "playback_rate" && Boolean(byId("keyframe-sync-linked-speed")?.checked)
    }}]);
  });
  click("studio-reset-keyframes", () => {
    const item=selected();if(!item)throw new Error("Select a clip first.");
    const property = byId("keyframe-property").value;
    return run([{name:"animation.clear_keyframes",arguments:{
      clip_id:item.clip.id,property,
      sync_linked:property === "playback_rate" && Boolean(byId("keyframe-sync-linked-speed")?.checked)
    }}]);
  });
  click("studio-reset-all-keyframes", () => {
    const item=selected();if(!item)throw new Error("Select a clip first.");
    if(!window.confirm("Clear every keyframe on this clip?"))return;
    return run([{name:"animation.clear_keyframes",arguments:{clip_id:item.clip.id}}]);
  });
  click("studio-copy-keyframes", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    const frames = Array.isArray(item.clip.keyframes) ? item.clip.keyframes : [];
    if (!frames.length) throw new Error("The selected clip has no keyframes to copy.");
    if (frames.length > 20) throw new Error("Copying more than 20 keyframes at once is not supported.");
    keyframeClipboard = JSON.parse(JSON.stringify(frames));
    const status=byId("render-status");
    if(status){status.textContent=frames.length+" keyframe(s) copied. Select another clip and paste.";status.className="status success";}
  });
  click("studio-paste-keyframes", () => {
    const item = selected(); if (!item) throw new Error("Select a clip first.");
    if (!keyframeClipboard.length) throw new Error("Copy keyframes first.");
    if (keyframeClipboard.some((frame) => Number(frame.time_us) > Number(item.clip.duration_us || 0))) {
      throw new Error("The copied keyframes do not fit inside the selected clip.");
    }
    const calls=keyframeClipboard.map((frame)=>({
      name:"animation.set_keyframe",
      arguments:{
        clip_id:item.clip.id,property:frame.property,time_us:frame.time_us,
        value:frame.value,interpolation:frame.interpolation || "linear",
        ...(frame.property === "playback_rate" ? {
          sync_linked:Boolean(byId("keyframe-sync-linked-speed")?.checked),
          preserve_pitch:Boolean(byId("clip-preserve-pitch")?.checked ?? true)
        } : {}),
        ...(frame.bezier ? {bezier:frame.bezier} : {})
      }
    }));
    return run(calls);
  });
  click("studio-render-3d-scene", () => {
    if(!currentProject)throw new Error("Open a project first.");
    let scene;
    try { scene=JSON.parse(byId("scene3d-json").value); }
    catch (_) { throw new Error("The 3D scene definition must be valid JSON."); }
    const trackId=byId("scene3d-track").value;
    if(!trackId)throw new Error("Choose an unlocked video or overlay track.");
    const status=byId("scene3d-status");
    if(status)status.textContent="3D render queued. Blender will render real perspective-camera frames.";
    return run([{name:"scene3d.create_clip",arguments:{
      scene_json:JSON.stringify(scene),
      start_us:secondsToUs(numeric("scene3d-start-seconds")),
      track_id:trackId
    }}]);
  });
  click("studio-apply-motion-preset", () => {
    const item=selected(); if(!item)throw new Error("Select a clip first.");
    const clip=item.clip;
    const duration=Math.max(1,Number(clip.duration_us||1));
    const preset=byId("motion-preset").value;
    const windowUs=Math.min(600000,duration);
    const calls=[];
    const add=(property,time_us,value,interpolation="ease_in_out")=>{
      const arguments_={clip_id:clip.id,property,time_us,value,interpolation};
      if(property==="playback_rate") {
        arguments_.sync_linked=Boolean(byId("keyframe-sync-linked-speed")?.checked);
        arguments_.preserve_pitch=Boolean(byId("clip-preserve-pitch")?.checked ?? true);
      }
      calls.push({name:"animation.set_keyframe",arguments:arguments_});
    };
    if(preset==="fade_in"||preset==="fade_out"){
      if(!["video","image","text"].includes(clip.kind))throw new Error("Fade presets require a visual or text clip.");
      if(preset==="fade_in"){
        add("opacity",0,0,clip.kind==="text"?"linear":"ease_out");
        add("opacity",windowUs,1,clip.kind==="text"?"linear":"ease_out");
      }else{
        add("opacity",duration-windowUs,1,clip.kind==="text"?"linear":"ease_in");
        add("opacity",duration,0,clip.kind==="text"?"linear":"ease_in");
      }
    }else if(preset==="zoom_in"){
      if(!["video","image"].includes(clip.kind))throw new Error("Zoom presets require a video or image clip.");
      add("scale_x",0,0.9,"ease_out");add("scale_x",windowUs,1,"ease_out");
      add("scale_y",0,0.9,"ease_out");add("scale_y",windowUs,1,"ease_out");
    }else if(preset==="zoom_out"){
      if(!["video","image"].includes(clip.kind))throw new Error("Zoom presets require a video or image clip.");
      add("scale_x",0,1.15,"ease_out_quart");add("scale_x",windowUs,1,"ease_out_quart");
      add("scale_y",0,1.15,"ease_out_quart");add("scale_y",windowUs,1,"ease_out_quart");
    }else if(preset==="pan_left"||preset==="pan_right"){
      if(!["video","image"].includes(clip.kind))throw new Error("Pan presets require a video or image clip.");
      const from=preset==="pan_left"?80:-80;
      add("position_x",0,from,"ease_in_out");add("position_x",windowUs,0,"ease_in_out");
    }else if(["dolly_in","dolly_out","tilt_up_2d","tilt_down_2d","handheld_shake"].includes(preset)){
      if(!["video","image"].includes(clip.kind))throw new Error("Camera movement presets require a video or image clip.");
      if(clip.keyframes?.some(frame=>["position_x","position_y","scale_x","scale_y","rotation_deg"].includes(frame.property))){
        throw new Error("Remove existing transform keyframes before applying a camera movement preset.");
      }
      const start=0,end=windowUs;
      if(preset==="dolly_in"||preset==="dolly_out"){
        const from=preset==="dolly_in"?1:1.16,to=preset==="dolly_in"?1.16:1;
        add("scale_x",start,from,"ease_in_out");add("scale_x",end,to,"ease_in_out");
        add("scale_y",start,from,"ease_in_out");add("scale_y",end,to,"ease_in_out");
      }else if(preset==="tilt_up_2d"||preset==="tilt_down_2d"){
        const direction=preset==="tilt_up_2d"?-1:1;
        add("rotation_deg",start,0,"ease_in_out");add("rotation_deg",end,direction*3,"ease_in_out");
        add("position_y",start,0,"ease_in_out");add("position_y",end,direction*-10,"ease_in_out");
      }else if(preset==="handheld_shake"){
        // Handheld shake is a 2D transform effect, not a 3D camera simulation.
        const samples=[[0,0,0],[.18,7,-1.2],[.36,-6,1],[.54,5,-.8],[.72,-4,.6],[.88,2,-.3],[1,0,0]];
        for(const [ratio,x,rotation] of samples){
          const time=Math.round(end*ratio);
          add("position_x",time,x,"linear");add("position_y",time,Math.round(-x*.55),"linear");
          add("rotation_deg",time,rotation,"linear");
        }
      }
    }else if(preset==="crop_reveal"){
      if(!["video","image"].includes(clip.kind))throw new Error("Animated crop requires a video or image clip.");
      if(clip.framing)throw new Error("Clear automatic framing before using an animated crop preset.");
      add("crop_x",0,0.08,"ease_in_out");add("crop_x",windowUs,0,"ease_in_out");
      add("crop_y",0,0.08,"ease_in_out");add("crop_y",windowUs,0,"ease_in_out");
      add("crop_width",0,0.84,"ease_in_out");add("crop_width",windowUs,1,"ease_in_out");
      add("crop_height",0,0.84,"ease_in_out");add("crop_height",windowUs,1,"ease_in_out");
    }else if(preset==="pulse_loop"||preset==="float_loop"){
      if(clip.kind!=="text")throw new Error("Text loop presets require a text or caption clip.");
      const cycleUs=Math.floor(duration/3);
      if(cycleUs<100000)throw new Error("This text clip is too short for three safe loop cycles.");
      for(let cycle=0;cycle<3;cycle++){
        const start=cycle*cycleUs;
        const middle=start+Math.floor(cycleUs/2);
        const end=start+cycleUs;
        if(preset==="pulse_loop"){
          for(const property of ["scale_x","scale_y"]){
            add(property,start,1,"ease_in_out");
            add(property,middle,1.08,"ease_in_out");
            add(property,end,1,"ease_in_out");
          }
        }else{
          add("position_y",start,0,"ease_in_out");
          add("position_y",middle,-18,"ease_in_out");
          add("position_y",end,0,"ease_in_out");
        }
      }
    }else if(preset==="speed_ramp"){
      if(clip.kind!=="video")throw new Error("Speed ramp presets require a video clip.");
      add("playback_rate",0,0.75,"ease_in_out");
      add("playback_rate",Math.round(duration/2),1.5,"ease_in_out");
      add("playback_rate",duration,1,"ease_in_out");
    }else throw new Error("Unknown motion preset.");
    return run(calls);
  });
  click("studio-add-track", () => {
    const type = byId("new-track-type").value;
    const name = byId("new-track-name").value.trim();
    const language = byId("new-track-language")?.value.trim() || "";
    if (!name) throw new Error("Enter a track name.");
    if (language && type !== "text") throw new Error("A language tag can only be assigned to a text track.");
    const order=Math.max(-1,...(currentProject?.tracks || []).map((track)=>Number(track.order)||0))+1;
    const arguments_ = {track_type:type,name,order};
    if (language) arguments_.language = language;
    return run([{name:"timeline.add_track",arguments:arguments_}]);
  });
  click("studio-rename-track", () => {
    const track = selectedTrack(); if (!track) throw new Error("Select a track.");
    const name = byId("rename-track").value.trim();
    if (!name) throw new Error("Enter the new track name.");
    const arguments_ = {track_id:track.id,name};
    const language = byId("rename-track-language")?.value.trim() || "";
    if (language && track.type === "text") arguments_.language = language;
    if (language && track.type !== "text") throw new Error("A language tag can only be assigned to a text track.");
    return run([{name:"track.rename",arguments:arguments_}]);
  });
  click("studio-reorder-track", () => {
    const track = selectedTrack(); if (!track) throw new Error("Select a track.");
    const order = Math.round(numeric("track-order"));
    if (!Number.isInteger(order) || order < 0) throw new Error("Track position must be zero or higher.");
    return run([{name:"track.reorder",arguments:{track_id:track.id,order}}]);
  });
  click("studio-lock-track", () => {
    const track = selectedTrack(); if (!track) throw new Error("Select a track.");
    return run([{name:"track.set_locked",arguments:{track_id:track.id,locked:!Boolean(track.locked)}}]);
  });
  click("studio-toggle-track-enabled", () => {
    const track=selectedTrack();if(!track)throw new Error("Select a track.");
    return run([{name:"track.set_state",arguments:{track_id:track.id,enabled:track.enabled===false}}]);
  });
  click("studio-toggle-track-muted", () => {
    const track=selectedTrack();if(!track)throw new Error("Select a track.");
    return run([{name:"track.set_state",arguments:{track_id:track.id,muted:!Boolean(track.muted)}}]);
  });
  click("studio-toggle-track-visible", () => {
    const track=selectedTrack();if(!track)throw new Error("Select a track.");
    if(track.type==="audio")throw new Error("Audio tracks do not have a visual layer.");
    return run([{name:"track.set_state",arguments:{track_id:track.id,visible:track.visible===false}}]);
  });
  click("studio-toggle-track-solo", () => {
    const track=selectedTrack();if(!track)throw new Error("Select a track.");
    return run([{name:"track.set_state",arguments:{track_id:track.id,solo:!Boolean(track.solo)}}]);
  });
  click("studio-apply-track-blend", () => {
    const track=selectedTrack();if(!track)throw new Error("Select a track.");
    if(!["video","overlay"].includes(track.type))throw new Error("Blend modes require a visual track.");
    return run([{name:"track.set_state",arguments:{track_id:track.id,blend_mode:byId("track-blend-mode").value}}]);
  });
  click("studio-apply-track-audio", () => {
    const track=selectedTrack();if(!track)throw new Error("Select a track.");
    if(track.type==="text")throw new Error("Text tracks do not carry an audio signal.");
    return run([{name:"track.set_state",arguments:{
      track_id:track.id,
      audio_gain_db:numeric("track-audio-gain"),
      audio_pan:numeric("track-audio-pan")
    }}]);
  });
  click("studio-remove-track", () => {
    const track = selectedTrack(); if (!track) throw new Error("Select a track.");
    if (!window.confirm("Remove this track and all clips on it?")) return;
    return run([{name:"timeline.remove_track",arguments:{track_id:track.id}}],["timeline.remove_track"]);
  });
  click("studio-set-profile", () => {
    return run([{name:"project.set_profile",arguments:{
      width:Math.round(numeric("profile-width")),height:Math.round(numeric("profile-height")),
      fps_numerator:Math.round(numeric("profile-fps-num")),fps_denominator:Math.round(numeric("profile-fps-den"))
    }}]);
  });
  const preset=byId("profile-preset");
  if(preset)preset.addEventListener("change",()=>{
    const sizes={"9:16":[1080,1920],"16:9":[1920,1080],"1:1":[1080,1080],"4:5":[1080,1350]};
    const size=sizes[preset.value];
    if(size){byId("profile-width").value=String(size[0]);byId("profile-height").value=String(size[1]);}
  });
  click("studio-undo", () => run([{name:"history.undo",arguments:{}}]));
  click("studio-redo", () => run([{name:"history.redo",arguments:{}}]));
  const trackSelector = byId("manage-track");
  if (trackSelector) trackSelector.addEventListener("change", () => {
    const track = selectedTrack();
    document.querySelectorAll(".track-label").forEach((label) => {
      label.setAttribute("aria-pressed",
        label.dataset.trackId === (track?.id || "") ? "true" : "false");
    });
    if (track && byId("rename-track")) byId("rename-track").value = track.name;
    if (byId("rename-track-language")) byId("rename-track-language").value = track?.type === "text" ? (track.language || "") : "";
    if (track && byId("track-order")) byId("track-order").value = String(track.order);
    if (byId("track-blend-mode")) byId("track-blend-mode").value = track?.blend_mode || "normal";
    if (byId("track-audio-gain")) byId("track-audio-gain").value = String(track?.audio_gain_db ?? 0);
    if (byId("track-audio-pan")) byId("track-audio-pan").value = String(track?.audio_pan ?? 0);
    if (byId("studio-apply-track-audio")) byId("studio-apply-track-audio").disabled = !track || track.type === "text";
    if (byId("studio-lock-track")) byId("studio-lock-track").textContent = track?.locked ? "Unlock track" : "Lock track";
    if (byId("studio-toggle-track-enabled")) byId("studio-toggle-track-enabled").textContent = track?.enabled === false ? "Enable track" : "Disable track";
    if (byId("studio-toggle-track-visible")) {
      byId("studio-toggle-track-visible").textContent = track?.visible === false ? "Show visuals" : "Hide visuals";
      byId("studio-toggle-track-visible").disabled = !track || track.type === "audio";
      byId("studio-toggle-track-visible").title = track?.type === "audio"
        ? "Audio tracks do not have a visual layer."
        : "Hide the video/text layer but keep its audio unless muted.";
    }
    if (byId("studio-toggle-track-muted")) byId("studio-toggle-track-muted").textContent = track?.muted ? "Unmute track" : "Mute track";
    if (byId("studio-toggle-track-solo")) {
      byId("studio-toggle-track-solo").textContent = track?.solo ? "Unsolo track" : "Solo track";
      byId("studio-toggle-track-solo").disabled = !track || track.type === "text";
      byId("studio-toggle-track-solo").title = track?.type === "text"
        ? "Solo is available for video, overlay and audio tracks."
        : "Solo this track in the render.";
    }
    renderMediaBin();
  });
})();
