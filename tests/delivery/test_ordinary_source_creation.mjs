import { mkdtempSync, mkdirSync, writeFileSync, symlinkSync, linkSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import assert from "node:assert/strict"
import test from "node:test"
import { scopedToolPath, isExactReservedTarget } from "../../tools/delivery/local/create-only/server.js"

test("root scope creation only inside an existing canonical ordinary directory", ()=>{
  const work=mkdtempSync(join(tmpdir(),"uif-create-"))
  try {
    mkdirSync(join(work,"src")); mkdirSync(join(work,"src","existing"))
    writeFileSync(join(work,"src","existing","old.ts"), "old")
    assert.equal(scopedToolPath("src/existing/new.ts",["src"],work),join(work,"src","existing","new.ts"))
    assert.equal(scopedToolPath(join(work,"src","existing","old.ts"),["src"],work),join(work,"src","existing","old.ts"))
    symlinkSync(join(work,"src","existing"),join(work,"src","alias"))
    symlinkSync(join(work,"src","existing","old.ts"),join(work,"src","linked.ts"))
    linkSync(join(work,"src","existing","old.ts"),join(work,"src","hard.ts"))
    for(const name of ["outside.ts","src/../escape.ts","src/.hidden","src/AGENTS.md","src/secret.pem","src/missing/new.ts","src/alias/new.ts","src/linked.ts","src/hard.ts"])
      assert.throws(()=>scopedToolPath(name,["src"],work),undefined,name)
  } finally {rmSync(work,{recursive:true,force:true})}
})

test("exact new file reservation cannot authorize another path or existing content", ()=>{
  const work=mkdtempSync(join(tmpdir(),"uif-exact-create-"))
  try {
    mkdirSync(join(work,"docs"))
    const target=join(work,"docs","new.md")
    writeFileSync(target,"UIF exact new source placeholder (replace with requested content)\n")
    assert.equal(isExactReservedTarget(target,["docs/new.md"],work),true)
    for(const other of ["docs/other.md","docs/../docs/new.md","docs/.hidden","docs/AGENTS.md"])
      assert.throws(()=>isExactReservedTarget(other,["docs/new.md"],work),undefined,other)
    writeFileSync(target,"actual source\n")
    assert.equal(isExactReservedTarget(target,["docs/new.md"],work),false)
    assert.throws(()=>isExactReservedTarget("docs/AGENTS.md",["docs/AGENTS.md"],work))
  } finally {rmSync(work,{recursive:true,force:true})}
})
