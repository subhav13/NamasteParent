INSERT INTO owner_call(id,binding,expires,state,release_sha)
VALUES(1,'',0,'STOPPED','')
ON CONFLICT(id) DO UPDATE SET state='STOPPED', binding='', attempt=NULL,
    expires=0, release_sha=''
RETURNING id, state;
