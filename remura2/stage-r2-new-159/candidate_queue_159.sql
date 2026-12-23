-- R2-NEW.159 candidate only. Do NOT execute on MAIN during offline stage.
-- Separate table, no reference to production packets or RC3.4 canary table.
CREATE TABLE codec1_xag_159 (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sha TEXT NOT NULL UNIQUE CHECK(length(sha)=64),
  received_ms INTEGER NOT NULL,
  body TEXT NOT NULL,
  raw_bytes INTEGER NOT NULL CHECK(raw_bytes BETWEEN 1 AND 144000),
  row_sha TEXT CHECK(row_sha IS NULL OR length(row_sha)=64)
);
