"""Business hypotheses for proof review. Association is not entailment."""
import json,re,hashlib,sys,gzip
from pathlib import Path
if not __debug__: raise ValueError('run with assertions')
d=Path(sys.argv[1])
data=json.loads((d/'lean.json').read_text())
parents={r['id']:r for r in json.load(open('parents.json'))}
# Explicit review groups. The exact proposition is in the source, never reconstructed from a title.
groups=[
('SEM-001', 'C01 C34','Foundation FoundationReview SemanticCorrespondence E67Correspondence'),
('SEM-002','C03 C05 C20 C21 C28 C32 C41','FeatureContracts RecursiveValueMeaning E67TypedScalar E67ScalarStatusCorrespondence E67DomainTags E67DomainExpression E67RecursiveDomain E67ScalarClosure E67Enumeration Bounds'),
('SEM-003','C06 C20 C21','E67RelationPopulation OrganisationalRelations OrganisationalRelationBridge OrganisationalBridgeWitness Participants Correlation Nary'),
('SEM-004','C06 C30','E67PropositionDenotation'),
('SEM-005','C18 C31 C48','ValueInference Four'),
('SEM-007','C29 C30 C31 C35 C43','E67BooleanLowering E67NamedParameters E67NamedLowering E67BindingProjection E67AffineArithmetic E67ExactArithmetic'),
('SEM-008','C18 C40 C48','GroundRuleDenotation SupportFixedPoint'),
('SEM-009','C22 C30 C31 C40','E67QuantifierPopulation E67FiniteQuantifiers E67RangeSelection E67RangeRepresentation'),
('SEM-010','C20 C34 C38 C44','E67ReferenceDenotation E67TemporalLineage'),
('MUT-003','C02 C13 C38','Governance GovernanceReview E67RootEvidence E67RootBinding'),
('MUT-004','C20 C33 C42 C48','Reduction'),
('OPS-007','C08 C38 C47','E67Policy E67PolicyBinding E67PolicyPopulation E67RevocationFold Business'),
('GOV-001','C09 C17 C25','RequirementWarrants LogicalWarrant GovernanceMappings'),
('GOV-004','C09 C18 C24 C38 C50','DeterminationSelection DeterminationFieldPopulation E67FieldDetermination E67DeterminationWitness Integration'),
('DEL-003','C14 C27 C51','DisclosureDenotation DisclosureInformation QualifiedValueProjection'),
('WR-006','C11 C16 C21','E67CapabilityDenotation OrganisationalCoverage')]
links={n:(req,cs.split()) for req,cs,names in groups for n in names.split()}
assert set(links)=={x['module'] for x in data['modules']}-{'Smoke'}
out=[]
for module in data['modules']:
 name=module['module']
 if name=='Smoke':continue
 f=next(p for p in (Path(folder)/(name+'.lean') for folder in ['.','../lean','../../../00-program/lean']) if p.exists())
 body=f.read_text()
 for theorem,axioms in module['audits']:
  sym=theorem.split('.')[-1]
  decl=re.search(r'^(?:private )?(?:theorem|lemma)\s+'+re.escape(sym)+r'(?=[\s(:])',body,re.M)
  assert decl,(sym,name)
  requirement,cs=links[name]
  if name=='Reduction' and sym in ['dependencyRecovery','polarityInsufficient']:requirement,cs='SEM-008',['C48']
  if name=='Reduction' and sym in ['twoCycle','atomic']:requirement,cs='MUT-002',['C20','C33']
  entry=parents[requirement]
  out.append(dict(id=theorem,module=name,group=module['group'],file=str(f),line=body[:decl.start()].count('\n')+1,sourceSHA256=module['sha256'],axioms=axioms,requirementCandidate=requirement,contractCandidates=cs,process=entry['process'],objective=entry['objective'],sources=entry['sources'],scope='Exact Lean proposition at source pointer only. Module context is a candidate business association. Independently prove premise applicability and parent implication.',acceptance='Unresolved'))
assert len({v['id'] for v in out})==len(out)==670
(d/'proof-business.json.gz').write_bytes(gzip.compress((json.dumps(out,ensure_ascii=False,sort_keys=True)+'\n').encode(),mtime=0))
