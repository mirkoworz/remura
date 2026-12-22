-- R2-NEW.146 candidate; DO NOT run on production before approved preflight.
-- Separate table, same D1 binding/database. Verify table absent before creation.
-- No modification of packets, no deletion, no new D1 resource.
CREATE TABLE canary_xag_146 (
  id INTEGER PRIMARY KEY,
  sha TEXT NOT NULL UNIQUE,
  received_ms INTEGER NOT NULL,
  body TEXT NOT NULL,
  raw_bytes INTEGER NOT NULL
);
