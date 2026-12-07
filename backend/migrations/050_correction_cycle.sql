ALTER TABLE rehearsal_dispatches DROP CONSTRAINT rehearsal_dispatches_pkey;
ALTER TABLE rehearsal_dispatches ADD PRIMARY KEY (notice_code, edition);
ALTER TABLE rehearsal_dispatches ADD COLUMN superseded_at timestamptz;
CREATE UNIQUE INDEX one_active_envelope_per_notice
    ON rehearsal_dispatches (notice_code) WHERE superseded_at IS NULL;

ALTER TABLE stamp_impressions ADD COLUMN carried_from_edition integer;
ALTER TABLE stamp_impressions DROP CONSTRAINT stamp_impressions_slip_ref_key;
CREATE UNIQUE INDEX fresh_slip_ref_unique
    ON stamp_impressions (slip_ref) WHERE carried_from_edition IS NULL;
CREATE UNIQUE INDEX one_slip_per_notice_edition
    ON stamp_impressions (notice_code, edition, slip_ref);
ALTER TABLE stamp_impressions ADD CONSTRAINT carried_from_impression
    FOREIGN KEY (notice_code, carried_from_edition, chapter)
    REFERENCES stamp_impressions (notice_code, edition, chapter);
