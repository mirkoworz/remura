-- R2-NEW.168 stage ONLY. Do not apply to MAIN without fresh preflight.
-- Separate tables; no trigger or reference to production/codec1 tables.
-- Explicit singleton window provision (see contract); no automatic expiry/delete.
CREATE TABLE delayed168_budget (
  slot INTEGER PRIMARY KEY CHECK(slot=1),
  lo INTEGER NOT NULL UNIQUE CHECK(lo>=946684800000 AND lo<4102444800000),
  hi INTEGER NOT NULL CHECK(hi>lo AND hi-lo<=3600000 AND hi<4102444800000),
  ing INTEGER NOT NULL DEFAULT 0 CHECK(ing BETWEEN 0 AND 48),
  pull INTEGER NOT NULL DEFAULT 0 CHECK(pull BETWEEN 0 AND 132),
  ack INTEGER NOT NULL DEFAULT 0 CHECK(ack BETWEEN 0 AND 40),
  reserve_read INTEGER NOT NULL DEFAULT 0 CHECK(reserve_read BETWEEN 0 AND 20000),
  reserve_write INTEGER NOT NULL DEFAULT 0 CHECK(reserve_write BETWEEN 0 AND 2000),
  observed_read INTEGER NOT NULL DEFAULT 0 CHECK(observed_read>=0),
  observed_write INTEGER NOT NULL DEFAULT 0 CHECK(observed_write>=0),
  finished INTEGER NOT NULL DEFAULT 0 CHECK(finished BETWEEN 0 AND 220),
  halted INTEGER NOT NULL DEFAULT 0 CHECK(halted IN (0,1))
);
CREATE TABLE delayed168_packets (
  id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 32),
  lo INTEGER NOT NULL,
  sha TEXT NOT NULL UNIQUE CHECK(length(sha)=64 AND sha NOT GLOB '*[^a-f0-9]*'),
  lane TEXT NOT NULL CHECK(lane IN ('154B','152')),
  close_ms INTEGER NOT NULL CHECK(close_ms>=lo AND close_ms%300000=0),
  source_ms INTEGER NOT NULL CHECK(source_ms-close_ms BETWEEN 60000 AND 240000),
  received_ms INTEGER NOT NULL CHECK(received_ms-source_ms BETWEEN 0 AND 120000),
  body TEXT NOT NULL,
  raw_bytes INTEGER NOT NULL CHECK(raw_bytes BETWEEN 1 AND 4096 AND length(CAST(body AS BLOB))=raw_bytes),
  acked INTEGER NOT NULL DEFAULT 0 CHECK(acked IN (0,1)),
  FOREIGN KEY(lo) REFERENCES delayed168_budget(lo)
);
CREATE INDEX delayed168_pending ON delayed168_packets(acked,id);
