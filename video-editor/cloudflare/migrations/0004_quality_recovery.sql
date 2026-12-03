-- Task 3.4: bounded technical output receipts and integrity digests for saved checkpoints.
ALTER TABLE jobs ADD COLUMN quality_receipt_json TEXT;
ALTER TABLE jobs ADD COLUMN project_checkpoint_sha256 TEXT;
ALTER TABLE jobs ADD COLUMN history_state_sha256 TEXT;
