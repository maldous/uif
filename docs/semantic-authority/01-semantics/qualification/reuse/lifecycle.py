"""Exhaustive comparison of two readings of C39, using every declared input."""
from itertools import product
from collections import Counter
import json
c=json.load(open('../../specification/rc4.2-proposed-catalogue.json'))
out=[]
for r in c['lifecycleRules']:
    names=r['inputs']
    unknown=r['ambiguous']
    order=r['ordered']
    def match(positive):
        return next((label for guard,label in order if guard in positive),r['fallback'])
    def incompatible(yes):
        return any(a in yes and b in yes for a,b in r['incompatible'])
    def classify(pos,miss,skip=False):
        if incompatible(pos):return unknown
        labels=set()
        for sel in product((False,True),repeat=len(miss)):
            p=pos|set(k for k,t in zip(miss,sel) if t)
            if incompatible(p):
                if skip:continue
                labels.add(unknown)
            else:labels.add(match(p))
        return next(iter(labels)) if len(labels)==1 else unknown
    # Alternative closed form for the all-completions reading. Any possible
    # incompatible pair allows an unknown result. Otherwise earliest possible
    # guard must already hold, since each template uses distinct labels.
    def first(row):
        if 'B' in row.values():return unknown
        if any(row[a]!='F' and row[b]!='F' for a,b in r['incompatible']):return unknown
        for guard,label in order:
            if row[guard]=='N':return unknown
            if row[guard]=='T':return label
        return r['fallback']
    assert len(set(v for _,v in order))==len(order) and r['fallback']==unknown
    counts=Counter()
    differences=0
    witness=None
    for vals in product('FTNB',repeat=len(names)):
        row=dict(zip(names,vals))
        p={n for n in names if row[n]=='T'}
        miss=[n for n in names if row[n]=='N']
        y=unknown if 'B' in vals else classify(p,miss)
        z=unknown if 'B' in vals else classify(p,miss,True)
        assert y==first(row),(r,row,y,first(row))
        counts[y]+=1
        if y!=z:
            differences+=1
            if witness is None or z in ('compliant','passed','healthy') and witness['filtered'] not in ('compliant','passed','healthy'):
                witness=dict(inputs=row,all=y,filtered=z)
    assert all(counts[v] for _,v in order)
    out.append(dict(template=r['template'],tested=sum(counts.values()),histogram=counts,filteredDifferences=differences,witness=witness))
print(json.dumps(out,indent=2))
