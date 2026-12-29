// Run only on a disposable authenticated fixture. Input is piped, never written.
const {chromium} = require("playwright")
const fs = require("node:fs")
const path = require("node:path")
const assert = require("node:assert/strict")
const {origin,secret,output,marker,issue} = JSON.parse(fs.readFileSync(0,"utf8"))
const executablePath = process.env.UIF_TEST_CHROMIUM
async function main() {
 const browser=await chromium.launch({executablePath})
 try {
 const page=await browser.newPage({viewport:{width:1440,height:980},reducedMotion:"reduce"})
 page.setDefaultTimeout(6000)
 const errors=[]
 page.on('pageerror',e=>errors.push(e.name))
 const go=async id=> {
   await page.locator('nav a[href="#'+id+'"]').click()
   await page.waitForTimeout(250)
   assert(!(await page.locator('main [role=alert]').count()),id+' has an error')
 }
 const shot=async name=>page.screenshot({path:path.join(output,name+'.png'),fullPage:true})
 await page.addInitScript({path:require.resolve("axe-core/axe.min.js")})
 await page.goto(origin)
 await page.locator('#secret').fill(secret)
 await page.keyboard.press("Enter")
 await page.getByText('Test portfolio',{exact:true}).first().waitFor()
 const start=Date.now()
 await page.reload()
 await page.getByText('Test portfolio',{exact:true}).first().waitFor()
 const warm=Date.now()-start
 console.log(JSON.stringify({warm_ms:warm}))
 assert(warm < 2000)
 assert(marker && issue)
 const privateCheck=async()=> {
   assert(marker && !(await page.locator("body").textContent()).includes(marker),"private fixture marker disclosed")
 }
 const violations=[]; const axe=async (id)=>{
   await privateCheck()
   const result=await page.evaluate(async()=> (await window.axe.run({runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21aa","wcag22aa"]}})).violations.map(v=>[v.id,v.nodes.map(n=>[n.target,n.failureSummary]).slice(0,3)]))
   console.log(JSON.stringify({id,violations:result}))
   if(result.length) violations.push(id)
 }
 await page.locator(".skip").focus()
 await page.keyboard.press("Enter")
 assert(await page.locator("main").evaluate(el=>document.activeElement===el))
 await shot('desktop')
 await axe('overview')
 for(const id of ['health','portfolio','linear','github','activity','providers','history','chat','acceptance','integrations','audit','admin','wallboard']){
   await go(id)
   await axe(id)
   if(id==='health') {
      const link=page.locator('a[href^="#health/"]').first()
      await link.click()
      await page.locator('article[aria-current=true]').waitFor()
      await page.getByText("Same condition observed",{exact:true}).waitFor()
      await page.getByLabel("Linear issue identity").fill(issue)
      await page.getByRole('button',{name:'Check progress'}).click()
      await page.getByText(issue,{exact:true}).first().waitFor()
      await page.locator("form > button:enabled").first().waitFor()
      await privateCheck()
      await axe("finding")
      await shot('doctor')
   }
   if(id==='activity'){
     await page.getByText('Connected',{exact:true}).first().waitFor()
     await page.getByRole('button',{name:/^Pause/}).first().click()
     await page.getByRole('button',{name:/^Resume/}).first().click()
   }
   if(id==='chat'){
      await page.locator('main select[name=project]').selectOption({index:1})
      await page.locator('main textarea').fill('Explain the current status')
      await page.getByRole('button',{name:'Ask',exact:true}).click()
      await page.getByText(/No approved conversational/).first().waitFor()
   }
   if(id==='admin'){
      await page.locator('input[name=debug_minutes]').fill('5')
      await page.getByRole('button',{name:/Preview/}).click()
      await page.getByText('Review the proposed action').waitFor()
      assert.equal(await page.getByRole('button',{name:/^Confirm /}).count(),0)
   }
 }
 await page.setViewportSize({width:3840,height:2160})
 await page.locator('.wall-settings summary').click()
 await page.getByRole('button',{name:"Toggle fullscreen"}).click()
 await page.waitForFunction(()=>document.fullscreenElement)
 await page.locator('.wall-settings summary').click()
 await page.waitForTimeout(100)
 assert(await page.locator(".project-table").evaluate(t=>t.getBoundingClientRect().width>1300))
 assert(await page.locator('.history-trends table').evaluate(t=>t.getBoundingClientRect().bottom<=innerHeight),'fixture evidence outside fullscreen')
 await axe('fullscreen')
 await shot('wallboard-4k')
 await page.evaluate(()=>document.exitFullscreen())
 await page.getByLabel('Colour theme').selectOption('dark')
 await page.waitForTimeout(100)
 await axe('wallboard-dark')
 await page.setViewportSize({width:2560,height:1080})
 await shot('ultrawide-dark')
 await go('overview')
 for (const [width,height] of [[768,1024],[390,844],[320,740]]) {
    await page.setViewportSize({width,height})
    await page.waitForTimeout(100)
    assert(await page.locator('.project-table').evaluate(t=>t.scrollWidth<=t.parentElement.clientWidth+1),"portfolio table overflow")
    await shot('mobile-'+width)
    await axe('width-'+width)
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'page overflow')
 }
 await page.getByRole("button",{name:"Display & session"}).click()
 await page.getByRole('button',{name:'Sign out'}).click()
 await page.locator('#secret').waitFor()
 await page.goto(origin+'/?demo=1&locale=ar-XB#overview')
 await page.locator('html[dir=rtl]').waitFor()
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 await page.locator(".project-table").waitFor()
 assert(await page.locator('.project-table').evaluate(t=>t.scrollWidth<=t.parentElement.clientWidth+1),"RTL portfolio table overflow")
 await shot('rtl')
 assert.deepEqual(errors,[])
 assert.deepEqual(violations,[])
 } finally { await browser.close() }
}
main().catch(e=>{console.error(e.name,e.message.split('\n')[0]);process.exitCode=1})
