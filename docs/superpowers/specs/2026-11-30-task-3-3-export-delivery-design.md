# Task 3.3 — Export and Delivery System Design

**Status:** User-approved design; implementation not yet approved.
**Branch:** `video-editor-lab`
**Baseline:** `7c9a44edf5f67b12520fa8f2126246255caba2db`

## Goal
Complete a safe, understandable export and delivery workflow for saved editing projects while reusing the existing MLT renderer, FFmpeg utilities, caption I/O module, Worker authentication, private GitHub release storage, and existing job infrastructure.

## Existing capabilities to preserve
- `render.export` renders the canonical project to MP4 through the verified MLT adapter and requires explicit confirmation.
- Export output names are constrained to safe MP4 basenames; existing files are not overwritten.
- The renderer mixes audio as part of video rendering.
- The project has a separate FFmpeg media-render utility and existing audio extraction support.
- Worker jobs already have queued/running/completed/failed states and private authenticated video downloads.
- Studio already exports a selected text track to SRT or VTT in the browser.
- Existing runner and private release asset upload are part of the delivery path.

## Approved design
1. **Video export settings:** expose only settings that the renderer can actually honor. Validate dimensions, frame-rate/profile and quality at the server/tool boundary; maintain safe defaults and reject unsupported combinations. Do not imply arbitrary codecs or settings are supported.
2. **Audio-only export:** add a project audio-mix export using the existing renderer/FFmpeg capabilities where feasible. Validate the resulting file with ffprobe, use a safe extension/MIME type, and deliver it through the existing private storage/authenticated download boundary. If the current worker cannot safely execute this path without a paid or production service, report the blocker rather than weakening storage controls.
3. **Caption export:** preserve the existing SRT/VTT serialization and improve Studio validation, selection feedback, accessible status and safe filename/download handling. Do not duplicate caption parsing/serialization.
4. **Export queue/history:** introduce a clear export history/queue experience with queued, running, completed and failed states, timestamps, progress where measurable, retry behavior only where safe, and completed-output download links. Reuse existing job records and execution dispatch where they represent the same export lifecycle; add a narrowly scoped persistence model only if the existing model cannot represent distinct exports. No unbounded polling or unbounded history.
5. **Delivery and recovery:** preserve authenticated ownership checks, private storage verification, safe filenames, bounded render time/output size, failure cleanup, and recoverable project state. Never expose private release asset URLs or credentials in public UI/API responses.

## Architecture and boundaries
- Python renderer/tool executor remains authoritative for project render settings and output validation.
- Cloudflare Worker remains the authenticated API and private delivery boundary.
- Existing GitHub Actions runner remains the rendering execution environment.
- Studio remains the user-facing settings, queue/history, caption-export and download interface.
- D1 is the durable source for export lifecycle records if a distinct export record is required.
- No client-side claim of completed export until the server confirms completion.

## Security, cost and failure handling
- Keep the project at $0: no paid service, billing activation, new paid API, or new runtime dependency.
- Do not add secrets to source, UI, test fixtures or logs.
- Validate every setting and identifier on the server; do not accept filesystem paths from the browser.
- Verify private storage before writing generated media.
- Enforce bounded input sizes, output sizes, render time and queue/history retention.
- Downloads must remain authenticated and scoped to the owning project/job.
- Handle failed renders, missing assets, invalid settings, expired/missing output assets, duplicate submissions and retry races without overwriting existing output.
- No deployment, publishing, release, merge or production configuration changes.

## Acceptance criteria
- Supported video settings are visible, validated and demonstrably affect renderer output; unsupported values fail safely.
- Audio-only export produces a valid probeable audio file from a project mix, or the work is explicitly blocked with evidence if the current infrastructure cannot support it safely.
- SRT and VTT exports remain valid and have accessible, accurate success/error feedback.
- Queue/history reflects server-confirmed lifecycle states and provides authenticated downloads only for completed exports.
- Security tests cover invalid settings, unsafe names/IDs, cross-owner access, private storage, missing output and failure cleanup.
- Existing project, editing, caption and render tests remain green.
- Fresh GitHub Actions verification is tied to the final application commit.
- No deployment or external publication occurs.

## Explicit exclusions
- Cloudflare production deployment or live-account configuration.
- Paid render infrastructure, paid storage, billing activation or new paid providers.
- Arbitrary codec/format support beyond verified renderer capability.
- Automatic publishing to social platforms.
- Merging to `main`.
