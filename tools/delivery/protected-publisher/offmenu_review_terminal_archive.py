"""Owner-only immutable archive writer for exact terminal OffMenu recovery.

No tracker mutation, validator operation, model invocation or publication.
Caller proves original native source/authority and owner custody under the
incumbent locks. The final receipt is published only after exact sidecars.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from offmenu_review_terminal import canonical, digest, require, _read_private, project_terminal_snapshot, session_locator
from offmenu_enrollment import read_private

REVIEW = "review:offmenu-reviewer"
PHASE = "offmenu-review-provider-terminal-no-effect"
MAX_LOG = 16*1024*1024


def stamp(text):
    """Exact RFC3339Nano nanoseconds plus canonical UTC Go rendering."""
    m=re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})",text or "")
    require(m is not None,"terminal exact owner timestamp unavailable")
    base=dt.datetime.fromisoformat(m[1]+m[3].replace('Z','+00:00')).astimezone(dt.timezone.utc)
    sec=int(base.timestamp());frac=int((m[2] or '').ljust(9,'0'))
    v=base.strftime('%Y-%m-%dT%H:%M:%S')+(('.'+f'{frac:09d}'.rstrip('0')) if frac else '')+'Z'
    return sec*10**9+frac,v


def _private_log(path,archived,compressed):
    st=path.lstat();require(path.resolve()==path and stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid()
                and st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o600,"terminal owner diagnostic custody")
    require(not archived or st.st_size<=MAX_LOG,"terminal retained log too large")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        start=os.fstat(fd);require((start.st_dev,start.st_ino)==(st.st_dev,st.st_ino),"terminal log replaced")
        with os.fdopen(fd,'rb',closefd=False) as f:
            if compressed:
                with gzip.GzipFile(fileobj=f) as z:raw=z.read(MAX_LOG+1)
                require(len(raw)<=MAX_LOG,"terminal compressed log extent")
            else:
                offset=max(0,start.st_size-MAX_LOG);trim=False
                if offset:
                    f.seek(offset-1);trim=f.read(1)!=b'\n'
                f.seek(offset);raw=f.read(start.st_size-offset)
                require(len(raw)==start.st_size-offset,"terminal log changed while reading")
                if trim:
                    _,sep,raw=raw.partition(b'\n');require(bool(sep),"terminal incomplete log")
        end=os.fstat(fd);current=path.lstat()
        require((end.st_dev,end.st_ino)==(current.st_dev,current.st_ino)==(start.st_dev,start.st_ino)
                and current.st_size>=start.st_size and (not archived or (start.st_size,start.st_mtime_ns)==(end.st_size,end.st_mtime_ns)==(current.st_size,current.st_mtime_ns)),
                "terminal retained log rotated or changed")
        return raw
    finally:os.close(fd)


def working_line(logdir, uid, identifier, failed):
    """Mirror native exact bounded owner rotated-log transition witness."""
    d=Path(logdir);require(d.is_absolute() and d.resolve()==d,"terminal daemon log root")
    start,end=(stamp(failed[k])[0] for k in ('StartedAt','FinishedAt'))
    entries=[]
    for p in d.iterdir():
        m=re.fullmatch(r'itervox-(\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d\.\d{3})\.log(\.gz)?',p.name)
        if not m:continue
        at=dt.datetime.strptime(m[1],'%Y-%m-%dT%H-%M-%S.%f').replace(tzinfo=dt.timezone.utc)
        ns=int(at.timestamp())*10**9+at.microsecond*1000
        entries.append((ns,p,bool(m[2])))
    entries.sort();require(len({x[0] for x in entries})==len(entries),"terminal duplicate log rotation")
    previous=None;selected=[]
    for at,p,compressed in entries:
        if at+10**6>=start and (previous is None or previous<=end):selected.append((p,True,compressed))
        previous=at
    selected.append((d/'itervox.log',False,False));require(len(selected)<=6,"terminal owner log retention extent")
    suffix=(' level=INFO msg="orchestrator: issue transitioned" issue_id='+uid+' issue_identifier='+identifier+' from="In Review" to=Ready').encode()
    matched=[]
    for path,archived,compressed in selected:
        # Only complete lines; no unrelated body leaves this restricted parser.
        for raw in _private_log(path,archived,compressed).split(b'\n')[:-1]:
            if not raw.startswith(b'time=') or not raw.endswith(suffix):continue
            at=stamp(raw[5:-len(suffix)].decode())[0]
            if start<=at<=end:matched.append(raw)
    require(len(matched)==1,"terminal exact own Ready transition absent or ambiguous")
    return matched[0]


def ready_scope(fresh,failed,working,*,uid,identifier,archive_order=False):
    """Authenticated complete current owner observation, no state invention."""
    require(fresh['id']==uid and fresh['identifier']==identifier and fresh['state']=='Ready'
            and fresh['comments_complete'] is True,"terminal current original Ready scope differs")
    start,end=(stamp(failed[k])[0] for k in ('StartedAt','FinishedAt'))
    suffix=(' level=INFO msg="orchestrator: issue transitioned" issue_id='+uid+' issue_identifier='+identifier+' from="In Review" to=Ready').encode()
    require(working.startswith(b'time=') and working.endswith(suffix),"terminal exact own transition bytes differ")
    transition=stamp(working[5:-len(suffix)].decode())[0];updated,updated_text=stamp(fresh['updated_at'])
    require(start<=updated<=transition<=end,"terminal later owner transition or edit")
    records=[];seen=set();previous=None
    for c in fresh['comments']:
        require(type(c) is dict and set(c)=={'id','at','body_sha256','author_sha256'}
                and type(c['id']) is str and bool(c['id']) and c['id'] not in seen
                and all(re.fullmatch('[a-f0-9]{64}',c[k]) for k in ('body_sha256','author_sha256')),
                "terminal complete comment metadata differs")
        at,at_text=stamp(c['at']);require(at<=updated,"terminal later or unsorted comment")
        if archive_order:require(previous is None or previous<=at,"terminal later or unsorted comment")
        previous=at;seen.add(c['id']);records.append((at,dict(id=c['id'],at=at_text,body_sha256=c['body_sha256'],author_sha256=c['author_sha256'])))
    # Fresh API ordering is not custody. Canonicalize *only after* complete
    # unique metadata and time and author-metadata checks. Equal instants sort by exact ID.
    # Retained raw archives continue to verify their original monotonic order.
    if not archive_order:records.sort(key=lambda row:(row[0],row[1]['id']))
    # Exact Go struct order and compact JSON, no newline (strings ASCII here).
    return updated_text,json.dumps([row[1] for row in records],separators=(',',':'),ensure_ascii=True).encode()


def stable_terminal_capture(work,claim,failed,source_paths):
    """Exact reviewed role-specific session path, stable pair, private disposable copy.

    Caller independently observes no active or pending native reviewer and
    original failed history; never opens the live database as a SQLite client.
    """
    w=Path(work);loc=session_locator(w,claim)
    root=w.parent.parent/'agent-state/home/.local/share/uif-wrapper/sessions'/loc
    info=root.lstat();require(root.resolve()==root and stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid()
                            and stat.S_IMODE(info.st_mode)==0o700,"terminal original private session root")
    paths=[root/'opencode.db',root/'opencode.db-wal']
    raw=[_read_private(paths[0]),_read_private(paths[1])]
    require(raw==[_read_private(paths[0]),_read_private(paths[1])],"terminal original session pair changed")
    with tempfile.TemporaryDirectory(prefix='offmenu-review-terminal-capture-') as t:
        dest=Path(t);copy=[dest/'opencode.db',dest/'opencode.db-wal']
        for p,b in zip(copy,raw):
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as f:f.write(b)
        packet=project_terminal_snapshot(*copy,session_id=failed['agentSessionID'],session_locator_sha256=loc,
                  identifier=failed['Identifier'],source_paths=source_paths,started_ms=stamp(failed['StartedAt'])[0]//10**6,
                  finished_ms=stamp(failed['FinishedAt'])[0]//10**6)
    require(raw==[_read_private(paths[0]),_read_private(paths[1])] and [digest(x) for x in raw]==[packet['db_sha256'],packet['wal_sha256']],
            "terminal raw DB/WAL pair changed during projection")
    return packet,raw


def archive_path(registry,uid,failed_run):
    require(re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',uid) and re.fullmatch(r'run-[a-f0-9]+',failed_run),"terminal archive identity")
    p=Path(registry);s=p.lstat();require(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o700,"terminal native archive root differs")
    return p/('offmenu-review-terminal-'+digest(uid.encode())+'-'+failed_run+'.json')


def _exclusive(path,raw):
    require(type(raw) is bytes and bool(raw),"terminal raw archive absent")
    try:fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    except FileExistsError:
        require(_read_private(path)==raw,"terminal existing archive differs; no overwrite")
        return
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    d=os.open(path.parent,os.O_DIRECTORY);os.fsync(d);os.close(d)


def publish_archive(registry,failed,*,route_raw,stage_raw,journal_raw,verdict_raw,branch_before_raw,packet,snapshots,
                    working_raw,comments_raw,issue_updated_at,prepared_raw,creation_raw,numbered_raw,custody):
    """Append-only final evidence; only called by the authenticated locked owner.

    Native independently revalidates every raw sidecar before distinct election.
    """
    route=json.loads(route_raw);uid=route['issue_id'];identifier=route['identifier'];claim=route['native_stages'][REVIEW]
    archive=archive_path(registry,uid,failed['runID']);stage=json.loads(stage_raw);journal=json.loads(journal_raw)
    require(failed['Identifier']==identifier and failed['runID']==claim['run_id']==failed['nativeOriginalRunID']
            and failed['Kind']=='reviewer' and failed['Status']=='failed' and failed['nativeClaimStage']==REVIEW
            and failed['agentSessionID']==claim['session']==failed['nativeExitSessionID'] and failed['TurnCount']==1
            and failed['TotalTokens']>0 and not any(failed.get(k) for k in ('reviewVerdict','reviewedHead','reviewedTree','reviewedVerdictSHA','nativeResumed','nativeVerifiedUnsent','nativeSessionMismatch','publicationPending','PRURL','evidencePending')),
            "terminal archived prior reviewer not failed")
    require(journal['issue_id']==uid and journal['run_id']==journal['role_original_run']==failed['runID'] and journal['phase']=='reserved'
            and journal['role']=='review' and journal['role_profile']=='offmenu-reviewer' and journal['stage']==REVIEW
            and journal['turn']==1 and journal['session']=='' and 'stream_sha256' not in journal and 'exit' not in journal
            and verdict_raw==b'{}\n',"terminal original reserved journal or placeholder differs")
    require(custody.get('version')==1 and custody.get('phase')=='offmenu-review-terminal-owner-custody'
            and custody.get('issue_id')==uid and custody.get('identifier')==identifier
            and custody.get('state')=='open' and custody.get('merged') is False and custody.get('draft') is False
            and all(type(custody.get(k)) is int and custody[k]==0 for k in ('public_review_count','public_review_comment_count','merge_intent_count','unknown_effect_count'))
            and all(re.fullmatch('[a-f0-9]{64}',custody.get(k,'')) for k in ('controller_observation_sha256','create_ref_receipt_sha256'))
            and custody['live_base']==stage['base'] and custody['ref_head']==stage['head'],"terminal locked owner observation differs")
    require(stage['issue_id']==uid and stage['identifier']==identifier and stage['run_id']==route['native_launch']['run_id']
            and all(stage[k]==custody[k] for k in ('head','base','tree','branch')) and stage['run_id']==custody['source_run_id']
            and claim['session']==packet['session_id'] and packet['error_type']=='provider.rate-limit' and packet['error_status']==429
            and [digest(x) for x in snapshots]==[packet['db_sha256'],packet['wal_sha256']]
            and claim['reviewed_validation_sha']==custody['validation_sha256'] and claim['reviewed_validation_input_sha']==custody['validation_input_sha256']
            and claim['reviewed_validation_host_run_id']==custody['host_run_id'] and claim['reviewed_validation_host_evidence_sha256']==custody['host_evidence_sha256'],
            "terminal source / positive validator / old host differs")
    side={'history':canonical(failed),'route':route_raw,'stage':stage_raw,'journal':journal_raw,'verdict':verdict_raw,'branch-before':branch_before_raw,
          'terminal':canonical(packet),'working':working_raw,'comments':comments_raw,'prepared':prepared_raw,'creation':creation_raw,
          'numbered':numbered_raw,'custody':canonical(custody),'db':snapshots[0],'wal':snapshots[1]}
    fields={k:custody[k] for k in ('source_run_id','host_run_id','host_evidence_sha256','validation_sha256','validation_input_sha256',
                                    'operation_key','prepared_receipt_sha256','creation_receipt_sha256','numbered_receipt_sha256','pr_number','pr_node','pr_owner')}
    require(all(fields[k+'_receipt_sha256']==digest(side[k]) for k in ('prepared','creation','numbered')),
            "terminal prepared raw custody digests differ")
    receipt=dict(version=1,phase=PHASE,issue_id=uid,identifier=identifier,failed_run_id=failed['runID'],failed_stage=REVIEW,
                 failed_session=failed['agentSessionID'],history_sha256=digest(side['history']),route_sha256=digest(route_raw),
                 stage_sha256=digest(stage_raw),journal_sha256=digest(journal_raw),verdict_sha256=digest(verdict_raw),
                 branch_before_sha256=digest(branch_before_raw),terminal_sha256=digest(side['terminal']),
                 working_sha256=digest(working_raw),comments_sha256=digest(comments_raw),issue_updated_at=issue_updated_at,
                 custody_observation_sha256=digest(side['custody']),**fields)
    # Partial writes are retained. An idempotent exact same archive may finish;
    # mismatched/unknown bytes hold, and no sidecar can overwrite old evidence.
    for suffix,raw in side.items():_exclusive(Path(str(archive)+'.'+suffix),raw)
    _exclusive(archive,canonical(receipt))
    return digest(canonical(receipt))

def selected_terminal_review(pinned):
    """Resolve only one immutable distinct successor of the original review."""
    stages=pinned.get('native_stages',{});prefix=REVIEW+':terminal:'
    aliases=[k for k in stages if k.startswith(prefix)]
    if not aliases:return REVIEW
    require(len(aliases)==1,"multiple OffMenu terminal review successors")
    key=aliases[0];new=stages[key];old=stages[REVIEW];launch=pinned['native_launch']
    require(key==prefix+old['run_id'] and new['stage']==key
            and new.get('reviewed_validation_terminal_run_id')==old['run_id']
            and re.fullmatch('[a-f0-9]{64}',new.get('reviewed_validation_terminal_receipt_sha256',''))
            and new['run_id'] not in (old['run_id'],launch['run_id'])
            and new.get('session') not in (old['session'],launch['session'])
            and new['role_profile']==old['role_profile']=='offmenu-reviewer'
            and not new.get('reviewed_validation_source_run_id') and not old.get('reviewed_validation_source_run_id')
            and bool(old.get('reviewed_validation_host_run_id'))
            and all(new.get(k)==old.get(k) for k in ('reviewed_validation_sha','reviewed_validation_input_sha',
                    'reviewed_validation_host_run_id','reviewed_validation_host_evidence_sha256','requested_model')),
            "OffMenu distinct terminal successor identity differs")
    return key


def verify_terminal_review_archive(registry,pinned,stage,validation,history):
    """Independent protected consumer; the prior failure never qualifies a review."""
    from offmenu_review_terminal_owner import prepared_identity
    key=selected_terminal_review(pinned)
    require(key!=REVIEW,"terminal successor not selected")
    old=pinned['native_stages'][REVIEW];new=pinned['native_stages'][key]
    path=archive_path(registry,pinned['issue_id'],old['run_id'])
    raw=_read_private(path);receipt=json.loads(raw)
    require(digest(raw)==new['reviewed_validation_terminal_receipt_sha256']
            and receipt['version']==1 and receipt['phase']==PHASE
            and receipt['issue_id']==pinned['issue_id'] and receipt['identifier']==pinned['identifier']
            and receipt['failed_stage']==REVIEW and receipt['failed_run_id']==old['run_id']
            and receipt['failed_session']==old['session'],"terminal archive identity differs")
    names={'history':'history_sha256','route':'route_sha256','stage':'stage_sha256','journal':'journal_sha256',
           'verdict':'verdict_sha256','branch-before':'branch_before_sha256','terminal':'terminal_sha256',
           'working':'working_sha256','comments':'comments_sha256','prepared':'prepared_receipt_sha256',
           'creation':'creation_receipt_sha256','numbered':'numbered_receipt_sha256','custody':'custody_observation_sha256'}
    side={n:_read_private(Path(str(path)+'.'+n)) for n in names}
    require(all(digest(side[n])==receipt[h] for n,h in names.items()),"terminal archive sidecar differs")
    failed=json.loads(side['history']);archived=json.loads(side['route']);intent=json.loads(side['stage']);journal=json.loads(side['journal'])
    rows=[r for r in history if r.get('Identifier')==pinned['identifier']]
    require(len([r for r in rows if r==failed])==1 and failed['repositoryRoute']==archived
            and failed['runID']==failed['nativeOriginalRunID']==old['run_id']
            and failed['Kind']=='reviewer' and failed['Status']=='failed' and failed['nativeClaimStage']==REVIEW
            and failed['agentSessionID']==failed['nativeExitSessionID']==old['session']
            and failed['TurnCount']==1 and failed['TotalTokens']>0
            and not any(failed.get(k) for k in ('reviewVerdict','reviewedHead','reviewedTree','reviewedVerdictSHA',
                 'nativeResumed','nativeVerifiedUnsent','nativeSessionMismatch','publicationPending','PRURL','evidencePending'))
            and archived==dict(pinned,native_stages={k:v for k,v in pinned['native_stages'].items() if k!=key}),
            "terminal failed immutable history/route differs")
    require(all(intent[k]==stage[k] for k in ('issue_id','identifier','branch','run_id','base','head','tree','handoff_sha256'))
            and stage['run_id']==pinned['native_launch']['run_id'] and side['verdict']==b'{}\n'
            and journal['phase']=='reserved' and journal['issue_id']==pinned['issue_id']
            and journal['run_id']==journal['role_original_run']==old['run_id'] and journal['turn']==1
            and journal['session']=='' and journal['role']=='review' and journal['role_profile']=='offmenu-reviewer'
            and journal['stage']==REVIEW and 'exit' not in journal and 'stream_sha256' not in journal,
            "terminal retained native source or old journal differs")
    journal_key=digest((old['run_id']+'\0'+'1').encode());rh=digest(pinned['issue_id'].encode())
    old_terminal=Path(registry)/('model-terminal-'+rh+'-'+journal_key+'.json')
    require(not old_terminal.exists() and not old_terminal.is_symlink()
            and _read_private(Path(registry)/('model-turn-'+rh+'-'+journal_key+'.json'))==side['journal']
            and _read_private(Path(registry)/('stage-'+rh+'.json'))==side['stage'],
            "terminal current private originals changed")
    baseline=json.loads(side['branch-before'])
    require(baseline['head']==stage['head'] and baseline['tree']==stage['tree']
            and baseline['dirty']=={} and baseline['status_captured'] is True and baseline['reflog_captured'] is True
            and bool(baseline['remote_refs']) and baseline['reflog_count']>0,"terminal old exact branch baseline differs")
    require(ready_scope(dict(id=pinned['issue_id'],identifier=pinned['identifier'],state='Ready',comments_complete=True,
                updated_at=receipt['issue_updated_at'],comments=json.loads(side['comments'])),failed,side['working'],
                uid=pinned['issue_id'],identifier=pinned['identifier'],archive_order=True)==(receipt['issue_updated_at'],side['comments']),
            "terminal exact historical Ready owner evidence differs")
    plan=prepared_identity(stage,validation,side['prepared'],side['creation'],side['numbered'],
              host_run_id=old['reviewed_validation_host_run_id'],host_evidence_sha256=old['reviewed_validation_host_evidence_sha256'])
    custody=json.loads(side['custody'])
    require(all(custody.get(k)==v for k,v in plan.items())
            and all(receipt.get(k)==plan[k] for k in ('source_run_id','host_run_id','host_evidence_sha256','validation_sha256',
                     'validation_input_sha256','operation_key','prepared_receipt_sha256','creation_receipt_sha256',
                     'numbered_receipt_sha256','pr_number','pr_node','pr_owner'))
            and custody['phase']=='offmenu-review-terminal-owner-custody' and custody['version']==1
            and custody['state']=='open' and custody['merged'] is False and custody['draft'] is False
            and all(type(custody.get(k)) is int and custody[k]==0 for k in ('public_review_count','public_review_comment_count','merge_intent_count','unknown_effect_count'))
            and all(re.fullmatch('[a-f0-9]{64}',custody.get(k,'')) for k in ('controller_observation_sha256','create_ref_receipt_sha256'))
            and custody['live_base']==stage['base'] and custody['ref_head']==stage['head'],
            "terminal old locked PR custody differs")
    packet=json.loads(side['terminal'])
    work=Path(pinned['route']['root'])/'issues'/rh/'worktrees'/pinned['identifier']
    locator=session_locator(work,old)
    require(packet['session_locator_sha256']==locator,"terminal historical session locator differs")
    # Independently reproduce the exact real historical DB/WAL projection.
    # Synthetic worker lifecycle labels cannot qualify a protected settlement.
    reproduced=project_terminal_snapshot(Path(str(path)+'.db'),Path(str(path)+'.wal'),
          session_id=old['session'],session_locator_sha256=locator,identifier=pinned['identifier'],
          source_paths=stage['paths'],started_ms=stamp(failed['StartedAt'])[0]//10**6,finished_ms=stamp(failed['FinishedAt'])[0]//10**6)
    require(reproduced==packet and canonical(packet)==side['terminal'],"terminal retained DB observation differs")
    return key
