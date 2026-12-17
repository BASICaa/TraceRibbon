// Same-machine rehearsal. The independent reader trial is a separate observation.
import assert from 'node:assert/strict'
import {cpSync, mkdirSync, readFileSync, readdirSync} from 'node:fs'
import {basename, dirname, join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {execFileSync} from 'node:child_process'

export async function rehearse(browser, python, tmp){
 const sample=join(tmp,'trial')
 execFileSync(python,['-B','checks/reader-sample.py',sample])
 const isolated=join(tmp,'offline')
 mkdirSync(isolated)
 const only=join(isolated,'delivery.html')
 cpSync(join(sample,'Examples','delivery.html'),only)
 await rehearseFile(browser,only)
}

export async function rehearseFile(browser,only){
 assert.deepEqual(readdirSync(dirname(only)),[basename(only)])
 const url=pathToFileURL(only).href
 const html=readFileSync(only,'utf8')
 assert.doesNotMatch(html,/PRIVATE_NOTE|subtotal - credit|map_action|orders\.py|parcel\.py|\.flowpilot|parking/)
 for(const width of [320,1080]){
  const context=await browser.newContext({offline:true,viewport:{width,height:820}})
  try{
   const p=await context.newPage()
   p.setDefaultTimeout(4500)
   const errors=[],requests=[]
   p.on('pageerror',e=>errors.push(e.message))
   p.on('request',req=>requests.push(req.url()))
   await p.goto(url)
   assert.match(await p.locator('#claim').textContent(),/\$55/)
   await p.getByRole('button',{name:'Next →'}).click()
   assert.match(await p.locator('#claim').textContent(),/\$47/)
   if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,'delivery-'+width+'.png')})
   await p.locator('#inspect').press('Enter')
   assert.match(await p.locator('#refs').innerText(),/checkout · Line 6/)
   await p.locator('#other').press('Enter')
   assert.match(await p.locator('#refs').innerText(),/fee · Line 1/)
   await p.keyboard.press('Escape')
   await p.locator('#detail').waitFor({state:'hidden'})
   assert.match(await p.locator('#count').textContent(),/2 of 3/)
   await p.keyboard.press('ArrowRight')
   assert.match(await p.locator('#claim').textContent(),/\$50.*\$6/)
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   assert.deepEqual(errors,[])
   assert.deepEqual(requests,[url])
  }finally{await context.close()}
 }
 console.log('Offline rehearsal · isolated three-stop file, 320 and 1080 px, keyboard detour, only local HTML requested')
}
