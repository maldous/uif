"""Pure typed scope amendment of a qualified BLOCKED Author; no effects or authority."""
from pathlib import PurePosixPath
from dataclasses import asdict
from .effect_authority import pinned_sha
from .handoff_store import require,digest
from .quota_handoff import token
from .stokowski_native_author_receipt import _approved_paths
BLOCKED_FIELDS={'schema','disposition','provider_outcome','product_outcome','launch_count','fence','attempt_id',
 'claim_request_id','grant_sha256','admission_original_sha256','provider_intent_sha256','provider_receipt_sha256',
 'protocol_terminal_sha256','qualified_result_sha256','invocation','route_id','model','thread_id','turn_id',
 'result_sha256','report_sha256','frame_sha256','author_workspace_receipt_sha256','stock_author_proof_sha256',
 'workspace_directory','workspace_sha256','worktree_sha256','approved_paths','changed_paths'}
AMENDMENT_FIELDS={'schema','disposition','provider_outcome','product_outcome','fence','attempt_id','claim_request_id',
 'grant_sha256','admission_original_sha256','provider_intent_sha256','provider_terminal_sha256','author_receipt_sha256',
 'result_sha256','report_sha256','approved_paths_before','approved_paths_after','retained_workspace_sha256',
 'archive_receipt_sha256','handoff_sha256','owner_decision_sha256','launch_history_sha256','workspace',
 'workspace_directory_before','workspace_directory_after','new_placement_sha256','launch_count_before',
 'max_additional_launches','blocked_original_sha256','release_receipt_sha256'}
def paths(value):
 require(type(value) in (list,tuple),'scope_amendment_paths')
 result=_approved_paths(value)
 require(tuple(value)==result,'scope_amendment_paths')
 return result
def directory(value):
 require(type(value) in (list,tuple) and len(value)==2 and all(type(v) is int and v>0 for v in value),'scope_amendment_directory')
 return tuple(value)
def validate_blocked_original(value):
 require(type(value) is dict and set(value)==BLOCKED_FIELDS
  and value['schema']=='uif.ordinary-author-blocked-original/1' and value['disposition']=='author-completed-blocked'
  and value['provider_outcome']=='completed' and value['product_outcome']=='blocked'
  and type(value['launch_count']) is int and value['launch_count']==1,'scope_amendment_blocked_original')
 for key in BLOCKED_FIELDS:
  if key.endswith('_sha256'):pinned_sha(value[key])
 for key in ('attempt_id','claim_request_id','invocation','route_id','thread_id','turn_id'):token(value[key])
 require(type(value['model']) is str and 0<len(value['model'])<=256,'scope_amendment_model')
 directory(value['workspace_directory']);approved=paths(value['approved_paths'])
 changed=tuple(value['changed_paths']);require(type(value['changed_paths']) in (list,tuple)
  and changed==tuple(sorted(set(changed))) and set(changed)<=set(approved),'scope_amendment_changed_paths')
 return value

def validate_scope_amendment(value,blocked_original,previous_admission=None,final_lease=None):
 b=validate_blocked_original(blocked_original);m=value
 require(type(m) is dict and set(m)==AMENDMENT_FIELDS
  and m['schema']=='uif.ordinary-author-blocked-scope-amendment/1'
  and m['disposition']=='author-blocked-owner-scope-amended'
  and m['provider_outcome']=='completed' and m['product_outcome']=='blocked'
  and type(m['launch_count_before']) is int and m['launch_count_before']==2
  and type(m['max_additional_launches']) is int and m['max_additional_launches']==1
  and m['blocked_original_sha256']==digest(b),'scope_amendment_shape')
 for key in AMENDMENT_FIELDS:
  if key.endswith('_sha256'):pinned_sha(m[key])
 for key in ('fence','attempt_id','claim_request_id','grant_sha256','admission_original_sha256','provider_intent_sha256','result_sha256','report_sha256'):
  require(m[key]==b[key],'scope_amendment_original_changed')
 require(m['provider_terminal_sha256']==b['protocol_terminal_sha256']
  and m['author_receipt_sha256']==b['author_workspace_receipt_sha256']
  and m['retained_workspace_sha256']==b['workspace_sha256'],'scope_amendment_receipt_changed')
 before=paths(m['approved_paths_before']);after=paths(m['approved_paths_after'])
 require(before==paths(b['approved_paths']) and set(before)<set(after),'scope_amendment_path_expansion')
 old=directory(m['workspace_directory_before']);new=directory(m['workspace_directory_after'])
 require(old==directory(b['workspace_directory']) and new!=old,'scope_amendment_fresh_directory')
 workspace=PurePosixPath(m['workspace']);require(workspace.is_absolute() and '..' not in workspace.parts
  and str(workspace)==m['workspace'],'scope_amendment_workspace')
 require(len({m['owner_decision_sha256'],m['archive_receipt_sha256'],m['handoff_sha256'],m['launch_history_sha256']})==4,
  'scope_amendment_independent_evidence')
 if previous_admission is not None:
  a=previous_admission
  require(str(a.workspace)==m['workspace'] and a.workspace_directory==old and a.approved_paths==before
   and a.assignment.attempts==(m['attempt_id'],),'scope_amendment_prior_admission')
 if final_lease is not None:require(asdict(final_lease.fence)==m['fence'],'scope_amendment_fence')
 return m

def amendment_reconstruction(material):
 return digest({'schema':'uif.author-scope-amendment-reconstruction/1','scope_amendment_sha256':digest(material),
  'blocked_original_sha256':pinned_sha(material['blocked_original_sha256']),
  'release_receipt_sha256':pinned_sha(material['release_receipt_sha256']),
  'new_placement_sha256':pinned_sha(material['new_placement_sha256'])})
