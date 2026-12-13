"""Independent finite comparison for UIF.Integration. Optional argument is Integration.lean.
One claim, two relationship IDs, two artifact references. Each relationship is
absent or has an arbitrary nonempty source subset and either polarity. A 4-bit
qualification relation depends on ID and artifact. Grant, completeness and all
16 presence patterns of four policy clause decisions vary independently.
The competing interpretations apply identically to both edge signs.
"""
from itertools import product
from collections import Counter
from pathlib import Path
import json,sys,hashlib
PIN='7803816672eab989edc85984047b41d6cc2ec140288c3017c393f3834de842ca'
if len(sys.argv)>1 and hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest()!=PIN:
    raise ValueError('Integration.lean changed')
edges=[None]+list(product((1,2,3),(0,1)))
count=Counter()
witnesses={}
for g in product(edges,repeat=2):
    targets={(i,e[1]) for i,e in enumerate(g) if e}
    refs={(i,a) for i,e in enumerate(g) if e for a in (0,1) if e[0]&(1<<a)}
    for w in range(16):
        def qualified(i,a):
            return bool(w&(1<<(2*i+a)))
        direct={e[1] for i,e in enumerate(g) if e and any(qualified(i,a) and e[0]&(1<<a) for a in (0,1))}
        strong={e[1] for i,e in enumerate(g) if e and all(qualified(i,a) for a in (0,1) if e[0]&(1<<a))}
        byjoin={sign for i,sign in targets for j,a in refs if i==j and qualified(i,a)}
        # An anti-join against missing qualifications removes entire edges.
        veto={j for j,a in refs if not qualified(j,a)}
        fulljoin={sign for i,sign in targets if i not in veto and any(j==i for j,_ in refs)}
        if byjoin!=direct or fulljoin!=strong:raise ValueError('signed link mismatch')
        if g==((3,0),None) and w==2:
            if direct!={0} or strong:raise ValueError('evidenceSeparation')
            count['separation_witness']+=1
        for grant,complete in product((0,1),repeat=2):
            for policy in range(16):
                # 1 permit, 2 deny, 4 indeterminate, 8 not applicable
                unanimous=(policy&7)==1
                combined=bool(policy&1) and not (policy&6)
                src=bool(grant and complete and unanimous and direct=={0})
                target=bool(grant and complete and combined and 0 in byjoin and 1 not in byjoin)
                other=bool(grant and complete and unanimous and strong=={0})
                strict=bool(grant and complete and combined and 0 in fulljoin and 1 not in fulljoin)
                if src!=target:raise ValueError('eligible')
                if other!=strict:raise ValueError('strictEligible')
                count['combinations']+=1
                count['any_permits']+=src
                count['every_permits']+=other
                if src!=other:
                    key='any_not_every' if src else 'every_not_any'
                    count[key]+=1
                    witnesses.setdefault(key,dict(edges=g,qualification=w,policy=policy,grant=grant,complete=complete))
if count!=dict(combinations=50176,any_not_every=120,every_not_any=40,any_permits=490,every_permits=410,separation_witness=1):
    raise ValueError(count)
print(json.dumps(dict(lean_sha256=PIN,results=count,witnesses=witnesses,
    semantics='Each edge is [source bitmask, counter flag] or null. Qualified(i,a) uses bit 2*i+a. Policy bits 0..3 are permit, deny, indeterminate, not applicable.',
    decision_translation_mismatches=dict(eligible=0,strictEligible=0),
    limitation='Bounded crosscheck on common supplied inputs. No determination of which evidence rule governs.'),sort_keys=True,indent=2))
