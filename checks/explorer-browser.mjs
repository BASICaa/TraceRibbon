// Real packaged MCP process. Only the Codex parent frame and message sink are simulated.
import assert from 'node:assert/strict'
import {spawn,execFileSync} from 'node:child_process'
import {createRequire} from 'node:module'
import {join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {testChanges} from './changes-browser.mjs'
import {testRuns} from './runs-browser.mjs'
import {testNavigation} from './navigation-browser.mjs'
import {testWorkspace,testSource} from './interface-browser.mjs'
import {testGraph} from './graph-browser.mjs'
import {rehearse} from './portable-browser.mjs'
import {tmpdir,homedir} from 'node:os'
import {mkdtempSync,cpSync,readFileSync,writeFileSync,rmSync,appendFileSync} from 'node:fs'
import {createInterface} from 'node:readline'
import {once} from 'node:events'
const require=createRequire(import.meta.url)
let pw
try{pw=require('playwright')}catch{pw=require(join(homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const python=process.argv[2]||'python'
const tmp=mkdtempSync(join(tmpdir(),'fp-explorer-')), root=join(tmp,'Shop'), dest=join(tmp,'plugin')
const web=process.argv[3]==='--web'
const resources=process.argv[3]==='--resources'
const replay=process.argv[3]==='--replay'
const values=process.argv[3]==='--values'
const adapters=process.argv[3]==='--adapters'
const studio=process.argv[3]==='--studio'
const godot=process.argv[3]==='--godot'
const performanceRun=process.argv[3]==='--performance'
if(performanceRun)(await import('./performance-browser.mjs')).fixture(root)
else if(godot)(await import('./godot-browser.mjs')).fixture(root)
else if(adapters)(await import('./adapters-browser.mjs')).fixture(root)
else if(values)(await import('./values-browser.mjs')).fixture(root)
else if(replay)(await import('./replay-browser.mjs')).fixture(root)
else if(resources)(await import('./resources-browser.mjs')).fixture(root)
else if(web)(await import('./web-browser.mjs')).fixture(root)
else if(studio){
 // Only the four sample sources, even if a developer has a private map in the example.
 for(const file of ['orders.py','parcel.py','parking.py','test_delivery.py'])
  cpSync(join('examples/Shop',file),join(root,file))
}else cpSync('study/fixtures/delivery',root,{recursive:true})
const commands=godot||process.argv[3]==='--commands'
const nested=process.argv[3]==='--nested'
const functions=process.argv[3]==='--function'
const errors=[],messages=[]
let browser,server
function launch(){
 const cfg=JSON.parse(readFileSync(join(dest,'mcp.json'),'utf8')).mcpServers['flowpilot-explorer']
 assert.equal(cfg.command,'python')
 const child=spawn(python,cfg.args.map(a=>a.replace('$'+'{PLUGIN_ROOT}',dest)),{cwd:dest,windowsHide:true})
 child.stderr.on('data',d=>{if(process.env.DEBUG)process.stderr.write(d)})
 const pending=new Map()
 let seq=0
 createInterface({input:child.stdout}).on('line',line=>{
   const msg=JSON.parse(line)
   pending.get(msg.id)?.(msg);pending.delete(msg.id)
 })
 function rpc(method,params,notify=false){
   const id=++seq
   child.stdin.write(JSON.stringify({jsonrpc:'2.0',...notify?{}:{id},method,params})+'\n')
   if(notify)return
   return new Promise((ok,no)=>{
     const timer=setTimeout(()=>no(Error('No MCP response to '+method)),method==='initialize'?30000:10000)
     pending.set(id,m=>{clearTimeout(timer);m.error?no(Error(m.error.message)):ok(m.result)})
   })
 }
 return {rpc,async stop(){child.stdin.end();if(child.exitCode===null)await once(child,'close')}}
}
async function start(){
 server=launch()
 const {rpc}=server
 await rpc('initialize',{protocolVersion:'2025-06-18',capabilities:{},clientInfo:{name:'test',version:'1'}})
 rpc('notifications/initialized',{},true)
 const {tools}=await rpc('tools/list',{})
 const uri=tools.find(t=>t.name==='open_map')._meta.ui.resourceUri
 assert.deepEqual(tools.find(t=>t.name==='map_action')._meta.ui.visibility,['app'])
 const html=(await rpc('resources/read',{uri})).contents[0].text
 const open=await rpc('tools/call',{name:'open_map',arguments:commands?{workspace:root}:{}})
 assert.ok(commands?open._meta?.explorer?.confirm===root:open._meta?.explorer?.map,JSON.stringify(open.content))
 assert.ok(!JSON.stringify(open.content).includes('token'))
 const bad=await rpc('tools/call',{name:'map_action',arguments:{operation:'inspect',args:{},version:{},token:'wrong'}})
 assert.equal(bad.isError,true)
 return {open,html}
}
async function app(w,send=true){
 const operations=[]
 const recordVideo=replay&&process.env.FP_CAPTURE?{dir:tmp,size:{width:w,height:900}}:undefined
 const p=await browser.newPage({viewport:{width:w,height:900},reducedMotion:'reduce',recordVideo})
 p.setDefaultTimeout(5000)
 p.on('pageerror',e=>errors.push(e.message))
 p.on('request',req=>errors.push('unexpected network'))
 await p.exposeFunction('bridge',async m=>{
   if(m.method==='tools/call'){
    operations.push(m.params.arguments.operation)
    const result=await server.rpc(m.method,m.params)
    assert.doesNotMatch(JSON.stringify(result.content),/subtotal|PRIVATE|def fee/)
    if(resources)assert.doesNotMatch(JSON.stringify(result),/PRIVATE|onclick=|<svg|onload=/)
    return result
   }
   if(m.method==='ui/message'){if(send==='reject')return {isError:true};messages.push(m.params.content[0].text);return {}}
   throw Error(m.method)
 })
 await p.setContent('<style>body{margin:0}iframe{border:0;width:100%;height:100vh;display:block}</style>')
 await p.evaluate(({html,open,send})=>{
  const frame=document.createElement('iframe')
  const respond=data=>frame.contentWindow.postMessage({jsonrpc:'2.0',...data},'*')
  window.addEventListener('message',async e=>{
   const m=e.data
   if(m.method==='ui/initialize')respond({id:m.id,result:{protocolVersion:'2026-01-26',hostCapabilities:send?{message:{text:{}}}:{}}})
   else if(m.method==='ui/notifications/initialized')respond({method:'ui/notifications/tool-result',params:open})
   else respond({id:m.id,result:await window.bridge(m)})
  })
  frame.srcdoc=html; document.body.append(frame)
 },{...data,send})
 const f=p.frameLocator('iframe'), $=q=>f.locator(q)
 if(openPending())await $('#dialog[open]').waitFor()
 else await $('#results .node').first().waitFor()
 function openPending(){return data.open._meta.explorer.confirm}
 return {p,f,$,operations}
}
let data
try{
 if(functions)(await import('./function-browser.mjs')).fixture(root)
 if(nested)(await import('./nested-browser.mjs')).fixture(root)
 if(commands)execFileSync(python,['-B','-c','import sys; from flowpilot_core.bundle import build; build(None, sys.argv[1], universal=True)',dest])
 else execFileSync(python,['-B','-m','flowpilot_core.bundle',root,dest])
 data=await start()
 browser=await pw.chromium.launch({channel:process.env.STUDY_BROWSER||'msedge',headless:true})
 if(performanceRun){
  const {measure}=await import('./performance-browser.mjs')
  const paths=[process.cwd(),join(homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules')]
  await measure(app,browser.version(),require(require.resolve('playwright/package.json',{paths})).version)
 }else if(godot){
  const {testGodot}=await import('./godot-browser.mjs')
  await testGodot(app,root,messages,async target=>{
   data.open=await server.rpc('tools/call',{name:'open_map',arguments:{workspace:root,command:'open',target}})
  })
 }else if(commands){
  const {testCommands}=await import('./commands-browser.mjs')
  await testCommands(app,server,data,root,messages)
 }else if(process.argv[3]==='--layout'){
  const {testLayout}=await import('./layout-browser.mjs')
  await testLayout(app,messages,async()=>{
   await server.stop()
   data=await start()
  },root,args=>server.rpc('tools/call',{name:'propose_arrangement',arguments:args}))
 }else if(studio){
  const {testStudio}=await import('./studio-browser.mjs')
  await testStudio(app,root,messages)
 }else if(adapters){
  const {testAdapters}=await import('./adapters-browser.mjs')
  await testAdapters(app,root,messages)
 }else if(values){
  const {testValues}=await import('./values-browser.mjs')
  await testValues(app,root,messages)
 }else if(replay){
  const {testReplay}=await import('./replay-browser.mjs')
  await testReplay(app,root,messages)
 }else if(resources){
  const {testResources}=await import('./resources-browser.mjs')
  await testResources(app,root,messages)
 }else if(web){
  const {testWeb}=await import('./web-browser.mjs')
  await testWeb(app,root,messages)
 }else if(functions){
  const {testFunction}=await import('./function-browser.mjs')
  await testFunction(app,server,root,messages)
 }else if(nested){
  const {testNested}=await import('./nested-browser.mjs')
  await testNested(app,root,messages)
 }else if(process.argv[3]==='--changes')await testChanges(app,root,messages,browser,async()=>{
  data.open=await server.rpc('tools/call',{name:'open_map',arguments:{}})
 })
 else await existingJourneys()
 assert.deepEqual(errors,[])
}finally{
 await browser?.close()
 await server?.stop()
 rmSync(tmp,{recursive:true,force:true,maxRetries:8,retryDelay:150})
}

async function existingJourneys(){
 await testGraph(app)
 for(const w of [320,390,775,1230]){
  const {p,f,$}=await app(w)
  if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,'map-'+w+'.png')})
  await testWorkspace(p,$,w)
  await $('#query').fill('fee')
  await $('#results .node').filter({hasText:'parcel.fee'}).waitFor()
  await $('#results .node').filter({hasText:'parcel.fee'}).press('Enter')
  await $('.open pre').waitFor()
  if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,'source-'+w+'.png')})
  await testSource($,w)
  assert.match(await $('.open pre').innerText(),/def fee/)
  await $('.branch').filter({hasText:'checkout'}).click()
  await $('.open pre').filter({hasText:'def checkout'}).waitFor()
  assert.equal(await $('body').evaluate(b=>b.scrollWidth<=b.clientWidth),true)
  if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,'explorer-'+w+'.png')})
  await $('#focus button').first().click()
  await $('.open pre').filter({hasText:'def fee'}).waitFor()
  await p.keyboard.press('Escape')
  await $('.open').waitFor({state:'detached'})
  assert.equal(await $('#query').inputValue(),'fee')
  assert.match(await $('body').evaluate(b=>b.ownerDocument.activeElement.textContent),/parcel.fee/)
  await $('#theme').click()
  await $('#list').click()
  await $('#query').fill('missing-name')
  await $('#pages button').waitFor()
  assert.equal(await $('#blankTitle').innerText(),'No matches')
  assert.ok(await $('#blank').isVisible())
  await $('#pages button').click()
  await $('#results .node').first().waitFor()
  await p.close()
 }
 assert.deepEqual(messages,[])
 console.log('M3 discovery · 320, 390, 775, 1230 px · isolated MCP, inline source, call, keyboard Back and restored query')
 {
  const {p,f,$}=await app(775)
  await $('#results .node').filter({hasText:'parcel.fee'}).click()
  await f.getByRole('button',{name:'Pin',exact:true}).click()
  await $('#scope button').first().waitFor()
  await f.getByRole('button',{name:'Impact',exact:true}).click()
  await $('#extra .branch').filter({hasText:'checkout'}).click()
  await $('.open pre').filter({hasText:'def checkout'}).waitFor()
  assert.match(await $('#scope').innerText(),/parcel.fee/)
  await p.close()
  await server.stop()
  data=await start()
  const reopened=await app(775)
  await reopened.$('#scope button').first().click()
  await reopened.$('.open pre').filter({hasText:'def fee'}).waitFor()
  await reopened.p.close()
  console.log('M3 persistence · impact and reopened pin')
 }
 {
  const {p,f,$}=await app(775)
  const click=name=>f.getByRole('button',{name,exact:true}).click()
  await $('#scope button').first().click()
  await click('Write explanation')
  await $('textarea').fill('PRIVATE_MARKER · یادداشت')
  await click('Save')
  await $('.open .branch').filter({hasText:'PRIVATE_MARKER'}).waitFor()
  await click('Save feature')
  await $('textarea').fill('Delivery threshold')
  await click('Save')
  await $('#features button').waitFor()
  await click('Ask about pins')
  await click('Preview message')
  const preview=await $('#preview').textContent()
  assert.match(preview,/parcel.fee/)
  assert.doesNotMatch(preview,/PRIVATE_MARKER|parking|orders.py/)
  assert.equal(messages.length,0)
  await click('Send to Codex')
  await $('#dialog').waitFor({state:'hidden'})
  assert.deepEqual(messages,[preview])
  await p.close()
  data.open=await server.rpc('tools/call',{name:'open_map',arguments:{}})
  const denied=await app(390,false)
  await denied.f.getByRole('button',{name:'Ask about pins'}).click()
  await denied.f.getByRole('button',{name:'Preview message'}).click()
  await denied.$('#preview').waitFor()
  assert.equal(await denied.f.getByRole('button',{name:'Send to Codex'}).count(),0)
  await denied.p.close()
  console.log('M3 privacy · exact message to simulated sink, unsupported capability, private text excluded')
 }
 {
  const {p,f,$}=await app(775,'reject')
  const click=name=>f.getByRole('button',{name,exact:true}).click()
  await click('Ask about pins')
  await click('Preview message')
  await click('Send to Codex')
  await $('#feedback').filter({hasText:'declined'}).waitFor()
  await click('Cancel')
  assert.equal(messages.length,1)
  await p.close()
 }
 {
  const {p,f,$}=await app(775)
  const click=name=>f.getByRole('button',{name,exact:true}).click()
  await click('Delivery threshold')
  await $('#results .node').filter({hasText:'parcel.fee'}).waitFor()
  await $('#results .node').first().click()
  await click('Ask Codex')
  await click('Preview message')
  await $('#preview').waitFor()
  appendFileSync(join(root,'parcel.py'),'\n# new version\n')
  await click('Send to Codex')
  await $('#feedback').filter({hasText:'changed'}).waitFor()
  assert.equal(messages.length,1)
  await click('Cancel')
  await click('Refresh')
  await $('#stats').filter({hasText:'Revision '+(data.open._meta.explorer.map.version.revision+1)}).waitFor()
  await $('#scope button').first().click()
  await $('.open pre').filter({hasText:'def fee'}).waitFor()
  assert.equal(messages.length,1)
  appendFileSync(join(root,'parcel.py'),'\ndef broken(\n')
  await click('Refresh')
  await $('#scope button').filter({hasText:'missing'}).waitFor()
  assert.equal(await $('#scope button').first().isDisabled(),true)
  assert.equal(await f.getByRole('button',{name:'Ask about pins'}).isDisabled(),true)
  await p.close()
  console.log('M3 recovery · rejected send, stale source blocked, refreshed and reselected')
 }
 cpSync('study/fixtures/delivery/parcel.py',join(root,'parcel.py'))
 data.open=await server.rpc('tools/call',{name:'open_map',arguments:{}})
 {
  const {p,f,$}=await app(775)
  const click=name=>f.getByRole('button',{name,exact:true}).click()
  const fill=async(title,claim,note='')=>{
   await f.getByLabel('Stop title').fill(title)
   await f.getByLabel('What does this code tell us?').fill(claim)
   await f.getByLabel('Why continue or what comes next?').fill('Compare the caller and threshold.')
   await f.getByLabel('Private note (optional)').fill(note)
   await click('Save stop')
   await $('.stop h3').filter({hasText:title}).waitFor()
  }
  await $('#results .node').filter({hasText:'parcel.fee'}).click()
  await $('.open pre').waitFor()
  await click('Tour')
  await click('Use parcel.fee')
  await f.getByLabel('Question',{exact:true}).fill('When is delivery free?')
  await click('Write first stop')
  await fill('Delivery rule','Delivery is free from 50.','PRIVATE_ROUTE')
  await click('Show parcel.fee')
  await $('.stop pre').filter({hasText:'>= 50'}).waitFor()
  await click('Inspect on map')
  await $('.connections .branch').filter({hasText:'checkout'}).click()
  await $('.open pre').filter({hasText:'def checkout'}).waitFor()
  await click('Resume · 1 of 1')
  await $('summary').click()
  await click('Add orders.checkout')
  await fill('The caller','Checkout deducts credit first.')
  await $('summary').click()
  await click('Move earlier')
  await $('.walk .eyebrow').filter({hasText:'1 of 2'}).waitFor()
  await click('Undo')
  await $('.walk .eyebrow').filter({hasText:'2 of 2'}).waitFor()
  await click('Previous stop')
  await click('Edit stop')
  await fill('The threshold','Free delivery starts at 50.','PRIVATE_ROUTE')
  await click('Reader preview')
  await $('.walk .eyebrow').filter({hasText:'Reader preview'}).waitFor()
  assert.doesNotMatch(await $('#dialog').innerText(),/PRIVATE|def fee|Edit stop/)
  await click('Next stop')
  await $('.stop h3').filter({hasText:'The caller'}).waitFor()
  await click('Back to editor')
  await click('Show parcel.fee')
  await $('.stop pre').filter({hasText:'>= 50'}).waitFor()
  if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,'walkthrough.png')})
  await $('summary').click()
  await click('Suggest replacement')
  await click('Send request')
  await $('dialog #heading').filter({hasText:'Waiting for Codex'}).waitFor()
  const msg=messages.at(-1)
  assert.doesNotMatch(msg,/PRIVATE|The threshold|checkout/)
  const {ticket}=JSON.parse(msg.slice(msg.indexOf('{')))
  const propose=source=>server.rpc('tools/call',{name:'propose_walkthrough',arguments:{ticket,
   stops:[{source,title:'Check the amount',claim:'The fee is zero at 50 or more.',why:'Follow the caller.'}]}})
  assert.equal((await propose(2)).isError,true)
  assert.ok(!(await propose(1)).isError)
  await $('dialog #actions button.primary').click()
  await $('.stop h3').filter({hasText:'Check the amount'}).waitFor()
  assert.match(await $('#dialog').innerText(),/The threshold/)
  await click('Accept replacement')
  await $('.private').filter({hasText:'PRIVATE_ROUTE'}).waitFor()
  await click('Undo')
  await $('.stop h3').filter({hasText:'The threshold'}).waitFor()
  await p.close()
  console.log('M4 walkthrough · manual authoring, inline source, detour and resume, reorder, undo, reader isolation and simulated proposal')
 }
 await server.stop()
 data=await start()
 {
  const {p,f,$}=await app(390,false)
  const click=name=>f.getByRole('button',{name,exact:true}).click()
  const resume=async()=>$('dialog .entry').filter({hasText:'When is delivery free?'}).click()
  await click('Tour')
  await resume()
  await $('.stop h3').filter({hasText:'The threshold'}).waitFor()
  assert.match(await $('.private').innerText(),/PRIVATE_ROUTE/)
  const path=join(root,'parcel.py')
  writeFileSync(path,readFileSync(path,'utf8').replace('50','75'))
  await click('Reader preview')
  await $('#feedback').filter({hasText:'changed'}).waitFor()
  await click('Close')
  await click('Refresh')
  await click('Tour · 2 to review')
  await resume()
  await $('.stop .warning').first().waitFor()
  await click('Reader preview')
  await $('#feedback').filter({hasText:'Review changed stops'}).waitFor()
  await click('Show parcel.fee')
  await $('.stop pre').filter({hasText:'>= 75'}).waitFor()
  assert.match(await $('.claim').innerText(),/50/)
  assert.match(await $('.private').innerText(),/PRIVATE_ROUTE/)
  assert.equal(await $('#dialog').evaluate(d=>d.scrollWidth<=d.clientWidth),true)
  if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,'walkthrough-review.png')})
  await click('Edit stop')
  await f.getByLabel('What does this code tell us?').fill('Free delivery starts at 75.')
  await click('Save stop')
  await click('Confirm current evidence')
  await $('#routes').filter({hasText:'1 to review'}).waitFor()
  await click('Next stop')
  await $('.references').filter({hasText:'orders.checkout'}).waitFor()
  await click('Show orders.checkout')
  await $('.stop pre').filter({hasText:'subtotal - credit'}).waitFor()
  await click('Confirm current evidence')
  await $('#routes').filter({hasText:/^Tour$/}).waitFor()
  await click('Reader preview')
  await $('.claim').filter({hasText:'starts at 75'}).waitFor()
  assert.doesNotMatch(await $('#dialog').innerText(),/PRIVATE/)
  await click('Back to editor')
  await click('Previous stop')
  await $('.private').filter({hasText:'PRIVATE_ROUTE'}).waitFor()
  await p.close()
  console.log('M4 recovery · restart and changed rule, dependent caller, stale preview blocked, explicit repairs and preserved private note')
 }
 data.open=await server.rpc('tools/call',{name:'open_map',arguments:{}})
 {
  const {p,f,$}=await app(320)
  const click=name=>f.getByRole('button',{name,exact:true}).click()
  // The missing definition was restored. Intentionally reselect its evidence.
  await $('#scope button').filter({hasText:'needs_review'}).waitFor()
  await click('Unpin parcel.fee')
  await $('#scope button').first().waitFor({state:'detached'})
  await $('#results .node').filter({hasText:'parcel.fee'}).click()
  await $('.open pre').filter({hasText:'def fee'}).waitFor()
  await click('Pin')
  await $('#scope button').filter({hasText:'parcel.fee'}).waitFor()
  await $('#results .node').filter({hasText:'orders.checkout'}).click()
  await $('.open pre').filter({hasText:'def checkout'}).waitFor()
  await click('Pin')
  await $('#scope button').filter({hasText:'orders.checkout'}).waitFor()
  await click('Tour')
  await click('Use 2 current pins')
  await f.getByLabel('Question',{exact:true}).fill('How does credit affect delivery?')
  await click('Preview Codex request')
  const preview=await $('dialog pre').textContent()
  assert.doesNotMatch(preview,/PRIVATE|parking|The threshold/)
  await click('Send request')
  await $('#heading').filter({hasText:'Waiting for Codex'}).waitFor()
  assert.equal(messages.at(-1),preview)
  const {ticket,evidence}=JSON.parse(preview.slice(preview.indexOf('{')))
  assert.deepEqual(evidence.map(x=>x.name),['parcel.fee','orders.checkout'])
  const result=await server.rpc('tools/call',{name:'propose_walkthrough',arguments:{ticket,stops:[
   {title:'Checkout',source:2,supports:[1],claim:'Credit reduces the amount checked.',why:'See the fee rule.'},
   {title:'Delivery',source:1,claim:'The boundary is 75.',why:'Compare the total with this amount.'}
  ]}})
  assert.ok(!result.isError)
  await $('dialog #actions button.primary').click()
  await click('Accept draft')
  await $('#heading').filter({hasText:'How does credit affect delivery?'}).waitFor()
  await $('.stop h3').filter({hasText:'Checkout'}).waitFor()
  assert.match(await $('.stop').innerText(),/Supports · parcel.fee/)
  assert.equal(await $('#dialog').evaluate(d=>d.scrollWidth<=d.clientWidth),true)
  await click('Next stop')
  await $('.stop h3').filter({hasText:'Delivery'}).waitFor()
  await p.close()
  console.log('M4 draft · two pinned excerpts, exact request, staged two-stop proposal and supporting reference at 320 px')
 }
 data.open=await server.rpc('tools/call',{name:'open_map',arguments:{}})
 {
  const {p,f,$}=await app(775,false)
  const click=name=>f.getByRole('button',{name,exact:true}).click()
  await f.getByRole('button',{name:/^Tour/}).click()
  await $('dialog .entry').filter({hasText:'When is delivery free?'}).click()
  await click('Export')
  await click('Select all current stops')
  await click('Review file')
  await $('dialog h3').filter({hasText:'When is delivery free?'}).waitFor()
  assert.doesNotMatch(await $('#dialog').innerText(),/PRIVATE|parcel\.py|orders\.py|def fee/)
  const pending=p.waitForEvent('download')
  await click('Download HTML')
  const download=await pending
  assert.equal(download.suggestedFilename(),'walkthrough.html')
  await download.saveAs(join(tmp,'reader.html'))
  for(const [label,ext] of [['Editable snapshot','flowpilot'],['SVG diagram','svg']]){
   await click('Back to editor')
   await click('Export')
   await click(label)
   await click('Review file')
   await $('dialog #heading').filter({hasText:'Review '+ext.toUpperCase()}).waitFor()
   const saving=p.waitForEvent('download')
   await click('Download '+ext.toUpperCase())
   const asset=await saving
   await asset.saveAs(join(tmp,'one.'+ext))
   const text=readFileSync(join(tmp,'one.'+ext),'utf8')
   assert.match(text,/The threshold/)
   assert.doesNotMatch(text,/PRIVATE|The caller|checkout|parking|orders\.py|parcel\.py|map_action|def fee/)
  }
  await p.close()
 }
 {
  const file=join(tmp,'reader.html')
  const html=readFileSync(file,'utf8')
  assert.doesNotMatch(html,/PRIVATE|parcel\.py|orders\.py|def fee|parking|map_action|subtotal - credit/)
  const context=await browser.newContext({offline:true,viewport:{width:1080,height:760}})
  const p=await context.newPage()
  p.setDefaultTimeout(4500)
  p.on('pageerror',e=>errors.push(e.message))
  p.on('request',req=>{if(req.url()!==pathToFileURL(file).href)errors.push('unexpected reader request')})
  await p.goto(pathToFileURL(file).href)
  assert.match(await p.locator('#claim').innerText(),/starts at 75/)
  if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,'offline-reader.png')})
  await p.keyboard.press('ArrowRight')
  await p.locator('#inspect').click()
  assert.match(await p.locator('#refs').innerText(),/checkout/)
  await p.locator('#other').click()
  assert.match(await p.locator('#refs').innerText(),/fee/)
  await p.locator('#resume').click()
  assert.equal(await p.locator('#title').innerText(),'The caller')
  await p.setViewportSize({width:320,height:680})
  await p.locator('#theme').click()
  await p.locator('#prev').click()
  assert.equal(await p.locator('body').evaluate(b=>b.scrollWidth<=b.clientWidth),true)
  const editor=await context.newPage()
  editor.setDefaultTimeout(4500)
  const editorURL=pathToFileURL(join(dest,'detached.html')).href
  editor.on('pageerror',e=>errors.push(e.message))
  editor.on('request',req=>{if(req.url()!==editorURL)errors.push('unexpected editor request')})
  await editor.goto(editorURL)
  await editor.locator('#file').setInputFiles(join(tmp,'one.flowpilot'))
  const claim=editor.getByLabel('Claim')
  const literal='Updated offline · </script><script>window.injected=true</script>'
  await claim.fill(literal)
  await editor.locator('#file').setInputFiles({name:'invalid.flowpilot',mimeType:'application/json',buffer:Buffer.from('{"format":"unknown"}')})
  await editor.locator('#status').filter({hasText:'Cannot open'}).waitFor()
  assert.equal(await claim.inputValue(),literal)
  for(const [id,ext] of [['save','flowpilot'],['html','html']]){
   const saving=editor.waitForEvent('download')
   await editor.locator('#'+id).click()
   await (await saving).saveAs(join(tmp,'edited.'+ext))
  }
  await editor.reload()
  await editor.locator('#file').setInputFiles(join(tmp,'edited.flowpilot'))
  assert.equal(await claim.inputValue(),literal)
  const copy=await context.newPage()
  copy.setDefaultTimeout(4500)
  await copy.goto(pathToFileURL(join(tmp,'edited.html')).href)
  assert.equal(await copy.locator('#claim').textContent(),literal)
  assert.equal(await copy.evaluate(()=>window.injected),undefined)
  await context.close()
  console.log('M5 detached · selected SVG, snapshot and offline editor round-trip, invalid import and inert reader text')
  console.log('M5 offline · real download in a fresh offline browser, evidence detour and same-stop return')
 }
 await rehearse(browser,python,tmp)
 await testRuns(app,root,messages,async()=>{
  data.open=await server.rpc('tools/call',{name:'open_map',arguments:{}})
 })
 await testNavigation(app,root,messages,async()=>{
  data.open=await server.rpc('tools/call',{name:'open_map',arguments:{}})
 })
}
