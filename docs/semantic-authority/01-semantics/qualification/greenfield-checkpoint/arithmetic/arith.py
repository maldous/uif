#!/usr/bin/env python3
"""Greenfield detached RC4.2 arithmetic/comparison semantic slice; not a wire schema."""
import hashlib, itertools, json, math, operator, re, subprocess, sys
from fractions import Fraction as F
from pathlib import Path

PIN="21fd6de9467c75175910588e26101cc3ee13f55c"
PATH="docs/semantic-authority/01-semantics/specification/rc4.2-proposed-catalogue.json"
BLOB="5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0"
SHA="3c8144460b1c25ca09c83be0b297163541d54be4bb0c718f51184ea3ce70a41c"
CMPS=("eq","neq","lt","le","gt","ge")
ARITH=("add","sub","mul","div")
OPS=CMPS+ARITH
SCOPED_SORTS=("integer","decimal","quantity","boolean","logicalSupport","text")
def req(c, msg):
    if not c: raise ValueError(msg)
def canonical(x):
    return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
def unique_object(xs):
    d=dict(xs)
    req(len(d)==len(xs),"duplicate JSON property")
    return d
def sha(x): return hashlib.sha256(x).hexdigest()
def extract(repo):
    raw=subprocess.check_output(["git","-C",str(repo),"show",PIN+":"+PATH])
    oid=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    req(oid==BLOB and sha(raw)==SHA,"wrong pinned catalogue")
    cat=json.loads(raw,object_pairs_hook=unique_object)
    def rows(table, f):
        return [{"path":f"/{table}/{i}","rowSha256":sha(canonical(x)),"row":x}
                for i,x in enumerate(cat[table]) if f(x)]
    def keyed(items,key):
        out={key(x["row"]):x for x in items}
        req(len(items)==len(out),"duplicate selected catalogue key")
        return out
    sigs=keyed(rows("operatorSignatures",lambda x:True),lambda x:x["code"])
    enum=keyed(rows("enumerations",lambda x:x["name"] in
         ("OperatorCode","ValueStatus","RoundingMode","QuantityKind","ValueSort","ExpressionNodeKind","ReferenceMode","TextEquality")),
         lambda x:(x["name"],x["value"]))
    req(len(sigs)==35 and set(sigs)=={x for (n,x) in enum if n=="OperatorCode"},"operator register mismatch")
    req(all(sigs[o]["row"]["result"]=="Boolean" for o in CMPS),"comparison signature mismatch")
    req(all(o in sigs for o in OPS),"arithmetic signature missing")
    expected_struct_names={"Value","Expression","Quantity","Rational","DimensionVector","DimensionPower","InterpretationProfile",
                 "MetaInterpretation","TypedReference","LogicalSupport","LanguageProfile","EvaluationFrame","Integer","Decimal","Boolean","Text"}
    structures=keyed(rows("structures",lambda x:x["name"] in expected_struct_names),lambda x:x["name"])
    req(set(structures)==expected_struct_names,("missing structured carrier",expected_struct_names-set(structures)))
    fs=keyed(rows("fields",lambda x:x["record"] in ("Unit","ValueDomain")),lambda x:(x["record"],x["field"]))
    def shapes(rec, expected, key="multiplicity"):
        fields = ((i["field"],i) for i in structures[rec]["row"]["components"]) if rec in structures else ((f,i["row"]) for (r,f),i in fs.items() if r==rec)
        fields=dict(fields)
        req(all(f in fields and fields[f]["target"]==t and fields[f][key]==b for f,t,b in expected),
            ("changed carrier fields",rec))
    shapes("Unit",[("dimension","Identifier","1"),("dimensionVector","DimensionVector","1"),("basis","Identifier","1"),
                    ("scale","Rational","1"),("offset","Rational","1")],"forward")
    shapes("ValueDomain",[("sort","ValueSort","1"),("predicate","Expression","1")],"forward")
    shapes("Quantity",[("unit","Unit","1"),("amount","Decimal","1"),("kind","QuantityKind","1")])
    shapes("Rational",[("denominator","Integer","1"),("numerator","Integer","1")])
    shapes("Value",[("domain","ValueDomain","1"),("status","ValueStatus","1")])
    shapes("DimensionVector",[("powers","DimensionPower","0..*")])
    shapes("DimensionPower",[("base","Identifier","1"),("exponent","Integer","1")])
    req(set(m for (n,m) in enum if n=="RoundingMode")=={"exact","towardZero","floor","ceiling","halfEven"},"rounding edition")
    req(set(m for (n,m) in enum if n=="QuantityKind")=={"absolute","difference"},"quantity kind edition")
    req(set(m for (n,m) in enum if n=="ValueStatus")=={"known","unknown","absent","withheld","invalid","notApplicable"},"status edition")
    req(set(SCOPED_SORTS)<={m for (n,m) in enum if n=="ValueSort"},"numeric sort edition")
    cs={"C03","C27","C28","C29","C30","C31","C34","C35","C43"}
    contracts=keyed(rows("contracts",lambda x:x["id"] in cs),lambda x:x["id"])
    req(set(contracts)==cs,"contracts missing")
    return dict(candidate=cat["source"]["revision"],commit=PIN,blob=BLOB,rawSha256=SHA,
                scope="Exact catalogue-structured arithmetic and comparisons; exact revision fixture IDs and qualified interpretation supplied externally",
                totalOperators=len(sigs), scopedOperators={o:sigs[o] for o in OPS},
                structures=list(structures.values()),fields=list(fs.values()),enumRows=list(enum.values()),
                contracts=list(contracts.values()))

NS="urn:detached:uif:rc42:arith"
def key(kind,lid,rid="r1",namespace=NS):
    return dict(mode="exactRevision",namespace=namespace,kind=kind,logicalId=lid,revisionId=rid)
def ref(r,k):
    req(type(r) is dict and set(r)=={"mode","namespace","kind","logicalId","revisionId"} and r["mode"]=="exactRevision",
        "not an exact typed reference")
    t=tuple(r[f] for f in ("namespace","kind","logicalId","revisionId"))
    req(all(type(x) is str and x for x in t) and t[1]==k,"exact reference kind")
    return t
def make_known(d,p): return dict(domain=d,status="known",payload=p)
def make_status(d,s): return dict(domain=d,status=s)
def rat(x): return {"numerator":x.numerator,"denominator":x.denominator}
def parse_rat(x):
    req(type(x) is dict and set(x)=={"numerator","denominator"} and
        all(type(v) is int for v in x.values()) and x["denominator"]>0,"invalid Rational carrier")
    n,d=x["numerator"],x["denominator"]
    req(math.gcd(n,d)==1,"Rational not reduced")
    return F(n,d)
def vec(data):
    req(type(data) is dict and set(data)=={"powers"} and type(data["powers"]) is list,"invalid DimensionVector")
    out={}
    for v in data["powers"]:
        req(type(v) is dict and set(v)=={"base","exponent"},"invalid DimensionPower")
        b,e=v["base"],v["exponent"]
        req(b in ("L","T","Theta") and type(e) is int and e!=0 and b not in out,"bad or duplicate base exponent")
        out[b]=e
    return tuple(sorted(out.items()))
def as_vec(x): return {"powers":[dict(base=b,exponent=n) for b,n in x]}
def dim_combine(a,b,sgn):
    a,b=dict(a),dict(b)
    out=((k,a.get(k,0)+sgn*b.get(k,0)) for k in a.keys()|b.keys())
    return tuple(sorted((k,v) for k,v in out if v))
ROUND=("exact","towardZero","floor","ceiling","halfEven")
STATUSES=("known","unknown","absent","withheld","invalid","notApplicable")
def decimal(x):
    req(type(x) is str and re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?",x) is not None,"not an exact fixture Decimal")
    return F(x)
def render(x,places):
    v=x*10**places
    req(v.denominator==1,"not on output grid")
    m=abs(v.numerator);i,j=divmod(m,10**places)
    tail=("."+str(j).zfill(places).rstrip("0")) if j else ""
    return ("-" if v.numerator<0 else "")+str(i)+tail
def round_int(x,mode):
    q,r=divmod(x.numerator,x.denominator)
    if not r: return q
    if mode=="exact": raise ValueError("nonrepresentable exact result")
    if mode=="floor": return q
    if mode=="ceiling": return q+1
    if mode=="towardZero": return q+(x<0)
    req(mode=="halfEven","undeclared rounding")
    return q+(2*r>x.denominator or (2*r==x.denominator and q%2==1))
def quantize(x,places,mode):
    return F(round_int(x*10**places,mode),10**places)

class Fixture:
    """Finite profile identities are independent, declared test data, not catalogue records."""
    def __init__(self,mode):
        req(mode in ROUND,"unknown fixture profile")
        self.mode=mode
        # Profile-defined finite decimal bound: at most 2 decimal places, not universal significant-digit policy.
        self.places=2
        self.bounds=(-100,100)
        selection=dict(rounding=mode,decimalPlaces=2,integerMin=-100,integerMax=100,
                       quantityMin=-1000,quantityMax=1000,textEquality="exact Unicode scalars")
        self.lang=dict(id="arith-slice",edition=mode+"-5536de6d",
                       contractDigest=dict(algorithm="sha256",bytes=list(bytes.fromhex(sha(canonical([SHA,selection]))))))
        self.units={}
        self.dom={}
        self.routes={}
        self.dims = {
          "length": (("L",1),),"other-length": (("L",1),),"time": (("T",1),),
          "temp": (("Theta",1),),"area": (("L",2),),"speed": (("L",1),("T",-1)),
          "ratio":(),
        }
        self.dimension_basis={"length":"SI-L","other-length":"Other-L","time":"SI-T",
                              "temp":"SI-temperature","area":"SI-L2","speed":"SI-L/T","ratio":"One"}
        self.affine_dimensions={"temp"}
        def u(n,s,d,scale,offset=0,rid="r1"):
            k=key("Unit",n,rid=rid)
            r=dict(symbol=s,dimension=d,scale=rat(F(scale)),offset=rat(F(offset)),
                   basis=self.dimension_basis[d],dimensionVector=as_vec(self.dims[d]))
            self.units[ref(k,"Unit")]=r
            return k
        self.m=u("metre","m","length",1)
        self.cm=u("centimetre","cm","length",F(1,100))
        self.thirdm=u("thirdMetre","⅓m","length",F(1,3))
        self.alt_m=u("other-metre","m","other-length",1)
        self.seconds=u("second","s","time",1)
        self.C=u("celsius","°C","temp",1,F("273.15"))
        self.F=u("fahrenheit","°F","temp",F(5,9),F("273.15")-F(160,9))
        self.K=u("kelvin","K","temp",1)
        self.area=u("squareMetre","m²","area",1)
        self.speed=u("metrePerSecond","m/s","speed",1)
        self.ratio=u("ratio","1","ratio",1)
        def d(n,s,**kw):
            k=key("ValueDomain",mode+"/"+n)
            self.dom[ref(k,"ValueDomain")]=dict(sort=s,**kw)
            return k
        self.I=d("I","integer")
        self.I_other=d("I2","integer")
        self.D=d("D","decimal")
        self.B=d("B","boolean")
        self.S=d("S","logicalSupport")
        self.Text=d("Text","text")
        def qd(n,units,res,dim,kinds=("difference",)):
            return d(n,"quantity",units=units,resultUnit=res,dimension=dim,kinds=kinds)
        self.L=qd("length",[self.m,self.cm,self.thirdm],self.m,"length")
        self.Lalt=qd("altlength",[self.alt_m],self.alt_m,"other-length")
        self.T=qd("time",[self.seconds],self.seconds,"time")
        self.A=qd("area",[self.area],self.area,"area")
        self.V=qd("speed",[self.speed],self.speed,"speed")
        self.Q=qd("ratio",[self.ratio],self.ratio,"ratio")
        self.Temp=qd("temperature",[self.C,self.F,self.K],self.C,"temp",("absolute","difference"))
        def route(op,a,b,e):
            k=tuple([op]+[ref(x,"ValueDomain") for x in (a,b,e)])
            req(k not in self.routes,"ambiguous exact typed signature")
            self.routes[k]=self.domain(e).get("resultUnit")
        for op in CMPS:
            for arg in (self.I,self.I_other,self.D,self.L,self.Lalt,self.T,self.A,self.V,self.Q,self.Temp)+((self.B,self.S,self.Text) if op in ("eq","neq") else ()):
                route(op,arg,arg,self.B)
        for op in ("add","sub"):
            for arg in (self.I,self.D,self.L,self.Lalt,self.T,self.A,self.V,self.Q,self.Temp):
                route(op,arg,arg,arg)
        for op in ("mul","div"):
            for left,right,out in ((self.I,self.I,self.I),(self.I,self.I,self.D),(self.I,self.D,self.D),
                                   (self.D,self.I,self.D),(self.D,self.D,self.D)):
                route(op,left,right,out)
        route("mul",self.L,self.L,self.A)
        route("div",self.L,self.T,self.V)
        route("div",self.L,self.L,self.Q)
        # These are independent declared *canonical basis* compositions for this test profile.
        # Equal dimension vectors do not grant cross-basis conversion.
        self.compose_basis={("mul","SI-L","SI-L","SI-L2"),("div","SI-L","SI-T","SI-L/T"),("div","SI-L","SI-L","One")}
    def domain(self,k):
        n=ref(k,"ValueDomain");req(n in self.dom,"unresolved exact ValueDomain")
        return self.dom[n]
    def unit(self,k):
        n=ref(k,"Unit");req(n in self.units,"unresolved exact Unit revision")
        u=self.units[n];d=u["dimension"]
        req(d in self.dims and vec(u["dimensionVector"])==self.dims[d] and u["basis"]==self.dimension_basis[d],
            "Unit.dimension does not resolve declared vector and basis")
        req(parse_rat(u["scale"])>0,"non-positive unit scale")
        req(d in self.affine_dimensions or not parse_rat(u["offset"]),"unexpected offset outside affine registry")
        return u
    def q(self,d,p,u,kind="difference"):
        return make_known(d,{"amount":p,"unit":u,"kind":kind})
    def qbounds(self,sort): return (-1000,1000) if sort=="quantity" else self.bounds
    def value(self,v):
        req(type(v) is dict and {"domain","status"}<=set(v),"not Value")
        d=self.domain(v["domain"]);s=v["status"]
        req(s in STATUSES and set(v)==({"domain","status","payload"} if s=="known" else {"domain","status"}),"status and payload disagreed")
        if s!="known": return v
        x=v["payload"];kind=d["sort"]
        if kind=="integer":
            req(type(x) is int and self.bounds[0]<=x<=self.bounds[1],"invalid or out-of-bounds Integer")
        elif kind in ("decimal","quantity"):
            if kind=="quantity":
                req(type(x) is dict and set(x)=={"amount","unit","kind"} and x["kind"] in d["kinds"],"invalid Quantity")
                u=self.unit(x["unit"])
                req(x["unit"] in d["units"] and u["dimension"]==d["dimension"],"unit outside exact domain")
                x=x["amount"]
            f=decimal(x)
            req((f*10**self.places).denominator==1 and self.qbounds(kind)[0]<=f<=self.qbounds(kind)[1],"outside profile decimal grid or bound")
        elif kind=="boolean": req(type(x) is bool,"not Boolean")
        elif kind=="logicalSupport":
            req(type(x) is dict and set(x)=={"positive","negative"} and all(type(w) is bool for w in x.values()),"not LogicalSupport")
        elif kind=="text":
            req(type(x) is str and all(not 0xd800<=ord(ch)<=0xdfff for ch in x),"not Unicode-scalar Text")
        else: raise ValueError("uninterpreted sort")
        return v
    def lit(self,v):return dict(kind="literal",resultDomain=v["domain"],literal=v,language=self.lang)
    def app(self,op,d,a,b):
        return dict(kind="apply",resultDomain=d,operator=op,operands=[self.lit(a),self.lit(b)],language=self.lang)
    def check(self,ast):
        req(type(ast) is dict and ast.get("language")==self.lang,"wrong exact LanguageProfile")
        d=ast["resultDomain"];self.domain(d)
        k=ast.get("kind")
        if k=="literal":
            req(set(ast)=={"kind","resultDomain","literal","language"} and self.value(ast["literal"])["domain"]==d,"literal shape/exact domain")
        else:
            req(k=="apply" and set(ast)=={"kind","resultDomain","operator","operands","language"} and
                type(ast["operands"]) is list and len(ast["operands"])==2,"binary apply shape")
            a,b=(self.check(v) for v in ast["operands"])
            rt=(ast["operator"],ref(a,"ValueDomain"),ref(b,"ValueDomain"),ref(d,"ValueDomain"))
            req(rt in self.routes,"no exact operand/result signature")
        return d
    def evaluate(self,ast):
        self.check(ast)
        def run(a):
            if a["kind"]=="literal":return a["literal"]
            x,y=(run(e) for e in a["operands"]); d=a["resultDomain"]; op=a["operator"]
            st={x["status"],y["status"]}
            for status,guard in (("invalid","invalid" in st),("withheld","withheld" in st),("unknown",bool(st-{"known"}))):
                if guard:return make_status(d,status)
            try: return self.result(op,d,x,y)
            except ValueError: return make_status(d,"invalid")
        return self.value(run(ast))
    def canonical_q(self,q):
        u=self.unit(q["unit"]);amount=decimal(q["amount"]);kind=q["kind"]
        return kind,u,amount*parse_rat(u["scale"])+(parse_rat(u["offset"]) if kind=="absolute" else 0)
    def write_value(self,d,n,unit=None,kind=None):
        if unit is not None:
            u=self.unit(unit)
            req(kind in self.domain(d)["kinds"],"result kind outside exact declared ValueDomain")
            n=(n-(parse_rat(u["offset"]) if kind=="absolute" else 0))/parse_rat(u["scale"])
        places=0 if self.domain(d)["sort"]=="integer" else self.places
        y=quantize(n,places,self.mode)
        req(self.qbounds(self.domain(d)["sort"])[0]<=y<=self.qbounds(self.domain(d)["sort"])[1],"result exceeds declared bound")
        if unit is not None: return self.q(d,render(y,places),unit,kind)
        return make_known(d, y.numerator if places==0 else render(y,places))
    def result(self,op,d,a,b):
        sa,sb=(self.domain(x["domain"])["sort"] for x in (a,b))
        x,y=a["payload"],b["payload"]
        if op in CMPS:
            if sa=="quantity":
                ka,ua,x=self.canonical_q(x);kb,ub,y=self.canonical_q(y)
                req(vec(ua["dimensionVector"])==vec(ub["dimensionVector"]) and ua["basis"]==ub["basis"],"incompatible quantity basis")
                if ka!=kb:
                    req(op in ("eq","neq"),"no cross-kind quantity order")
                    return make_known(d,op=="neq")
            elif sa=="decimal": x,y=decimal(x),decimal(y)
            f=dict(eq=operator.eq,neq=operator.ne,lt=operator.lt,le=operator.le,gt=operator.gt,ge=operator.ge)[op]
            return make_known(d,f(x,y))
        if sa!="quantity" and sb!="quantity":
            a,b=(F(z) if s=="integer" else decimal(z) for z,s in ((x,sa),(y,sb)))
            if op=="div": req(b!=0,"division by zero")
            f=dict(add=operator.add,sub=operator.sub,mul=operator.mul,div=operator.truediv)[op]
            return self.write_value(d,f(a,b))
        ka,ua,av=self.canonical_q(x); kb,ub,bv=self.canonical_q(y)
        out_r=self.routes[(op,ref(a["domain"],"ValueDomain"),ref(b["domain"],"ValueDomain"),ref(d,"ValueDomain"))]
        req(out_r is not None,"no explicit result unit")
        out=self.unit(out_r)
        v1,v2,v3=(vec(u["dimensionVector"]) for u in (ua,ub,out))
        a1,a2,a3=(u["basis"] for u in (ua,ub,out))
        if op in ("add","sub"):
            req(v1==v2==v3 and a1==a2==a3,"sum/difference basis mismatch")
            if ka==kb=="absolute":
                req(op=="sub","no licensed point+point operation in affine slice")
                out_k="difference"
            elif ka=="difference" and kb=="absolute":
                req(op=="add","no licensed difference - point operation")
                out_k="absolute"
            else: out_k=ka
            return self.write_value(d,av+bv if op=="add" else av-bv,out_r,out_k)
        req(ka==kb=="difference","no affine origin multiplication")
        req(v3==dim_combine(v1,v2,1 if op=="mul" else -1) and (op,a1,a2,a3) in self.compose_basis,
            "wrong or unqualified result dimension/basis")
        if op=="div":req(bv!=0,"division by zero (quantity)")
        return self.write_value(d,av*bv if op=="mul" else av/bv,out_r,"difference")

def run_suite(manifest):
    results={}
    summary={}
    def record(n,v,family):
        req(n not in results,"duplicate result")
        results[n]=v
        summary[family]=summary.get(family,0)+1
    def evalExpect(f,n,op,d,a,b,expected,family="targeted"):
        actual=f.evaluate(f.app(op,d,a,b));req(actual==expected,(n,actual,expected))
        record(n,actual,family)
    def bad(f,n,ast):
        try:f.evaluate(ast)
        except ValueError as e:record(n,dict(rejected=str(e)),"rejected_before_evaluation")
        else:raise ValueError("expected rejection: "+n)
    def dollar(x):
        if x.denominator==1:return str(x.numerator)
        whole,rem=divmod(abs(x.numerator)*100//x.denominator,100)
        return ("-" if x<0 else "")+str(whole)+"."+str(rem).zfill(2).rstrip("0")
    def oracle(x,k,mode):
        # Independent exact-oracle control: Fraction protocol floor/ceiling/trunc/round,
        # not implementation divmod and inverse rendering.
        w=x*k
        if mode=="exact":
            if w.denominator!=1:return None
            y=w.numerator
        else:y=dict(towardZero=math.trunc,floor=math.floor,ceiling=math.ceil,halfEven=round)[mode](w)
        return F(y,k) if -100*k<=y<=100*k else None
    theo=dict(eq=operator.eq,neq=operator.ne,lt=operator.lt,le=operator.le,gt=operator.gt,ge=operator.ge,
              add=operator.add,sub=operator.sub,mul=operator.mul,div=operator.truediv)
    for mode in ROUND:
        f=Fixture(mode)
        for dom,grid,nums in ((f.I,1,[-100,-8,-3,-1,0,1,2,7,100]),(f.D,100,["-99.99","-2.50","-1.25","0","+0.10","0.2","0.25","1.15","99.99"])):
            for l,r in itertools.product(nums,repeat=2):
                for o in OPS:
                    a,b=F(l),F(r); output=f.B if o in CMPS else dom
                    if o=="div" and b==0:e=make_status(output,"invalid")
                    else:
                        val=theo[o](a,b)
                        if o in CMPS:e=make_known(output,val)
                        else:
                            y=oracle(val,grid,mode)
                            e=make_status(output,"invalid") if y is None else make_known(output,y.numerator if grid==1 else dollar(y))
                    evalExpect(f,f"{mode}.{grid}.{l}.{o}.{r}",o,output,make_known(dom,l),make_known(dom,r),e,"numeric_exact_oracle")
        # Status lattice checked independently on every supported code; no per-op premature Boolean.
        for l,r in itertools.product(STATUSES,repeat=2):
            for op in OPS:
                out=f.B if op in CMPS else f.D
                s=("invalid" if "invalid" in (l,r) else "withheld" if "withheld" in (l,r) else
                   "unknown" if l!="known" or r!="known" else "known")
                a,b=(make_known(f.D,x) if t=="known" else make_status(f.D,t) for x,t in (("6",l),("3",r)))
                expect=make_status(out,s) if s!="known" else make_known(out,theo[op](6,3) if op in CMPS else dict(add="9",sub="3",mul="18",div="2")[op])
                evalExpect(f,f"{mode}.{op}.status.{l}.{r}",op,out,a,b,expect,"strict_status_matrix")
    f=Fixture("halfEven")
    def q(d,p,u,k="difference"):return f.q(d,p,u,k)
    K=make_known
    invalid=lambda d:make_status(d,"invalid")
    ca=q(f.Temp,"0",f.C,"absolute"); fa=q(f.Temp,"32",f.F,"absolute")
    abst=q(f.Temp,"33",f.F,"absolute"); oneF=q(f.Temp,"1",f.F); oneC=q(f.Temp,"1",f.C)
    for op,expected in (("eq",True),("neq",False),("lt",False),("le",True),("gt",False),("ge",True)):
        evalExpect(f,"affine_equal."+op,op,f.B,ca,fa,K(f.B,expected))
    evalExpect(f,"point_vs_difference","eq",f.B,ca,q(f.Temp,"273.15",f.K),K(f.B,False))
    evalExpect(f,"point_vs_difference_order","lt",f.B,ca,q(f.Temp,"273.15",f.K),invalid(f.B))
    evalExpect(f,"point_minus_point","sub",f.Temp,abst,fa,q(f.Temp,"0.56",f.C))
    evalExpect(f,"point_plus_difference","add",f.Temp,ca,oneF,q(f.Temp,"0.56",f.C,"absolute"))
    evalExpect(f,"point_minus_difference","sub",f.Temp,ca,oneF,q(f.Temp,"-0.56",f.C,"absolute"))
    evalExpect(f,"difference_plus_point","add",f.Temp,oneC,fa,q(f.Temp,"1",f.C,"absolute"))
    evalExpect(f,"difference_minus_point","sub",f.Temp,oneC,fa,invalid(f.Temp))
    evalExpect(f,"point_plus_point","add",f.Temp,ca,fa,invalid(f.Temp))
    evalExpect(f,"difference_offsets_ignored","eq",f.B,q(f.Temp,"1.8",f.F),oneC,K(f.B,True))
    um=q(f.L,"1",f.thirdm)
    evalExpect(f,"round_once_not_per_operand","add",f.L,um,um,q(f.L,"0.67",f.m))
    evalExpect(f,"length_eq_across_unit","eq",f.B,q(f.L,"1",f.m),q(f.L,"100",f.cm),K(f.B,True))
    # Keep fixture literal amount within its declared finite bound.
    evalExpect(f,"dimensional_product","mul",f.A,q(f.L,"2",f.m),q(f.L,"25",f.cm),q(f.A,"0.5",f.area))
    evalExpect(f,"dimensional_quotient","div",f.V,q(f.L,"2",f.m),q(f.T,"50",f.seconds),q(f.V,"0.04",f.speed))
    evalExpect(f,"dimension_cancellation","div",f.Q,q(f.L,"1",f.m),q(f.L,"25",f.cm),q(f.Q,"4",f.ratio))
    evalExpect(f,"quantity_div_zero","div",f.V,q(f.L,"2",f.m),q(f.T,"0",f.seconds),invalid(f.V))
    f0=Fixture("exact")
    evalExpect(f0,"need_exact_quantity_grid","add",f0.L,f0.q(f0.L,"1",f0.thirdm),f0.q(f0.L,"1",f0.thirdm),invalid(f0.L))
    evalExpect(f,"scalar_int_declared_decimal_result","div",f.D,K(f.I,1),K(f.I,8),K(f.D,"0.12"))
    evalExpect(f,"scalar_mixed_declared","mul",f.D,K(f.I,2),K(f.D,"0.25"),K(f.D,"0.5"))
    evalExpect(f,"exact_semantic_decimal_equality","eq",f.B,K(f.D,"+1.2300"),K(f.D,"1.23"),K(f.B,True))
    evalExpect(f,"negative_zero_value_identity","eq",f.B,K(f.D,"-0.00"),K(f.D,"0"),K(f.B,True))
    evalExpect(f,"utf8_scalar_not_nfc","neq",f.B,K(f.Text,"\u00e9"),K(f.Text,"e\u0301"),K(f.B,True))
    evalExpect(f,"support_bit_equality_not_classical","eq",f.B,K(f.S,dict(positive=True,negative=True)),
               K(f.S,dict(positive=True,negative=True)),K(f.B,True))
    evalExpect(f,"known_boolean_inequality","neq",f.B,K(f.B,False),K(f.B,True),K(f.B,True))
    bad(f,"same_sort_different_exact_domain",f.app("eq",f.B,K(f.I,1),K(f.I_other,1)))
    bad(f,"int_decimal_no_implicit_coercion",f.app("add",f.D,K(f.I,1),K(f.D,"1")))
    bad(f,"different_scope_same_vector",f.app("add",f.L,q(f.L,"1",f.m),q(f.Lalt,"1",f.alt_m)))
    bad(f,"wrong_unit_exact_revision",f.app("add",f.L,q(f.L,"1",dict(f.m,revisionId="r2")),q(f.L,"1",f.m)))
    bad(f,"wrong_declared_dimension",f.app("mul",f.V,q(f.L,"1",f.m),q(f.L,"1",f.m)))
    bad(f,"quantity_requires_declared_product",f.app("mul",f.Temp,ca,fa))
    bad(f,"int_not_Boolean",f.lit(K(f.B,1)))
    bad(f,"float_not_Decimal",f.lit(K(f.D,0.1)))
    bad(f,"bool_not_Integer",f.lit(K(f.I,True)))
    bad(f,"nonknown_has_no_payload",f.lit(dict(K(f.I,0),status="unknown")))
    bad(f,"unknown_lang_edition",dict(f.app("neq",f.B,K(f.I,2),K(f.I,1)),language=dict(f.lang,edition="current")))
    bad(f,"unsupported_bare_ordinal_result",f.app("lt",f.I,K(f.I,1),K(f.I,1)))
    bad(f,"not_equating_LogicalSupport_and_Boolean",f.app("eq",f.B,K(f.S,dict(positive=True,negative=False)),K(f.B,True)))
    bad(f,"compared_supports_do_not_receive_arbitrary_order",f.app("lt",f.B,K(f.S,dict(positive=True,negative=True)),K(f.S,dict(positive=True,negative=False))))
    bad(f,"exact_revision_not_logical_reference",f.app("add",f.L,q(f.L,"1",dict(f.m,mode="logicalAtBaseline")),q(f.L,"1",f.m)))
    # Deliberately inject unauthorized route into a test-only authority input.
    # Dynamic invariants must still forbid wrong dimensions and origin multiplication.
    for label,x,y,out in (
       ("forged_exact_route_wrong_dimension",q(f.L,"1",f.m),q(f.L,"1",f.m),f.V),
       ("forged_route_affine_origin",ca,fa,f.Temp)):
        r=("mul",ref(x["domain"],"ValueDomain"),ref(y["domain"],"ValueDomain"),ref(out,"ValueDomain"))
        f.routes[r]=f.domain(out)["resultUnit"]
        evalExpect(f,label,"mul",out,x,y,invalid(out))
        del f.routes[r]
    # Discriminate canonical basis even when vector matches; no authority is inferred from vector.
    f.compose_basis.remove(("mul","SI-L","SI-L","SI-L2"))
    evalExpect(f,"unapproved_basis_even_matching_vector","mul",f.A,q(f.L,"2",f.m),q(f.L,"25",f.cm),invalid(f.A))
    f.compose_basis.add(("mul","SI-L","SI-L","SI-L2"))
    # Check exact positive scale and uniqueness of dimension powers independently of outcomes.
    for label,mut in (
       ("zero_scale",dict(scale=rat(F(0)))),
       ("unreduced_scale",dict(scale={"numerator":2,"denominator":2})),
       ("duplicate_base_dimension",dict(dimensionVector={"powers":[{"base":"L","exponent":1},{"base":"L","exponent":1}]})),
       ("mismatched_basis",dict(basis="unqualified"))):
        k=ref(f.m,"Unit");keep=f.units[k]
        f.units[k]=dict(keep,**mut)
        bad(f,label,f.lit(q(f.L,"1",f.m)))
        f.units[k]=keep
    # General algebra also tested against independent labelled grid on exponents -2..2.
    vspace=list(itertools.product(range(-2,3),repeat=3))
    def V(x):return tuple((k,v) for k,v in zip(("L","T","Theta"),x) if v)
    for a,b in itertools.product(vspace,repeat=2):
        a1,b1=V(a),V(b)
        for s in (1,-1):
            got=dim_combine(a1,b1,s);expect=V(tuple(i+s*j for i,j in zip(a,b)))
            req(got==expect,("dimension algebra",a,b,s))
        req(dim_combine(dim_combine(a1,b1,1),b1,-1)==a1,"dimension product/quotient inverse")
    return dict(caseCounts=summary,explicitASTCases=len(results),dimensionPairs=len(vspace)**2,
                dimensionAssertions=3*len(vspace)**2,astCaseSha256=sha(canonical(results)),
                selectedExamples={k:v for k,v in results.items() if "." not in k},
                blockers=[
                   "No normative byte-level JSON wire schema; representation for abstract records in this fixture is explicit.",
                   "ValueDomain.refinement and LanguageProfile compatibility facts are declared fixture inputs; no general refinement checker or package qualification.",
                   "One exact scalar-text policy; arbitrary ordered/equality carriers (records, maps, other profiles) remain open.",
                   "Integer [-100,100] and decimal/quantity two-place grids with explicit bounds are a finite explicit test profile, not catalogue defaults.",
                   "Only explicit compatible quantity overloads and canonical basis compositions; mixed scalar×quantity, duration and general derived units require separate qualified profiles.",
                   "Kind absolute is exercised only on qualified affine domains; no unlicensed cross-kind order, point+point, or difference-minus-point.",
                   "Only literal/apply closed AST nodes in this slice; no all-operator semantic translation, common-model SAT, parent warrant or phase promotion."
                ])

def main():
    repo,out=(Path(s).resolve() for s in sys.argv[1:])
    req(not out.is_relative_to(repo),"detached output required")
    out.mkdir(parents=True,exist_ok=True)
    man=extract(repo); results=run_suite(man)
    for filename, data in (("operator-rows.json",man),("arithmetic-results.json",results)):
        payload=canonical(data)+b"\n";(out/filename).write_bytes(payload)
        print(filename,sha(payload))
    print(json.dumps({k:results[k] for k in ("caseCounts","explicitASTCases","dimensionPairs","dimensionAssertions")}))
if __name__=="__main__":
    main()
