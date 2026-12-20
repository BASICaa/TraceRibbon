// Real terminal launcher and browser. Only synthetic projects and scripts.
import assert from 'node:assert/strict'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {createRequire} from 'node:module'
import {createInterface} from 'node:readline'
import {existsSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {homedir,tmpdir} from 'node:os'
import {fixture} from './godot-browser.mjs'

const require=createRequire(import.meta.url)
let pw
try{pw=require('playwright')}catch{pw=require(join(homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const python=process.argv[2]||'python'
const root=mkdtempSync(join(tmpdir(),'TraceRibbon canvas '))
const browser=await pw.chromium.launch({channel:process.env.STUDY_BROWSER||'msedge',headless:true})
const errors=[]
async function session(cancel){
 const win=process.platform==='win32'
 const child=win?spawn('cmd.exe',['/d','/c','traceribbon.cmd canvas "%TR_TEST_ROOT%" --no-browser'],
  {windowsVerbatimArguments:true,env:{...process.env,TR_TEST_ROOT:root,TRACERIBBON_PYTHON:python}}):
  spawn(python,['-I','-B','flowpilot_core/commands.py','canvas',root,'--no-browser'])
 const exit=once(child,'exit')
 child.stderr.pipe(process.stderr)
 const output=createInterface({input:child.stdout})
 const p=await browser.newPage({viewport:{width:960,height:820}})
 p.setDefaultTimeout(6000)
 p.on('pageerror',err=>errors.push(err.message))
 const $=s=>p.locator(s)
 const click=name=>p.getByRole('button',{name,exact:true}).click()
 const button=name=>p.getByRole('button',{name,exact:true})
 let link
 try{
  for await(const line of output){
   link=line.match(/http:\/\/127\.0\.0\.1:\d+\/#[a-f0-9]{64}/)?.[0]
   if(link)break
  }
  assert.ok(link,'Launcher did not produce a private link')
  await p.goto(link)
  await button('Create map').waitFor()
  assert.ok(!new URL(p.url()).hash)
  assert.ok(!existsSync(join(root,'.flowpilot')))
  if(cancel){
   await p.keyboard.press('Escape')
   await p.getByText('Session ended').waitFor()
   assert.ok(!existsSync(join(root,'.flowpilot')))
  }else{
   const other=await browser.newPage()
   await other.goto(link)
   await other.getByText('Launch link unavailable').waitFor({timeout:4000})
   await other.close()
   await click('Create map')
   await $('#results .node').first().waitFor()
   await $('#arrange').click()
   const positions=()=>$('.tile').evaluateAll(cards=>cards.map(n=>[n.offsetLeft,n.offsetTop]))
   const before=await positions()
   for(const apply of [false,true]){
    await $('#suggestLayout').click()
    await click('Review request')
    const reviewed=await $('#body pre').textContent()
    assert.match(reviewed,/^\/traceribbon:arrange /)
    await click('Continue to reply')
    assert.equal(await $('#body .layoutCommand').inputValue(),reviewed)
    const {ticket,cards}=JSON.parse(reviewed.slice(reviewed.indexOf(' ')+1))
    const reply={ticket,direction:'vertical',lanes:cards.map(c=>[c.number]).reverse(),reason:'Read from top to bottom.'}
    const field=$('#body label textarea')
    await field.fill(JSON.stringify({...reply,ticket:'old'}))
    await click('Preview layout')
    await $('#feedback').filter({hasText:'Check the reply'}).waitFor()
    await field.fill(JSON.stringify(reply))
    await click('Preview layout')
    await $('#body .viewPreview svg').waitFor()
    assert.deepEqual(await positions(),before)
    await click(apply?'Apply layout':'Discard')
    await $('#dialog').waitFor({state:'hidden'})
    if(apply){
     assert.notDeepEqual(await positions(),before)
     await $('#undoLayout').click()
    }
    assert.deepEqual(await positions(),before)
   }
   console.log('Claude command, stale ticket, preview, discard, apply and undo passed')
   await $('#results .node').filter({hasText:'case.check'}).first().click()
   await $('#swatches [value=blue]').click()
   await $('#saveLayout').click()
   await $('#layoutStatus').filter({hasText:'Saved to project'}).waitFor()
   await p.evaluate(()=>localStorage.clear())
   await p.reload()
   await $('.tile[data-paint=blue]').filter({hasText:'case.check'}).waitFor()
   console.log('Standalone project color restored after clearing browser preferences')
   await $('#results .node').filter({hasText:'case.check'}).first().click()
   await $('.open pre').filter({hasText:'def check'}).waitFor()
   await click('Pin')
   await $('#scope button').first().waitFor()
   await click('Write explanation')
   await $('#dialog textarea').fill('Keep this draft')
   const sample=join(root,'case.py')
   const original=readFileSync(sample,'utf8')
   writeFileSync(sample,original.replace('example','intermediate'))
   writeFileSync(sample,original.replace('example','final change'))
   await p.waitForTimeout(4300)
   assert.equal(await $('#dialog textarea').inputValue(),'Keep this draft')
   await p.keyboard.press('Escape')
   await $('.open pre').filter({hasText:'final change'}).waitFor({timeout:15000})
   assert.equal(await $('#replay').isVisible(),false)
   assert.ok(await $('#scope button').count()>0)
   console.log('Burst refresh preserved source selection, pin and open draft')
   await $('#project').click()
   await click('Explore Godot')
   await $('#context strong').filter({hasText:'Main.tscn'}).waitFor()
   await $('#arrange').click()
   await $('#suggestLayout').click()
   await click('Review request')
   await $('#body pre').filter({hasText:'/traceribbon:arrange'}).waitFor()
   await $('#actions button').first().click()
   await $('#arrange').click()
   await $('#results .node code').filter({hasText:/^Light\.tscn$/}).first().click()
   await $('#context strong').filter({hasText:'Light.tscn'}).waitFor()
   for(const name of ['Light.tscn','switch.gd']){
    const file=join(root,name)
    writeFileSync(file,readFileSync(file,'utf8').replaceAll('turn_on','switch_on'))
   }
   await $('#results .node').filter({hasText:'switch_on'}).first().waitFor({timeout:15000})
   await $('.webLink').filter({hasText:'connects'}).click()
   await click('Follow switch_on')
   await $('#context strong').filter({hasText:'switch_on'}).waitFor()
   let refused=false
   await p.route('**/action',async route=>{
    if(!refused&&route.request().postDataJSON().operation==='sync'){
     refused=true
     return route.fulfill({status:409,json:{error:'incomplete_scan'}})
    }
    return route.continue()
   })
   await button('Retry refresh').waitFor({timeout:12000})
   await button('Retry refresh').press('Enter')
   await $('#syncRetry').waitFor({state:'hidden'})
   assert.ok(refused)
   await p.unroute('**/action')
   console.log('Active Godot signal refreshed and manual retry recovered a failed check')
   console.log('Creation, single-use link, Python source and Godot signal passed')
   await p.setViewportSize({width:390,height:820})
   await p.reload()
   await $('#scope button').first().press('Enter')
   await $('.open pre').filter({hasText:'def check'}).waitFor()
   assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth))
   await button('End session').press('Enter')
   await click('Keep working')
   async function review(script,decision='Approve and run'){
    await click('Debug')
    await click(script)
    await $('#body').filter({hasText:'Only run code you trust'}).waitFor()
    await click(decision)
   }
   await review('case.py','Deny')
   await $('#notice').filter({hasText:'Run denied'}).waitFor()
   await review('case.py')
   await $('#replay').filter({hasText:'ValueError'}).waitFor()
   await click('Previous event')
   await click('Jump to failure')
   await $('.runLine.raised').waitFor()
   await click('Exit replay')
   await review('wait.py')
   await click('Cancel run')
   await $('#replay').filter({hasText:'Canceled'}).waitFor()
   await click('Exit replay')
   await review('wait.py')
   await button('Cancel run').waitFor()
   await click('End session')
   await $('#actions .primary').click()
   await p.getByText('Session ended').waitFor()
   console.log('Narrow keyboard reconnect, saved pin, denial, replay, cancel and active shutdown passed')
  }
  assert.equal((await exit)[0],0)
  await assert.rejects(fetch(new URL(link).origin))
 }catch(err){
  console.error((await $('body').innerText()).slice(0,600))
  const key=await p.evaluate(()=>sessionStorage.getItem('traceribbon.session')).catch(()=>null)
  if(key)await p.evaluate(k=>fetch('/close',{method:'POST',headers:{Authorization:'Bearer '+k,'Content-Type':'application/json'},body:'{}'}),key).catch(()=>{})
  throw err
 }finally{await p.close()}
}
try{
 fixture(root)
 writeFileSync(join(root,'case.py'),"def check(): raise ValueError('example')\ncheck()\n")
 writeFileSync(join(root,'wait.py'),"import time\ntime.sleep(30)\n")
 await session(true)
 await session(false)
 assert.deepEqual(errors,[])
}finally{
 await browser.close()
 rmSync(root,{recursive:true,force:true})
}
