"""Scoped mathematical test of prior-view separation and finite lineage.
No assertion of normative catalogue decoding or complete E67 correspondence.
"""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
    f=getattr(z,n); f.restype=r; f.argtypes=a; return f
P=C.c_void_p; S=C.c_char_p
cfg=api('Z3_mk_config',P,[])(); ctx=api('Z3_mk_context',P,[P])(cfg); api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]); version=api('Z3_get_full_version',S,[])().decode()
base='''(set-logic QF_LIA)
(declare-const rootSeq Int)
(declare-const midSeq Int)
(declare-const leafSeq Int)
(declare-const revSeq Int)
(declare-const revTime Int)
(declare-const effectAt Int)
(declare-const watermark Int)
(declare-const knownAt Int)
(declare-const validAt Int)
(declare-const start Int)
(declare-const finish Int)
(declare-const rootMember Bool)
(declare-const midMember Bool)
(declare-const leafMember Bool)
(declare-const rootScope Bool)
(declare-const midScope Bool)
(declare-const leafScope Bool)
(declare-const decisionBasis Bool)
(declare-const priorWithdrawal Bool)
(declare-const rootIssued Bool)
(declare-const midIssued Bool)
(declare-const leafIssued Bool)
(assert (and (>= rootSeq 0) (> midSeq rootSeq) (> leafSeq midSeq) (>= revSeq 0) (>= watermark 0) (< start finish)))
(assert (and (=> leafMember midMember) (=> midMember rootMember) (=> leafScope midScope) (=> midScope rootScope)))
(define-fun visibleRev () Bool (and (<= revSeq watermark) (<= revTime knownAt)))
(define-fun valid () Bool (and (<= start validAt) (< validAt finish)))
(define-fun preDecision () Bool (and decisionBasis (not priorWithdrawal)))
(define-fun withdrawn () Bool (and preDecision visibleRev (<= effectAt validAt)))
(define-fun rootUsable () Bool (and rootIssued valid (not withdrawn)))
(define-fun midUsable () Bool (and midIssued rootUsable))
(define-fun leafUsable () Bool (and leafIssued midUsable leafMember leafScope))
(define-fun selfPrior () Bool (< revSeq revSeq))
'''
queries=[
 ('nonvacuous_lineage','(and rootIssued midIssued leafIssued leafMember leafScope valid (not visibleRev) leafUsable)','sat'),
 ('root_action_attenuation','(and leafMember (not rootMember))','unsat'),
 ('root_scope_attenuation','(and leafScope (not rootScope))','unsat'),
 ('strict_ancestor_order','(<= leafSeq rootSeq)','unsat'),
 ('self_excluded_from_prior','selfPrior','unsat'),
 ('future_knowledge_excluded','(and (> revTime knownAt) withdrawn)','unsat'),
 ('future_sequence_excluded','(and (> revSeq watermark) withdrawn)','unsat'),
 ('future_effect_excluded','(and (> effectAt validAt) withdrawn)','unsat'),
 ('ancestor_withdrawal_blocks','(and withdrawn leafUsable)','unsat'),
 ('exclusive_interval_end','(and (= validAt finish) leafUsable)','unsat'),
 ('pre_effect_qualification_consistent','(and decisionBasis (not priorWithdrawal) visibleRev (<= effectAt validAt) withdrawn (not rootUsable))','sat'),
 ('post_effect_circular_interpretation','(and decisionBasis (not priorWithdrawal) visibleRev (<= effectAt validAt) (= preDecision (and decisionBasis (not withdrawn))))','unsat'),
 ('historical_cutoff_witness','(and decisionBasis (not priorWithdrawal) (> revSeq watermark) (<= revTime knownAt) (<= effectAt validAt) rootIssued valid rootUsable)','sat'),
 ('mutation_ignore_ancestor_withdrawal','(and withdrawn rootIssued midIssued leafIssued leafMember leafScope valid (not leafUsable))','sat')]
results=[]
for name,query,expected in queries:
    smt='(reset)\n'+base+'\n(assert '+query+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
    out=run(ctx,smt.encode()).decode().strip(); actual=out.splitlines()[0]
    assert actual==expected,(name,actual,out)
    results.append(dict(name=name,expected=expected,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='three linked grants, one revocation, external decision basis and prior withdrawal; proposed pre-effect semantics only',results=results),indent=2))
