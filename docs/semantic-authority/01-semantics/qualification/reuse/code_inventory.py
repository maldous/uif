"""Inventory executable and build source, without executing it.
Usage: python code_inventory.py CHECKOUT [TREE.tsv] > inventory.json
TREE.tsv must list Git blob SHA1, byte length and path, separated by tabs.
Without a manifest read the pinned tree directly from CHECKOUT's Git database.
"""
import ast
import collections
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

PIN = '21fd6de9467c75175910588e26101cc3ee13f55c'
LANG = {'.lean':'lean','.mjs':'javascript','.py':'python','.smt2':'smt2',
        '.yml':'workflow','.yaml':'workflow','.toml':'lake'}
PREFIX = ('docs/semantic-authority/','.github/workflows/semantic-authority-')
def read_tree(root, manifest):
    if manifest:
        for row in Path(manifest).read_text().splitlines():
            sha,n,path = row.split('\t',2)
            yield sha,int(n),path
    else:
        data = subprocess.check_output(['git','-C',str(root),'ls-tree','-r','-l',PIN],text=True)
        for row in data.splitlines():
            head,path = row.split('\t',1)
            mode,typ,sha,n = head.split()
            if typ == 'blob':
                yield sha,int(n),path

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def detect(src,lang):
    lines=src.splitlines()
    marks=collections.defaultdict(list)
    def add(n,kind,name=''):
        marks[n].append((kind,name))
    if lang=='python':
        for nd in ast.walk(ast.parse(src)):
            n=getattr(nd,'lineno',None)
            if isinstance(nd,(ast.FunctionDef,ast.ClassDef,ast.AsyncFunctionDef)):
                add(n,'class' if isinstance(nd,ast.ClassDef) else 'function',nd.name)
            elif isinstance(nd,ast.Assert): add(n,'assert')
            elif isinstance(nd,(ast.For,ast.While,ast.comprehension)) and n: add(n,'iteration')
            elif isinstance(nd,(ast.If,ast.IfExp)): add(n,'condition')
            elif isinstance(nd,ast.Call):
                name=getattr(nd.func,'id',getattr(nd.func,'attr',''))
                if re.search(r'^(check|prove|witness|ass|assume|verify|validate|query|test|gate|require|assert|add|solve)',name,re.I):
                    key=nd.args[0] if nd.args else None
                    label=key.value if isinstance(key,ast.Constant) and isinstance(key.value,str) else ''
                    add(n,'check-call',name+('.'+label[:64] if label else ''))
            elif isinstance(nd,(ast.Assign,ast.AnnAssign)):
                for left in nd.targets if hasattr(nd,'targets') else [nd.target]:
                    for t in ast.walk(left):
                        if isinstance(t,ast.Name) and isinstance(t.ctx,ast.Store): add(n,'binding',t.id)
    owner=''
    for n,raw in enumerate(lines,1):
        t=raw.strip()
        if not t: continue
        if lang=='lean':
            m=re.match(r'^(?:@\[[^]]+\]\s+)?(?:(?:private|partial|noncomputable|protected|unsafe)\s+)*(def|abbrev|theorem|lemma|structure|inductive|axiom|opaque|instance|class|variable|namespace|import|example|#print axioms)\s+([^ :({\[]+)',t)
            if m:
                kind,name=m.groups()
                owner=name if kind in ('structure','inductive') else ''
                if kind=='#print axioms': kind='axiom-audit'
                add(n,kind,name)
            elif owner and raw.startswith(' '):
                field=re.match(r"([\w']+)\s*:",t)
                if field: add(n,'member',owner+'.'+field[1])
                for name in re.findall(r"\|\s*([\w']+)",t):
                    add(n,'constructor',owner+'.'+name)
            if re.search(r'\b(sorry|admit|axiom|unsafe)\b',t): add(n,'trust-marker')
            if re.search(r'[({]h[\w\u2080-\u2089]*\s*:',t): add(n,'hypothesis')
        elif lang=='smt2':
            m=re.match(r'\(([\w-]+)\s*(.*)',t)
            if m and not raw.startswith(' '):
                kind,arg=m.groups()
                name=re.search(r'[\w.$-]+',arg)
                add(n,kind,name[0] if name and kind.startswith(('declare','define')) else '')
        elif lang=='javascript':
            for kind,name in re.findall(r'\b(const|let|var|function|class)\s+([\w$]+)',t):
                add(n,kind,name)
            for m in re.finditer(r"""\b(check|assert|ensure|verify|test|require|gate|validate|assume|expect)\s*\(\s*(?:["'`]([^"'`]{1,80})["'`])?""",t):
                add(n,'check-call',m[1]+('.'+m[2] if m[2] else ''))
            if re.search(r'\b(if|throw|switch|every|some|filter|includes)\b',t): add(n,'condition')
        elif lang=='workflow':
            m=re.match(r'(?:- )?([\w-]+):(?:\s+(.*))?$',t)
            if m: add(n,'workflow-key',m[1]+('.'+m[2][:80] if m[2] else ''))
            elif re.search(r'\b(assert|test|diff|sha256sum|expected|allowed|grep|exit|hash-object)\b',t): add(n,'workflow-guard')
            elif re.search(r'\b(leanchecker|lake|python3?|node|pip|curl|z3)\b',t): add(n,'workflow-command')
        elif lang in ('lake','toolchain'): add(n,'build-setting')
        if re.search(r'\b(assum\w+|premis\w+|scope\w*|independent\w*|trusted|uninterpreted|abstract|axioms?)\b',t,re.I):
            add(n,'assumption-marker')
        if not marks[n]: add(n,'source-line')
    return lines,marks

def inventory(root,manifest):
    rows=sorted((p,sha,n) for sha,n,p in read_tree(root,manifest) if p.startswith(PREFIX))
    manifest_hash=digest(''.join(f'{sha}\t{n}\t{p}\n' for p,sha,n in rows))
    if len({p for p,sha,n in rows})!=len(rows) or manifest_hash!='d3fb6bda272cd9aafc16ec980f63fe176f9f1a14d7c578e867d011d00383c6aa':
        raise ValueError('source path or blob population differs from pinned revision')
    files=[]; missing=[]; mismatches=[]; skipped=[]; ids=set()
    kinds=collections.Counter(); langs=collections.Counter()
    for path,sha,n in rows:
        full=root/path
        lang='toolchain' if full.name=='lean-toolchain' else LANG.get(full.suffix)
        if not lang:
            skipped.append(path)
            continue
        if not full.is_file():
            missing.append(path)
            continue
        raw=full.read_bytes()
        if len(raw)!=n or hashlib.sha1(b'blob %d\0'%len(raw)+raw).hexdigest()!=sha:
            mismatches.append(path)
            continue
        lines,marks=detect(raw.decode('utf8'),lang)
        anchors=[]; repeats=collections.Counter()
        for line,entries in sorted(marks.items()):
            snippet=lines[line-1].strip()
            for kind,name in entries:
                key=(path,kind,name or digest(snippet))
                repeats[key]+=1
                aid='SRC-'+digest('\0'.join((*key,str(repeats[key]))))[:24]
                if aid in ids: raise ValueError('duplicate anchor '+aid)
                ids.add(aid)
                anchors.append(dict(id=aid,line=line,kind=kind,symbol=name,text=snippet[:160]))
                kinds[kind]+=1
        if {a['line'] for a in anchors}!={i for i,t in enumerate(lines,1) if t.strip()}:
            raise ValueError('line population '+path)
        files.append(dict(path=path,blob=sha,language=lang,lines=len(lines),nonblank=len(marks),anchors=anchors))
        langs[lang]+=1
    return dict(revision=PIN,paths_sha256=manifest_hash,
        scope='Every nonblank source line has an anchor. Python uses AST and lexical markers. Other classifications are lexical candidates, including comments and proofs. Excerpts are capped at 160 characters. IDs use path, kind, symbol or trimmed line hash and occurrence. Lists of omitted non-code files are explicit. Semantic coverage, proof validity and assumption completeness are unassessed.',
        counts=dict(paths=len(rows),files=len(files),by_language=langs,lines=sum(f['lines'] for f in files),
            nonblank=sum(f['nonblank'] for f in files),anchors=len(ids),by_kind=kinds),
        files=files,non_code=skipped,missing=missing,mismatches=mismatches)
if __name__=='__main__':
    manifest=sys.argv[2] if len(sys.argv)>2 else None
    result=inventory(Path(sys.argv[1]),manifest)
    print(json.dumps(result,sort_keys=True,ensure_ascii=False,separators=(',',':')))
    if result['missing'] or result['mismatches']: sys.exit(1)
