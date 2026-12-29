UPDATE owner_call SET state='ARMED'
WHERE id=1 AND state='PREPARED'
  AND release_sha='<40-hex>' AND length(release_sha)=40
  AND expires>unixepoch()+75
  AND EXISTS (SELECT 1 FROM system_controls
              WHERE id='communications' AND communications_stopped=0)
RETURNING id, state, release_sha, expires;
