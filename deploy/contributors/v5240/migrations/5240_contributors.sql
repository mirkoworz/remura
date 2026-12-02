-- REMURA Contributors V52.40 | Forward migration of the two proposal triggers.
-- Apply as one atomic D1 migration. Writes and Telegram must be closed.
-- Invalid JSON aborts the migration when a precondition or the installed DDL differs.
SELECT json(CASE WHEN
  EXISTS (SELECT 1 FROM lab_delivery_realm_v3019 WHERE id=1 AND realm='STAGING_CANDIDATE')
  AND EXISTS (SELECT 1 FROM lab_state WHERE id=1 AND read_enabled=1 AND write_enabled=0 AND recovery_enabled=0)
  AND EXISTS (SELECT 1 FROM lab_telegram_policy_v3012 WHERE id=1 AND enabled=0)
  AND NOT EXISTS (SELECT 1 FROM lab_telegram_outbox_v3012 WHERE state IN ('PENDING','SENDING','UNKNOWN'))
  AND NOT EXISTS (SELECT 1 FROM lab_proposal_outbox_v3019 WHERE state IN ('PENDING','SENDING','UNKNOWN'))
  AND EXISTS (SELECT 1 FROM sqlite_schema WHERE type='trigger' AND name='lab_proposal_guard_v3019' AND sql='CREATE TRIGGER lab_proposal_guard_v3019 BEFORE INSERT ON lab_proposals_v3019 BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM lab_identities i CROSS JOIN lab_state s
 WHERE i.subject=NEW.subject AND i.email_tag=NEW.email_tag AND i.revoked=0 AND s.id=1 AND s.read_enabled=1 AND s.write_enabled=1 AND s.recovery_enabled=0
 AND (NEW.publication_mode=''TEST'' OR i.slot IN(''friend-b'',''friend-c''))) THEN RAISE(ABORT,''proposal_denied'') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM lab_level_catalog_v110 c WHERE
 (c.market,c.provider,c.ticker,c.product,c.contract,c.source_group)=(NEW.market,NEW.provider,NEW.ticker,NEW.product,NEW.contract,NEW.source_group) AND c.active=1) THEN RAISE(ABORT,''mapping_denied'') END;
 SELECT CASE WHEN NEW.publication_mode=''TELEGRAM'' AND (instr(upper(NEW.note),''TEST'')>0 OR instr(upper(NEW.note),''COLLAUDO'')>0 OR instr(upper(NEW.note),''NON OPERATIVO'')>0 OR instr(upper(NEW.note),''NON-OPERATIVO'')>0) THEN RAISE(ABORT,''test_denied'') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM json_each(NEW.prices_json) WHERE type<>''text'' OR length(value)>17 OR value GLOB ''*[^0-9.]*'' OR value NOT GLOB ''*[1-9]*'' OR length(value)-length(replace(value,''.'',''''))>1)
 OR (SELECT COUNT(DISTINCT value) FROM json_each(NEW.prices_json))<>json_array_length(NEW.prices_json) THEN RAISE(ABORT,''prices_invalid'') END;
 SELECT CASE WHEN json_array_length(NEW.prices_json)
 + (SELECT COUNT(*) FROM lab_level_attempts_v110 WHERE subject=NEW.subject AND duplicate_of IS NULL AND substr(received_utc,1,10)=substr(NEW.received_utc,1,10))
 + (SELECT COALESCE(SUM(json_array_length(prices_json)),0) FROM lab_proposals_v3019 WHERE subject=NEW.subject AND substr(received_utc,1,10)=substr(NEW.received_utc,1,10))>20 THEN RAISE(ABORT,''capacity'') END;
 SELECT CASE WHEN 1
 + (SELECT COUNT(*) FROM lab_level_attempts_v110 WHERE subject=NEW.subject AND substr(received_utc,1,10)=substr(NEW.received_utc,1,10))
 + (SELECT COUNT(*) FROM lab_proposals_v3019 WHERE subject=NEW.subject AND substr(received_utc,1,10)=substr(NEW.received_utc,1,10))>60 THEN RAISE(ABORT,''capacity'') END;
END')
  AND EXISTS (SELECT 1 FROM sqlite_schema WHERE type='trigger' AND name='lab_proposal_decision_enqueue_v3019' AND sql='CREATE TRIGGER lab_proposal_decision_enqueue_v3019 AFTER INSERT ON lab_proposal_decision_v3019 WHEN NEW.action=''APPROVED'' BEGIN
 INSERT INTO lab_proposal_outbox_v3019(proposal_id,epoch,state,queued_utc)
 SELECT e.id,p.epoch,''PENDING'',NEW.decided_utc FROM lab_proposals_v3019 e
 JOIN lab_proposal_admission_v3019 a ON a.proposal_id=e.id
 JOIN lab_telegram_policy_v3012 p ON p.id=1 AND p.enabled=1 AND p.epoch=a.epoch
 JOIN lab_identities i ON i.subject=e.subject AND i.email_tag=e.email_tag AND i.revoked=0 AND i.slot IN(''friend-b'',''friend-c'')
 JOIN lab_telegram_sources_v3012 m ON (m.market,m.provider,m.ticker,m.product,m.contract)=(e.market,e.provider,e.ticker,e.product,e.contract)
 JOIN lab_level_catalog_v110 c ON (c.market,c.provider,c.ticker,c.product,c.contract,c.source_group)=(e.market,e.provider,e.ticker,e.product,e.contract,e.source_group) AND c.active=1
 WHERE e.id=NEW.proposal_id AND e.publication_mode=''TELEGRAM'' AND e.provider<>''ECB'';
END')
  THEN 'true' ELSE 'REMURA trigger precondition failed' END);

DROP TRIGGER lab_proposal_guard_v3019;
CREATE TRIGGER lab_proposal_guard_v3019 BEFORE INSERT ON lab_proposals_v3019 BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM lab_identities i CROSS JOIN lab_state s
 WHERE i.subject=NEW.subject AND i.email_tag=NEW.email_tag AND i.revoked=0 AND s.id=1 AND s.read_enabled=1 AND s.write_enabled=1 AND s.recovery_enabled=0
 AND (NEW.publication_mode='TEST' OR i.slot IN('friend-a','friend-b','friend-c'))) THEN RAISE(ABORT,'proposal_denied') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM lab_level_catalog_v110 c WHERE
 (c.market,c.provider,c.ticker,c.product,c.contract,c.source_group)=(NEW.market,NEW.provider,NEW.ticker,NEW.product,NEW.contract,NEW.source_group) AND c.active=1) THEN RAISE(ABORT,'mapping_denied') END;
 SELECT CASE WHEN NEW.publication_mode='TELEGRAM' AND (instr(upper(NEW.note),'TEST')>0 OR instr(upper(NEW.note),'COLLAUDO')>0 OR instr(upper(NEW.note),'NON OPERATIVO')>0 OR instr(upper(NEW.note),'NON-OPERATIVO')>0) THEN RAISE(ABORT,'test_denied') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM json_each(NEW.prices_json) WHERE type<>'text' OR length(value)>17 OR value GLOB '*[^0-9.]*' OR value NOT GLOB '*[1-9]*' OR length(value)-length(replace(value,'.',''))>1)
 OR (SELECT COUNT(DISTINCT value) FROM json_each(NEW.prices_json))<>json_array_length(NEW.prices_json) THEN RAISE(ABORT,'prices_invalid') END;
 SELECT CASE WHEN json_array_length(NEW.prices_json)
 + (SELECT COUNT(*) FROM lab_level_attempts_v110 WHERE subject=NEW.subject AND duplicate_of IS NULL AND substr(received_utc,1,10)=substr(NEW.received_utc,1,10))
 + (SELECT COALESCE(SUM(json_array_length(prices_json)),0) FROM lab_proposals_v3019 WHERE subject=NEW.subject AND substr(received_utc,1,10)=substr(NEW.received_utc,1,10))>20 THEN RAISE(ABORT,'capacity') END;
 SELECT CASE WHEN 1
 + (SELECT COUNT(*) FROM lab_level_attempts_v110 WHERE subject=NEW.subject AND substr(received_utc,1,10)=substr(NEW.received_utc,1,10))
 + (SELECT COUNT(*) FROM lab_proposals_v3019 WHERE subject=NEW.subject AND substr(received_utc,1,10)=substr(NEW.received_utc,1,10))>60 THEN RAISE(ABORT,'capacity') END;
END;

DROP TRIGGER lab_proposal_decision_enqueue_v3019;
CREATE TRIGGER lab_proposal_decision_enqueue_v3019 AFTER INSERT ON lab_proposal_decision_v3019 WHEN NEW.action='APPROVED' BEGIN
 INSERT INTO lab_proposal_outbox_v3019(proposal_id,epoch,state,queued_utc)
 SELECT e.id,p.epoch,'PENDING',NEW.decided_utc FROM lab_proposals_v3019 e
 JOIN lab_proposal_admission_v3019 a ON a.proposal_id=e.id
 JOIN lab_telegram_policy_v3012 p ON p.id=1 AND p.enabled=1 AND p.epoch=a.epoch
 JOIN lab_identities i ON i.subject=e.subject AND i.email_tag=e.email_tag AND i.revoked=0 AND i.slot IN('friend-a','friend-b','friend-c')
 JOIN lab_telegram_sources_v3012 m ON (m.market,m.provider,m.ticker,m.product,m.contract)=(e.market,e.provider,e.ticker,e.product,e.contract)
 JOIN lab_level_catalog_v110 c ON (c.market,c.provider,c.ticker,c.product,c.contract,c.source_group)=(e.market,e.provider,e.ticker,e.product,e.contract,e.source_group) AND c.active=1
 WHERE e.id=NEW.proposal_id AND e.publication_mode='TELEGRAM' AND e.provider<>'ECB';
END;
