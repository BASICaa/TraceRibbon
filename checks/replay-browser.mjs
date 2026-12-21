import assert from 'node:assert/strict'
import {runInNewContext} from 'node:vm'
import {readFileSync,mkdirSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'

export function fixture(root){
 mkdirSync(join(root,'shop/billing'),{recursive:true})
 writeFileSync(join(root,'app.py'),'from shop.order import checkout\ncheckout()\n')
 writeFileSync(join(root,'shop/order.py'),`from shop.billing.fees import charge
def checkout():
    charge(20)
    (lambda: 0)()
    charge(0)
`)
 writeFileSync(join(root,'shop/billing/fees.py'),`def charge(amount):
    fee = rate(amount)
    return fee

def rate(amount):
    return 60 / amount
`)
 writeFileSync(join(root,'caught.py'),'try:\n    1 / 0\nexcept ZeroDivisionError:\n    pass\n')
 writeFileSync(join(root,'long.py'),'for n in range(900): pass\n')
}
async function testEvidenceAndRelease(){
 const source=name=>readFileSync(new URL('../explorer/'+name+'.js',import.meta.url),'utf8')
 const target={id:'a',kind:'web',name:'button'},peer={id:'b',kind:'web',name:'save'}
 const choices=[],actions=[],control={},noop=()=>{}
 let pending
 const context={isGodot:()=>false,window:{addEventListener:noop,removeEventListener:noop},document:{createTextNode:noop,addEventListener:noop,removeEventListener:noop},
  $:()=>control,traceMap:null,items:[target,peer],selected:null,current:{op:'web'},projection:{revision:'r',layer:'web'},
  pageEdges:[{source:'a',target:'b',label:'handles',status:'candidate'}],
  sheet:noop,closeWalk:noop,submit:fn=>{pending=fn()},body:{append:noop},actions:{append:b=>actions.push(b)},
  button:(name,fn)=>({name,fn}),el:tag=>{const e={append:noop};if(tag==='input')choices.push(e);return e},
  call:async(_,args)=>{
   if(args.nodes.length===2){
    assert.match(args.nodes[0].fact,/Possible.*save/)
    throw Error('scope_too_large')
   }
   assert.equal(args.nodes.length,1)
   assert.ok(!JSON.stringify(args.nodes).includes('save'))
   context.checked=true
   throw Error('scope_too_large')
  }}
 runInNewContext(source('captions'),context)
 control.onclick()
 await pending
 choices[1].checked=false
 actions.find(b=>b.name==='Update preview').fn()
 await pending
 assert.ok(context.checked)
 const runs=source('runs')
 let tick,finish,position=0
 Object.assign(context,{setTimeout:f=>{tick=f},clearTimeout:noop,dialog:{open:false},outstanding:false})
 runInNewContext(runs.slice(runs.indexOf('function holdStep'),runs.indexOf('let replay=')),context)
 const next={classList:{add:noop,remove:noop},isConnected:true,setPointerCapture:noop}
 context.holdStep(next,async live=>{await new Promise(r=>{finish=r});if(live())position++})
 next.onpointerdown({isPrimary:true,button:0})
 const step=tick()
 next.onpointerup()
 finish()
 await step
 assert.equal(position,0)
 const validate=runInNewContext('('+runs.slice(runs.indexOf('function validateRecording'),runs.indexOf('function showRecording'))+')',context)
 const events='enter:1 enter:2 connect:2 enter:3 connect:3 disconnect:3 emit:1 delivery:2 exit:2 exit:3 exit:1 transition:4'.split(' ').map((s,i)=>({
  kind:s.split(':')[0],instance:Number(s.split(':')[1]),sequence:i+1,line:1,redacted:true,adapter:'godot',path:'probe.gd',parent:i===7?7:null}))
 const fixture={schema:1,run:'a'.repeat(32),snapshot:'50ae5ed888f169808697e4cd4c8d8300b3d69ddcc93f598aa5e2e0d740b541da',events}
 validate(fixture)
 events[0].parent=500
 assert.throws(()=>validate(fixture))
}
export async function testReplay(app,root,messages){
 await testEvidenceAndRelease()
 const {p,f,$}=await app(1180)
 const by=name=>f.getByRole('button',{name,exact:true})
 const click=name=>by(name).click()
 const seek=f.getByRole('slider',{name:'Trace event'})
 const speed=f.getByRole('combobox',{name:'Playback speed'})
 const caption=text=>$('.traceCaption').filter({hasText:text}).waitFor()
 const capture=async name=>{if(process.env.FP_CAPTURE){
  mkdirSync(process.env.FP_CAPTURE,{recursive:true})
  await p.screenshot({path:join(process.env.FP_CAPTURE,name+'.png')})
 }}
 const launch=async file=>{
  await click('Debug')
  await click(file)
  await click('Approve and run')
  await $('.runLocation').waitFor()
  await click('Trace map')
  await $('.traceCaption').waitFor()
 }
 const event=async n=>{
  await $('.reading').filter({hasText:new RegExp('^'+n+' /')}).waitFor()
 }
 const transfer=async text=>{
  await caption(text)
  await $('.traceDot').waitFor()
 }
 await p.emulateMedia({reducedMotion:'no-preference'})
 await click('Debug')
 await click('Open fixture recording')
 const fixture={schema:1,run:'a'.repeat(32),snapshot:'c5e64965608e44c0741607376675b34a3c4197f9f6ba216a8f2450832057425e',events:[]}
 for(let i=1;i<=16;i++)fixture.events.push({sequence:i,redacted:true,adapter:'browser',path:'http-probe.mjs',
  line:1,kind:i%2?'request':'response',parent:i%2?null:i-1,correlation:Math.ceil(i/2)})
 fixture.events.push({sequence:17,redacted:true,kind:'gap'})
 await $('#body input[type=file]').setInputFiles({name:'events.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(fixture))})
 const slider=$('#body input[type=range]')
 await slider.waitFor()
 const advance=by('Next event')
 await advance.click()
 assert.equal(await slider.inputValue(),'2')
 for(const type of ['pointercancel','lostpointercapture','blur','keyup']){
  await advance.focus()
  if(type==='keyup')await p.keyboard.down('Space')
  else{await advance.hover();await p.mouse.down()}
  await p.waitForTimeout(380)
  if(type==='keyup')await p.keyboard.up('Space')
  else{
   if(type==='blur')await $('body').evaluate(()=>window.dispatchEvent(new Event('blur')))
   else await advance.dispatchEvent(type)
   await p.mouse.up()
  }
  const stopped=await slider.inputValue()
  await p.waitForTimeout(370)
  assert.equal(await slider.inputValue(),stopped)
 }
 await slider.press('Home')
 await click('Play')
 await $('#body .webSite span').waitFor()
 await click('Pause')
 await slider.press('End')
 assert.equal(await slider.inputValue(),'17')
 assert.ok(await advance.isDisabled())
 await click('Previous')
 assert.equal(await slider.inputValue(),'16')
 await click('Play')
 await by('Play').waitFor()
 assert.equal(await slider.inputValue(),'17')
 await click('Close')
 await click('Debug')
 await click('Open fixture recording')
 const file=$('#body input[type=file]')
 const send=events=>file.setInputFiles({name:'events.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify({...fixture,events}))})
 for(const events of [
  [{...fixture.events[0],line:99999}],
  [...fixture.events.slice(0,2),{...fixture.events[1],sequence:3,kind:'timeout'}]
 ]){
  await send(events)
  await $('#feedback').filter({hasText:'Unsupported'}).waitFor()
  await $('#feedback').evaluate(e=>e.textContent='')
 }
 await send([...fixture.events.slice(0,2),{sequence:3,kind:'gap',parent:999,redacted:true}])
 await $('#feedback').filter({hasText:'Unsupported'}).waitFor()
 await send(fixture.events.slice(0,2))
 await click('Play')
 assert.ok(await $('#body .webSite span').evaluate(e=>e.getAnimations().length>0))
 await by('Play').waitFor()
 assert.equal(await slider.inputValue(),'2')
 await click('Close')
 await click('Debug')
 await click('Open fixture recording')
 await send(fixture.events.slice(0,3))
 await $('#actions select').selectOption('4')
 await click('Play')
 await by('Play').waitFor()
 assert.equal(await slider.inputValue(),'3')
 await click('Close')
 await $('#arrange').click()
 await $('.tile .node').first().click()
 await $('#annotate').click()
 await $('#body input').fill('Manual note')
 await $('#actions .primary').click()
 await $('#swatches [value=red]').click()
 await $('#arrange').click()
 assert.equal(await $('.tile .authorTag').count(),1)
 await $('#pathGroups').click()
 await $('#body input').first().fill('Manual group')
 await $('.pathOption input').first().check()
 await $('#actions .primary').click()
 await $('#pathOnly').click()
 await launch('app.py')
 assert.equal(await $('#pathFocus').isVisible(),false)
 assert.equal(await $('#pathGroups').isVisible(),false)
 assert.equal(await $('#mapViews').isVisible(),false)
 assert.equal(await $('#suggestLayout').isVisible(),false)
 assert.equal(await $('.onPath,.pathHidden,.offPath').count(),0)
 assert.equal(await $('#mapNotes').isVisible(),false)
 assert.equal(await $('#results .authorTag,#results [data-paint],.wire[data-weight]').count(),0)
 await caption('Failure')
 const failure=Number(await seek.inputValue())
 await click('Restart')
 await event(1)
 await click('Step into')
 await caption('app.py → shop.order.checkout')
 await click('Step into')
 await caption('checkout → shop.billing.fees.charge')
 await speed.selectOption('0.5')
 await click('Play')
 await transfer('checkout → shop.billing.fees.charge')
 const dot=$('.traceDot')
 const start=await dot.getAttribute('cx')
 await p.waitForTimeout(500)
 assert.notEqual(await dot.getAttribute('cx'),start)
 await click('Pause')
 const frozen=await dot.getAttribute('cx')
 await p.waitForTimeout(240)
 assert.equal(await dot.getAttribute('cx'),frozen)
 await capture('call')
 await click('Step into')
 await caption('charge → shop.billing.fees.rate')
 await speed.selectOption('1')
 await click('Play')
 await transfer('rate → shop.billing.fees.charge')
 await click('Pause')
 assert.equal(await $('.wire.travel').getAttribute('marker-start'),'url(#arrow)')
 await capture('return')
 await click('Step out')
 await caption('shop.billing.fees.charge')
 await click('Areas')
 await $('.card.folder.anchor').waitFor()
 assert.match(await $('.card.folder.anchor').innerText(),/shop\/billing/)
 await click('Follow')
 await click('Zoom in')
 const camera=()=>$('#viewport').evaluate(e=>[e.scrollLeft,e.scrollTop])
 const fixed=await camera()
 await speed.selectOption('4')
 await click('Play')
 await caption('Unmapped event')
 await by('Play').waitFor()
 await click('Play')
 await caption('Failure')
 await by('Play').waitFor()
 assert.equal(Number(await seek.inputValue()),failure)
 assert.deepEqual(await camera(),fixed)
 await capture('failure')
 await click('Fixed')
 await $('.card.folder.anchor .node').press('Enter')
 await $('.card.raised').waitFor()
 await click('View source')
 await $('.runLine.raised').filter({hasText:'60 / amount'}).waitFor()
 console.log('M13 play passed · measured call travel, paused position, return direction, nested areas, fixed camera and failure')

 await p.emulateMedia({reducedMotion:'reduce'})
 await p.setViewportSize({width:320,height:820})
 await by('Trace map').press('Enter')
 await $('.motionHint').filter({hasText:'Reduced motion'}).waitFor()
 await seek.press('Home')
 await event(1)
 await seek.press('ArrowRight')
 await event(2)
 await by('Step into').press('Enter')
 await caption('app.py → shop.order.checkout')
 await speed.selectOption('0.25')
 await by('Play').press('Enter')
 await $('.wire.travel').waitFor()
 await p.waitForTimeout(150)
 assert.equal(await $('.traceDot').count(),0)
 await speed.selectOption('4')
 await caption('Unmapped event')
 await by('Play').waitFor()
 assert.equal(await $('.traceDot').count(),0)
 assert.equal(await $('.wire.travel').count(),0)
 assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth))
 await capture('gap')
 await click('Jump to failure')
 await caption('Failure')
 assert.equal(Number(await seek.inputValue()),failure)
 await click('Exit replay')
 await $('.traceCaption').waitFor({state:'detached'})
 await launch('caught.py')
 await speed.selectOption('4')
 await click('Play')
 await caption('exception')
 await by('Play').waitFor()
 assert.match(await $('.runLocation').innerText(),/ZeroDivisionError/)
 await f.getByRole('checkbox',{name:'Pause on exception'}).uncheck()
 await click('Restart')
 await event(1)
 const log=await $('.traceCaption').evaluateHandle(element=>{
  const events=[]
  const observer=new MutationObserver(()=>events.push(element.querySelector('strong').textContent))
  observer.observe(element,{childList:true})
  return {events,observer}
 })
 await click('Play')
 await caption('return')
 await by('Play').waitFor()
 const labels=await log.evaluate(({events,observer})=>{observer.disconnect();return events})
 assert.ok(labels.includes('exception')&&labels.indexOf('resume')>labels.indexOf('exception'),labels.join(','))
 await log.dispose()
 await click('Exit replay')
 console.log('M13 motion passed · keyboard scrub, 320px gap, reduced motion and failure identity')
 await launch('long.py')
 await $('#replay .warning').filter({hasText:'Trace incomplete'}).waitFor()
 await seek.press('End')
 await event(499)
 await $('#replay .warning').filter({hasText:'limit at event 500'}).waitFor()
 await caption('Trace ends here')
 writeFileSync(join(root,'long.py'),'pass\n')
 await click('Restart')
 await $('#notice').filter({hasText:'Source changed'}).waitFor()
 assert.ok(await $('#replay').isHidden())
 assert.equal(await $('.traceDot').count(),0)
 assert.equal(messages.length,0)
 await p.close()
 if(p.video())await p.video().saveAs(join(process.env.FP_CAPTURE,'playback.webm'))
 console.log('M13 recovery passed · clipped tail, stale file refused and playback cleared')
}
