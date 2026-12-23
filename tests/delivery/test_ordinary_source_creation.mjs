import { mkdtempSync, mkdirSync, writeFileSync, symlinkSync, linkSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import assert from "node:assert/strict"
import test from "node:test"
import { scopedToolPath } from "../../tools/delivery/local/create-only/server.js"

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
