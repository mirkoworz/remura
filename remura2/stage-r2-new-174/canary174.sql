-- R2-NEW.174 isolated candidate, not an instruction to apply to MAIN.
-- Explicit singleton window; same SPOOL binding, no automatic provisioning/reset.
CREATE TABLE rc34174_budget (
 slot INTEGER PRIMARY KEY CHECK(slot=1),
 lo INTEGER NOT NULL UNIQUE CHECK(lo>=946684800000 AND lo%300000=0),
 hi INTEGER NOT NULL CHECK(hi>lo AND hi-lo<=5400000 AND hi%300000=0 AND hi+3600000<=4102444800000
    AND lo/86400000=(hi+3600000-1)/86400000),
 ing INTEGER NOT NULL DEFAULT 0 CHECK(ing BETWEEN 0 AND 30),
 pull INTEGER NOT NULL DEFAULT 0 CHECK(pull BETWEEN 0 AND 160),
 ack INTEGER NOT NULL DEFAULT 0 CHECK(ack BETWEEN 0 AND 40),
 reserve_read INTEGER NOT NULL DEFAULT 0 CHECK(reserve_read=96*ing+48*pull+48*ack AND reserve_read<=12480),
 reserve_write INTEGER NOT NULL DEFAULT 0 CHECK(reserve_write=8*ing+4*pull+16*ack AND reserve_write<=1520),
 observed_read INTEGER NOT NULL DEFAULT 0 CHECK(observed_read>=0),
 observed_write INTEGER NOT NULL DEFAULT 0 CHECK(observed_write>=0),
 finished INTEGER NOT NULL DEFAULT 0 CHECK(finished<=ing+pull+ack AND finished>=ing+pull+ack-1),
 halted INTEGER NOT NULL DEFAULT 0 CHECK(halted IN(0,1))
);
CREATE TABLE rc34174_packets (
 id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 20),
 lo INTEGER NOT NULL REFERENCES rc34174_budget(lo),
 close_ms INTEGER NOT NULL CHECK(close_ms>=lo AND close_ms%300000=0 AND close_ms<lo+5400000),
 sha TEXT NOT NULL UNIQUE CHECK(length(sha)=64 AND sha NOT GLOB '*[^a-f0-9]*'),
 received_ms INTEGER NOT NULL CHECK(received_ms-close_ms BETWEEN 0 AND 120000 AND received_ms<lo+5400000),
 body TEXT NOT NULL,
 raw_bytes INTEGER NOT NULL CHECK(raw_bytes BETWEEN 1 AND 144000 AND length(CAST(body AS BLOB))=raw_bytes),
 acked INTEGER NOT NULL DEFAULT 0 CHECK(acked IN(0,1))
);
CREATE INDEX rc34174_pending ON rc34174_packets(acked,id);
