-- Task 3.3: durable export jobs share the existing authenticated render queue.
-- Existing rows remain project jobs; export rows snapshot the parent project's
-- canonical revision and keep their own lifecycle and private output asset.
ALTER TABLE jobs ADD COLUMN job_type TEXT NOT NULL DEFAULT 'project'
  CHECK (job_type IN ('project', 'export'));
ALTER TABLE jobs ADD COLUMN parent_job_id TEXT;
ALTER TABLE jobs ADD COLUMN export_type TEXT
  CHECK (export_type IS NULL OR export_type IN ('video', 'audio'));
ALTER TABLE jobs ADD COLUMN export_settings_json TEXT;
ALTER TABLE jobs ADD COLUMN export_request_id TEXT;
ALTER TABLE jobs ADD COLUMN output_filename TEXT NOT NULL DEFAULT 'edited-video.mp4';
ALTER TABLE jobs ADD COLUMN output_content_type TEXT NOT NULL DEFAULT 'video/mp4';
ALTER TABLE jobs ADD COLUMN progress_percent INTEGER NOT NULL DEFAULT 0
  CHECK (progress_percent BETWEEN 0 AND 100);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_export_request_unique
  ON jobs(parent_job_id, export_request_id)
  WHERE job_type = 'export' AND export_request_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS jobs_parent_exports_created
  ON jobs(parent_job_id, created_at DESC)
  WHERE job_type = 'export';
