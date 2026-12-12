"""Retained positive Author custody, explicitly not whole-issue acceptance."""
from dataclasses import asdict
from .effect_authority import Lease, ReleaseReceipt, pinned_sha
from .handoff_store import require,digest
from .quota_handoff import token
from .stokowski_author_scope_amendment import BLOCKED_FIELDS,paths,directory
FIELDS=BLOCKED_FIELDS|{'total_counted_launches','max_additional_author_launches','transfer_purpose',
 'checkpoint_intent_sha256','staged_patch_sha256','staged_postimages_sha256','launch_history_sha256'}
def validate_retained_author_result(value,*,final_lease=None,previous_admission=None):
 m=value
 require(type(m)is dict and set(m)==FIELDS and m['schema']=='uif.ordinary-author-retained-result/1'
  and m['disposition']=='author-complete-awaiting-checkpoint'and m['provider_outcome']=='completed'
  and m['product_outcome']=='complete'and m['transfer_purpose']=='checkpoint-review-publish'
  and type(m['launch_count'])is int and m['launch_count']==1
  and type(m['total_counted_launches'])is int and m['total_counted_launches']==3
  and type(m['max_additional_author_launches'])is int and m['max_additional_author_launches']==0,
  'retained_author_result_shape')
 for key in FIELDS:
  if key.endswith('_sha256'):pinned_sha(m[key])
 for key in ('attempt_id','claim_request_id','invocation','route_id','thread_id','turn_id'):token(m[key])
 require(type(m['model'])is str and 0<len(m['model'])<=256,'retained_author_model')
 d=directory(m['workspace_directory']);approved=paths(m['approved_paths'])
 require(type(m['changed_paths'])in(list,tuple)and tuple(m['changed_paths'])==tuple(sorted(set(m['changed_paths'])))
  and m['changed_paths']and set(m['changed_paths'])<=set(approved),'retained_author_changed_paths')
 if final_lease is not None:
  require(type(final_lease)is Lease and asdict(final_lease.fence)==m['fence'],'retained_author_fence')
 if previous_admission is not None:
  a=previous_admission
  require(a.workspace_directory==d and a.approved_paths==approved and a.assignment.attempts==(m['attempt_id'],)
   and asdict(a.assignment.scope)==m['fence']['scope']and asdict(a.assignment.source)==m['fence']['source'],
   'retained_author_admission')
 return m

def retained_reconstruction(material,release):
 m=validate_retained_author_result(material)
 require(type(release)is ReleaseReceipt and release.completion.accepted is False
  and asdict(release.completion.fence)==m['fence']and release.completion.receipt_sha256==digest(m),
  'retained_author_release')
 return digest({'schema':'uif.retained-author-checkpoint-reconstruction/1','retained_result_sha256':digest(m),
  'release_receipt_sha256':digest(asdict(release)),'transfer_purpose':'checkpoint-review-publish',
  'max_additional_author_launches':0})
