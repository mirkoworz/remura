-- R2-NEW.170 combined candidate ONLY. Single finite scope, no automatic provisioning/reset.
CREATE TABLE combined170_budget (
  slot INTEGER PRIMARY KEY CHECK(slot=1),
  lo INTEGER NOT NULL UNIQUE CHECK(lo>=946684800000 AND lo<4102444800000),
  hi INTEGER NOT NULL CHECK(hi>lo AND hi-lo<=3600000 AND hi<4102444800000),
  original_ing INTEGER NOT NULL DEFAULT 0 CHECK(original_ing BETWEEN 0 AND 24),
  delayed_ing INTEGER NOT NULL DEFAULT 0 CHECK(delayed_ing BETWEEN 0 AND 48),
  original_pull INTEGER NOT NULL DEFAULT 0 CHECK(original_pull BETWEEN 0 AND 120),
  delayed_pull INTEGER NOT NULL DEFAULT 0 CHECK(delayed_pull BETWEEN 0 AND 120),
  original_ack INTEGER NOT NULL DEFAULT 0 CHECK(original_ack BETWEEN 0 AND 40),
  delayed_ack INTEGER NOT NULL DEFAULT 0 CHECK(delayed_ack BETWEEN 0 AND 40),
  reserve_read INTEGER NOT NULL DEFAULT 0 CHECK(reserve_read BETWEEN 0 AND 15360),
  reserve_write INTEGER NOT NULL DEFAULT 0 CHECK(reserve_write BETWEEN 0 AND 1952),
  observed_read INTEGER NOT NULL DEFAULT 0 CHECK(observed_read>=0),
  observed_write INTEGER NOT NULL DEFAULT 0 CHECK(observed_write>=0),
  finished INTEGER NOT NULL DEFAULT 0 CHECK(finished BETWEEN 0 AND 248),
  halted INTEGER NOT NULL DEFAULT 0 CHECK(halted IN (0,1)),
  CHECK(original_pull+delayed_pull<=120),
  CHECK(original_ack+delayed_ack<=56)
);
CREATE TABLE original170_packets (
  id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 20),
  lo INTEGER NOT NULL,
  sha TEXT NOT NULL UNIQUE CHECK(length(sha)=64 AND sha NOT GLOB '*[^a-f0-9]*'),
  received_ms INTEGER NOT NULL CHECK(received_ms>=lo),
  body TEXT NOT NULL,
  raw_bytes INTEGER NOT NULL CHECK(raw_bytes BETWEEN 1 AND 144000 AND length(CAST(body AS BLOB))=raw_bytes),
  row_sha TEXT CHECK(row_sha IS NULL OR (length(row_sha)=64 AND row_sha NOT GLOB '*[^a-f0-9]*')),
  acked INTEGER NOT NULL DEFAULT 0 CHECK(acked IN (0,1)),
  FOREIGN KEY(lo) REFERENCES combined170_budget(lo)
);
CREATE INDEX original170_pending ON original170_packets(acked,id);
CREATE TABLE delayed170_packets (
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
  FOREIGN KEY(lo) REFERENCES combined170_budget(lo)
);
CREATE INDEX delayed170_pending ON delayed170_packets(acked,id);
