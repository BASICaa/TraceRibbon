import assert from 'node:assert/strict'
import {existsSync,writeFileSync,mkdirSync} from 'node:fs'
import {join} from 'node:path'

export async function testCommands(app,server,data,root,messages){
 const open=(command,target='',destination='')=>server.rpc('tools/call',{name:'open_map',arguments:{workspace:root,command,target,destination}})
 const saved=join(root,'.flowpilot','project.json')
 assert.equal((await open('execute')).isError,true)
 mkdirSync(join(root,'data'),{recursive:true})
 writeFileSync(join(root,'data','scope_fixture.py'),'def hidden_by_scope(): return 7\n')
 const first=await app(360)
 // Hold the status response open. A cancellation must still reach the bridge.
 await first.p.evaluate(()=>{
  const bridge=window.bridge
  window.bridge=async msg=>{
   const op=msg.params.arguments?.operation
   const reply=state=>({_meta:{explorer:{job:msg.params.arguments.args.job,...state}}})
   if(op==='initialize'){
    window.starts=(window.starts||0)+1
    if(window.starts===1)return new Promise(()=>{})
    return reply({})
   }
   if(op==='creation_status'){window.polling=true;return new Promise(()=>{})}
   if(op==='cancel_creation')return reply({phase:'cancelled',error:'cancelled'})
   return bridge(msg)
  }
 })
 await first.$('#actions .primary').click()
 await first.p.waitForFunction(()=>window.starts===1)
 await first.$('#stopIndex').click()
 await first.$('#feedback').filter({hasText:'Indexing cancelled'}).waitFor({timeout:2000})
 assert.equal(await first.p.evaluate(()=>window.starts),1)
 await first.$('#actions .primary').click()
 await first.p.waitForFunction(()=>window.polling)
 await first.$('#stopIndex').click()
 await first.$('#feedback').filter({hasText:'Indexing cancelled'}).waitFor({timeout:2000})
 await first.$('#actions button').first().click()
 assert(!existsSync(saved))
 await first.p.close()
 data.open=await open('open')
 const start=await app(360)
 await start.$('#body button').filter({hasText:'Project scope'}).click()
 const dataRow=start.$('.scopeFolder').filter({hasText:'data'}).locator('input')
 await dataRow.focus()
 await start.p.keyboard.press('Space')
 assert.equal(await dataRow.isChecked(),false)
 assert.match(await start.$('.scopeTotal').textContent(),/1 file omitted/)
 if(process.env.TRACERIBBON_PROOF)await start.p.screenshot({path:join(process.env.TRACERIBBON_PROOF,'scope-create.png')})
 const delay=process.env.TRACERIBBON_DELAY_TEST==='1'
 await start.p.evaluate(delay=>{
  const bridge=window.bridge
  window.initializations=0
  window.bridge=async msg=>{
   if(msg.params.arguments?.operation==='initialize'){
    window.initializations++
    await new Promise(resolve=>setTimeout(resolve,500))
   }
   const reply=await bridge(msg)
   if(msg.params.arguments?.operation==='scope_apply')window.scopeJob=reply._meta.explorer.job
   if(msg.params.arguments?.operation==='creation_status'&&window.scopeJob&&reply._meta?.explorer?.phase==='ready'&&!window.lostScope){
    window.lostScope=true
    return {isError:true,content:[{type:'text',text:'timeout'}]}
   }
   if(msg.params.arguments?.operation==='creation_status'&&!window.lostStatus){
    window.lostStatus=true
    if(delay)await new Promise(resolve=>setTimeout(resolve,62000))
    return {isError:true,content:[{type:'text',text:'timeout'}]}
   }
   return reply
  }
 },delay)
 await start.$('#actions .primary').click()
 await start.$('#progress[open]').waitFor()
 assert(await start.$('#stopIndex').isVisible())
 if(process.env.TRACERIBBON_PROOF){
  await start.p.waitForTimeout(170)
  await start.p.screenshot({path:join(process.env.TRACERIBBON_PROOF,'progress.png')})
 }
 await start.p.keyboard.press('Escape')
 assert(await start.$('#progress[open]').isVisible())
 await start.$('#actions .primary').evaluate(b=>b.click())
 await start.$('#results .node').first().waitFor({timeout:delay?75000:8000})
 assert.equal(await start.p.evaluate(()=>window.initializations),1)
 assert(await start.p.evaluate(()=>window.lostStatus))
 assert.equal(await start.$('#progress[open]').count(),0)
 assert(existsSync(saved))
 await start.$('#manageScope').click()
 await start.$('.scopeFolder').first().waitFor()
 assert.equal(await dataRow.isChecked(),false)
 if(process.env.TRACERIBBON_PROOF)await start.p.screenshot({path:join(process.env.TRACERIBBON_PROOF,'scope-open.png')})
 await start.$('#body button').filter({hasText:'Reset scope'}).click()
 await start.$('#actions .primary').click()
 await start.$('#dialog').waitFor({state:'hidden'})
 await start.$('#manageScope').filter({hasText:/^Project scope$/}).waitFor()
 assert(await start.p.evaluate(()=>window.lostScope))
 assert.equal((await open('open'))._meta.explorer.map.excluded.length,0)
 console.log('Scope preview, keyboard exclusion, saved scope and reset passed')
 await start.p.close()
 const display=async (command,target='',destination='',width=900)=>{
  data.open=await open(command,target,destination)
  assert.equal(data.open._meta.explorer.command,command)
  assert.equal(data.open._meta.explorer.map.parsed,0)
  return app(width)
 }
 const refresh=await display('refresh')
 await refresh.$('#notice').filter({hasText:'Saved map reused'}).waitFor()
 await refresh.p.close()
 const explain=await display('explain','parcel.fee')
 await explain.$('#heading').filter({hasText:'Ask Codex'}).waitFor()
 await explain.$('#actions button').last().click()
 await explain.$('#preview').filter({hasText:'parcel.fee'}).waitFor()
 await explain.p.close()
 const trace=await display('trace','orders.checkout','parcel.fee')
 await trace.$('#context').filter({hasText:'Explain route'}).waitFor()
 await trace.p.close()
 const debug=await display('debug','orders.py')
 await debug.$('#heading').filter({hasText:'Run orders.py?'}).waitFor()
 await debug.$('#actions button').first().click()
 await debug.$('#dialog').waitFor({state:'hidden'})
 await debug.p.close()
 const impact=await display('impact','parcel.fee')
 await impact.$('#extra').filter({hasText:'orders.checkout'}).waitFor()
 await impact.p.close()
 const picker=await display('explain','order','',390)
 await picker.$('#body .entry').first().waitFor()
 assert(await picker.$('#body .entry').count()>1)
 await picker.$('#body .entry').filter({hasText:'orders.estimate'}).click()
 await picker.$('#heading').filter({hasText:'Ask Codex'}).waitFor()
 await picker.p.close()
 const present=await display('present','parcel.fee')
 await present.$('#heading').filter({hasText:'New walkthrough'}).waitFor()
 const {token,map}=data.open._meta.explorer
 const call=async (operation,args)=>(await server.rpc('tools/call',{name:'map_action',arguments:{token,version:map.version,operation,args}}))._meta.explorer
 const id=(await call('search',{query:'parcel.fee'})).items[0].id
 await call('walk',{command:'create',question:'Delivery?',audience:'Developer',title:'Fee',claim:'Amount determines fee.',why:'Check credit.',ids:[id],note:'PRIVATE'})
 await present.p.close()
 const share=await display('export')
 await share.$('#body .entry').first().click()
 await share.$('#heading').filter({hasText:'Export walkthrough'}).waitFor()
 await share.p.close()
 assert.deepEqual(messages,[])
 console.log('Eight canvas commands passed · first-use cancel, confirmation, ambiguous choice, review gates, no messages')
 const view=await display('open')
 const click=name=>view.f.getByRole('button',{name,exact:true}).click()
 assert.equal(await view.$('.nodeCaption').count(),await view.$('.node').count())
 await click('Describe nodes')
 await view.$('#body pre').waitFor()
 assert.deepEqual(messages,[])
 await click('Send to Codex')
 await view.$('#dialog').waitFor({state:'hidden'})
 const {ticket,nodes}=JSON.parse(messages[0].slice(messages[0].indexOf('{')))
 assert(nodes.every(n=>n.citation&&!n.excerpt))
 const wrong=await server.rpc('tools/call',{name:'propose_node_descriptions',arguments:{ticket,descriptions:nodes.map(n=>'[Wbad] invented')}})
 assert(wrong.isError)
 const answer=await server.rpc('tools/call',{name:'propose_node_descriptions',
  arguments:{ticket,descriptions:nodes.map(n=>'['+n.citation+'] About '+n.name)}})
 assert(!answer.isError)
 await click('Check descriptions')
 await view.$('.nodeCaption.ai').first().waitFor()
 assert.equal(await view.$('.nodeCaption.ai').count(),nodes.length)
 await click('Describe nodes')
 await click('Review modes')
 await click('Architecture')
 const prompt=await view.$('#body textarea').first().inputValue()
 const review=JSON.parse(prompt.slice(prompt.indexOf('{')))
 await view.$('#body textarea').last().fill(JSON.stringify({ticket:review.ticket,captions:review.nodes.map(n=>'['+n.citation+'] New idea'),layout:'Place left',tour:'',hypothesis:''}))
 await click('Preview proposal')
 await click('Apply session captions')
 await view.$('.nodeCaption.ai').filter({hasText:'New idea'}).first().waitFor()
 await click('Describe nodes')
 await click('Undo review')
 await view.$('.nodeCaption.ai').filter({hasText:'About'}).first().waitFor()
 await view.p.close()
 writeFileSync(join(root,'repeat.py'),'for n in range(25):\n    value = n + 2\n')
 data.open=await open('debug','repeat.py')
 const playback=await app(760)
 await playback.f.getByRole('button',{name:'Approve and run'}).click()
 const next=playback.f.getByRole('button',{name:'Next event'})
 await next.waitFor()
 await next.hover()
 await playback.p.mouse.down()
 await playback.$('.reading').filter({hasText:/^([4-9]|\d{2}) \/ /}).waitFor()
 await playback.p.mouse.up()
 await playback.p.waitForTimeout(100)
 const stopped=await playback.$('.reading').innerText()
 await playback.p.waitForTimeout(500)
 assert.equal(await playback.$('.reading').innerText(),stopped)
 await playback.p.close()
 console.log('Delayed map input lock, reviewed node descriptions and hold-to-step passed')
}
