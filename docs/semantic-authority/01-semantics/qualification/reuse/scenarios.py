"""Synthetic Phase 0/1 enterprise observations at 21fd6de9467c75175910588e26101cc3ee13f55c.
Discovery register SHA256 f423b783b77c5d5474fcea2c4217483a2cbd2f265920510d883c826de02b9dbe.
Only local example predicates are checked. Values and limits are fixtures, not external obligations.
"""
import json

def examples():
    rows=[]
    def add(process,condition,standards,contracts,ndr,limitation,test,base,*variants):
        cases=[]
        for expected,change in variants:
            case={**base,**change}
            observed=test(**case)
            if observed!=expected:
                raise ValueError((process,case,observed,expected))
            cases.append(dict(input=case,expected=expected,observed=observed))
        if len({json.dumps(c['observed'],sort_keys=True) for c in cases})<2:
            raise ValueError('no separation')
        rows.append(dict(id=f'SC-{len(rows)+1:02}',process=process,condition=condition,
                         standards=standards.split('|'),contracts=[f'C{i:02}' for i in contracts],
                         ndr=[f'NDR-{i:03}' for i in ndr],cases=cases,limitation=limitation,
                         status='Example checks passed. Standards and requirement links are provisional.'))
    add('Organisational establishment and restructuring',
        'A company formed at year 0 keeps its identity across a unit split at year 3. Exactly the required unit assignments must be active using half-open years.',
        'W3C ORG|ISO 37000|OWL-Time',[1,15,34,38],[1,2,3,8,111],
        'A legal merger or succession of obligations needs separate rules.',
        lambda year,org,units: org=='CoA' and sorted(u for u,lo,hi in units if lo<=year<hi)==(['Ops'] if year<3 else ['Run','Support']),
        dict(year=3,org='CoA',units=[['Ops',0,3],['Run',3,8],['Support',3,8]]),
        (True,{}),(True,dict(year=2)),(False,dict(org='Run')),(False,dict(units=[['Ops',0,4],['Run',3,8],['Support',3,8]])))
    add('Governance and delegated authority',
        'An invoice delegate can approve only for the inherited cost centre, within the delegated limit and before visible ancestor withdrawal.',
        'PROV-DM|Formal delegation models|ABAC|ISO/IEC 38500',[8,38,47],[39,43,54,103],
        'Single known chain and permitting policy. Omitted or circular issuance, rule conflicts and incomplete histories remain open.',
        lambda amount,centre,day,known,withdrawn,recorded: centre=='CC7' and 0<amount<=500 and not (withdrawn<=day and recorded<=known),
        dict(amount=500,centre='CC7',day=6,known=6,withdrawn=5,recorded=7),
        (True,{}),(False,dict(known=7)),(False,dict(amount=501)),(False,dict(centre='CC8')))
    add('Business objectives and requirements',
        'A selected objective requires a response within ten minutes for a nonempty population of observed requests.',
        'BMM|SBVR|ISO/IEC/IEEE 29148',[9,17,22],[32,35,51,99],
        'No proof that the target captures customer benefit or that observations exhaust the business population.',
        lambda minutes: 'unknown' if not minutes or None in minutes else 'met' if all(0<=i<=10 for i in minutes) else 'missed',
        dict(minutes=[7,10]),('met',{}),('missed',dict(minutes=[7,11])),('unknown',dict(minutes=[])),('unknown',dict(minutes=[7,None])))
    add('Funding allocation and financial accountability',
        'A funding code permits disjoint paid, outstanding and proposed amounts in AUD up to a 10000 AUD ceiling with financial approval.',
        'REA|ISO/IEC 15944-4|ISO 37000',[11,38,43],[89,90,91,92,101,102],
        'No exchange-rate rule, reversal handling, double-entry proof or concurrent commitment protocol.',
        lambda code,currency,paid,outstanding,proposed,approvals: code=='F1' and currency=='AUD' and 'finance' in approvals and min(paid,outstanding,proposed)>=0 and paid+outstanding+proposed<=10000,
        dict(code='F1',currency='AUD',paid=6000,outstanding=3000,proposed=1000,approvals=['finance','technical']),
        (True,{}),(False,dict(proposed=1001)),(False,dict(currency='NZD')),(False,dict(approvals=['technical'])))
    add('Resource allocation, staffing and work hours',
        'Each worker has eight available hours. Overlapping half-open bookings for the same worker are prohibited and concurrent work by different workers adds person-hours.',
        'ISO 18629-1|OWL-Time|Constraint systems',[11,15,43],[83,84,93,94,95,96],
        'No breaks, overtime policy, time-zone conversion or skill substitution.',
        lambda bookings: 'infeasible' if any(not 0<=a<b<=8 for _,a,b in bookings) or any(x==y and a<d and c<b for i,(x,a,b) in enumerate(bookings) for y,c,d in bookings[i+1:]) else sum(b-a for _,a,b in bookings),
        dict(bookings=[['A',0,4],['B',0,4]]),(8,{}),('infeasible',dict(bookings=[['A',0,4],['A',2,6]])),(8,dict(bookings=[['A',0,4],['A',4,8]])))
    add('Business capability and service delivery',
        'Payment service requires distinct capture and settlement outcomes. Duplicate capture capacity cannot replace settlement.',
        'BACM|ArchiMate|ISO/IEC 20000-1',[9,12,17],[17,18,26,62,66,67,74],
        'Functional set coverage is separate from assurance, availability and supplier compatibility.',
        lambda outcomes: sorted({'capture','settle'}-set(outcomes)),
        dict(outcomes=['capture','settle']),([],{}),(['settle'],dict(outcomes=['capture','capture'])),(['capture','settle'],dict(outcomes=[])))
    add('Engineering and technical change management',
        'A change can proceed only on the reviewed baseline, with exact candidate evidence and approval by another principal.',
        'ISO/IEC/IEEE 15288|ISO/IEC/IEEE 12207|PROV-DM',[9,10,33,42,49],[57,88,107,110],
        'No atomic publication proof. Different identities alone cannot prove independent control.',
        lambda parent,current,reviewed,candidate,author,approver: all([parent,current,reviewed,candidate,author,approver]) and parent==current and reviewed==candidate and author!=approver,
        dict(parent='v1',current='v1',reviewed='v2',candidate='v2',author='A',approver='B'),
        (True,{}),(False,dict(current='v3')),(False,dict(reviewed='v1')),(False,dict(approver='A')),(False,dict(approver=None)),(False,dict(reviewed=None,candidate=None)),(False,dict(parent=None,current=None)))
    add('Procurement and contractual obligations',
        'An order for ten units is accepted only when the full quantity is delivered by the named supplier and the competent recipient accepts it.',
        'UBL|REA|ISO/IEC/IEEE 15288',[6,9,38],[14,23,24,25,97,98],
        'No partial invoicing, legal enforceability or replacement obligations modeled.',
        lambda supplier,received,recipient: 'wrong supplier' if supplier!='S1' else 'short' if received<10 else 'pending' if recipient!='R1' else 'accepted',
        dict(supplier='S1',received=10,recipient='R1'),('accepted',{}),('short',dict(received=9)),('pending',dict(recipient=None)),('wrong supplier',dict(supplier='S2')))
    add('Risk identification and treatment',
        'A treatment must link to the identified risk. Its residual score must meet a locally selected threshold of four or escalate.',
        'ISO 31000|RAAML',[9,17,31],[35,38,100,114],
        'Threshold, scales and causal treatment effectiveness are independent business assumptions.',
        lambda link,residual: 'unassessed' if link!='R1' or residual is None else 'escalate' if residual>4 else 'within threshold',
        dict(link='R1',residual=4),('within threshold',{}),('escalate',dict(residual=5)),('unassessed',dict(residual=None)),('unassessed',dict(link='R2')))
    add('Incident and problem management',
        'After an outage the incident can be restored while a separate problem record awaits verified recurrence prevention.',
        'ISO 22320|ITIL|ISO/IEC 20000-1',[7,19,23,39],[28,80,86,87],
        'No claim of root cause completeness or guaranteed prevention.',
        lambda capacity,fixes: ['restored' if capacity>=90 else 'degraded','resolved' if 'verified' in fixes else 'open'],
        dict(capacity=90,fixes=['installed']),(['restored','open'],{}),(['degraded','open'],dict(capacity=89)),(['restored','resolved'],dict(fixes=['verified'])))
    add('Business continuity and disaster recovery',
        'Within four elapsed hours of disruption both service and supplier must deliver at least 80 percent capacity. Exercise evidence is separately labelled.',
        'ISO 22301|ISO/TS 22317|ISO/IEC 27031|ISO 22398|OWL-Time',[9,15,43],[18,19,26,84,87],
        'No sustained-capacity guarantee, data-loss target or enterprise continuity conclusion.',
        lambda outage,recovered,service,supplier,exercise: 'simulation' if exercise else 'met' if 0<=recovered-outage<=4 and min(service,supplier)>=80 else 'missed',
        dict(outage=8,recovered=12,service=80,supplier=90,exercise=False),('met',{}),('missed',dict(recovered=13)),('missed',dict(supplier=79)),('simulation',dict(exercise=True)))
    add('Operational handover and succession',
        'At the transfer instant exactly one active custodian must match the recipient acknowledging the transferred evidence revision.',
        'PROV-DM|ISO 15489-1|W3C ORG',[15,38,49],[52,53,54,110,111],
        'Custody does not automatically transfer authority or certify the full evidence chain.',
        lambda ends,starts,ack,revision: (['A'] if ends>10 else [])+(['B'] if starts<=10 else [])==[ack] and ack=='B' and revision=='E2',
        dict(ends=10,starts=10,ack='B',revision='E2'),(True,{}),(False,dict(ends=11)),(False,dict(starts=11)),(False,dict(revision='E1')))
    add('Independent assurance and audit',
        'An audit compares observations to two independently selected mandatory controls and requires distinct submitter and auditor with no conflicting results.',
        'ISO 19011|ISO/IEC/IEEE 15026-2|SACM',[9,17,22,25],[106,107,108,109],
        'No warrant proof, trust-chain verification or real-world assurance of independence.',
        lambda actor,auditor,results: all([actor,auditor]) and actor!=auditor and set(results)=={'C1','C2'} and all(set(x)=={'pass'} for x in results.values()),
        dict(actor='A',auditor='B',results={'C1':['pass'],'C2':['pass']}),(True,{}),(False,dict(auditor='A')),(False,dict(auditor=None)),(False,dict(results={'C1':['pass']})),(False,dict(results={'C1':['pass'],'C2':['pass','fail']})))
    add('Regulatory obligations and compliance',
        'A fictional reporting obligation applies to a selected scope from day 5. Filing is due within two days and unknown scope remains unresolved.',
        'ISO 37301|LegalRuleML|DMN',[9,15,17,38],[22,40,49,105,114],
        'The fictional rule supplies no legal interpretation or real compliance determination.',
        lambda scope,event,filed: 'outside' if event<5 or scope=='B' else 'unknown' if scope!='A' else 'timely' if 0<=filed-event<=2 else 'late',
        dict(scope='A',event=5,filed=7),('timely',{}),('late',dict(filed=8)),('outside',dict(event=4)),('unknown',dict(scope=None)),('unknown',dict(scope='C')))
    add('Evidence retention and disclosure',
        'Before day 30 or during a hold retain a record. Only the auditor may see its contents. Two fixed comparison slots each model one possible world. Their hidden values must yield identical public views.',
        'ISO 15489-1|ODRL|PROV-DM|Hyperproperties',[14,27,51],[110,112,122,123,128],
        'Pairwise value check only. Existence, timing, correlations and repeated queries remain open.',
        lambda day,hold,role,values: ['retain' if day<30 or hold else 'eligible for review',[x if role=='auditor' else None for x in values]],
        dict(day=30,hold=True,role='public',values=['A','B']),(['retain',[None,None]],{}),(['retain',['A','B']],dict(role='auditor')),(['eligible for review',[None,None]],dict(hold=False)))
    add('Revocation, exception, cancellation and recovery',
        'Effective cancellation blocks a work order even after the replacement expires. A temporary exception remains distinct from satisfaction. Recovery needs fresh authority.',
        'Event calculus|Formal delegation models|SCXML state machines',[9,24,38,50],[41,55,79,87,111,114],
        'One known effective cancellation. Recovery precedence and an old order staying cancelled are local business choices.',
        lambda day,exception_end,cancelled_at,replacement_end,new_grant: ('new recovery order' if new_grant else ('cancelled' if day<replacement_end else 'still cancelled')) if day>=cancelled_at else 'exception' if day<exception_end else 'unsatisfied',
        dict(day=9,exception_end=7,cancelled_at=5,replacement_end=8,new_grant=False),('still cancelled',{}),('cancelled',dict(day=5)),('new recovery order',dict(new_grant=True)),('exception',dict(day=4)),('unsatisfied',dict(day=4,exception_end=3)))
    add('Conflicting, ambiguous, incomplete and evolving requirements',
        'A target is selected from versions effective and known by the chosen dates. The new version explicitly replaces v1. Multiple distinct current limits conflict and an absent unit stays ambiguous.',
        'ISO/IEC/IEEE 29148|ReqIF|Dunn–Belnap FOUR',[18,31,38,50],[32,41,44,64,117],
        'No general priority, textual interpretation or arbitrary revision graph proof.',
        lambda valid,known,unit,new: 'ambiguous' if unit is None else '10 min' if valid<5 or known<8 else 'missing' if not new else 'conflict' if len(set(new))>1 else str(new[0])+' '+unit,
        dict(valid=6,known=8,unit='min',new=[5]),('5 min',{}),('10 min',dict(known=7)),('missing',dict(new=[])),('conflict',dict(new=[5,7])),('ambiguous',dict(unit=None)))
    return rows

if __name__=='__main__':
    print(json.dumps(examples(),indent=2,ensure_ascii=False))
