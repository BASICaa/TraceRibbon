import assert from 'node:assert/strict'
import {join} from 'node:path'

export async function geometry($,expected,fit=true){
 const measured=await $('#viewport').evaluate(view=>{
  const cards=[...view.querySelectorAll('.tile')].map(e=>e.getBoundingClientRect())
  const box=view.getBoundingClientRect()
  const inside=cards.every(r=>r.left>=box.left-1&&r.right<=box.right+1&&r.top>=box.top-1&&r.bottom<=box.bottom+1)
  let gap=Infinity
  for(const [i,a] of cards.entries())for(const b of cards.slice(i+1)){
   gap=Math.min(gap,Math.max(a.left-b.right,b.left-a.right,a.top-b.bottom,b.top-a.bottom))
  }
  const lines=Array.from(view.querySelectorAll('.wire')).map(path=>{
   const matrix=path.getScreenCTM(),length=path.getTotalLength()
   const at=f=>path.getPointAtLength(f*length).matrixTransform(matrix)
   const touches=p=>cards.some(r=>p.x>=r.left-2&&p.x<=r.right+2&&p.y>=r.top-2&&p.y<=r.bottom+2&&
    Math.min(Math.abs(p.x-r.left),Math.abs(p.y-r.top),Math.abs(r.right-p.x),Math.abs(r.bottom-p.y))<=2)
   let clear=true
   for(let i=1;i<40;i++){
    const p=at(i/40)
    if(cards.some(r=>p.x>r.left+1&&p.x<r.right-1&&p.y>r.top+1&&p.y<r.bottom-1))clear=false
   }
   return {connected:touches(at(0))&&touches(at(1)),clear,stroke:getComputedStyle(path).stroke}
  })
  return {inside,gap,lines}
 })
 if(fit)assert.ok(measured.inside,'Fit must show every card')
 assert.ok(measured.gap>=12,'Nodes too close: '+measured.gap)
 assert.equal(measured.lines.length,expected)
 for(const line of measured.lines){
  assert.ok(line.connected,'Floating end of a connector')
  assert.ok(line.clear,'Connector crosses node body')
  assert.notEqual(line.stroke,'none')
 }
}

export async function testGraph(app){
 for(const width of [320,390,775,1230]){
  const {p,f,$}=await app(width)
  const click=name=>f.getByRole('button',{name,exact:true}).click()
  const percent=async()=>parseInt(await $('#zoom').textContent(),10)
  await click('Fit')
  await geometry($,7)
  assert.equal(await $('.wire.calls').count(),2)
  assert.equal(await $('.wire.defines').count(),5)
  const fn=$('.tile[data-shape=function] > .node').first()
  await fn.hover()
  const corners=await fn.evaluate(b=>[getComputedStyle(b.parentElement).borderTopLeftRadius,
   getComputedStyle(b).borderTopLeftRadius,getComputedStyle(b.querySelector('.nodeRole'),':before').content])
  assert.equal(corners[0],corners[1])
  assert.equal(corners[2],'none')
  const start=await percent()
  await click('Zoom in')
  assert.ok(await percent()>start)
  await geometry($,7,false)
  await click('Zoom out')
  assert.equal(await percent(),start)
  await click('Reset to 100%')
  assert.equal(await percent(),100)
  await $('#viewport').focus()
  await p.keyboard.press('+')
  assert.equal(await percent(),120)
  await p.keyboard.press('f')
  await geometry($,7)
  if(width===775){
   await $('#zoom').click()
   await $('#plus').click()
   const frame=await $('#viewport').boundingBox()
   const before=await $('#viewport').evaluate(e=>e.scrollLeft)
   await p.mouse.move(frame.x+8,frame.y+8)
   await p.mouse.down()
   await p.mouse.move(frame.x+80,frame.y+6,{steps:6})
   await p.mouse.up()
   assert.ok(await $('#viewport').evaluate(e=>e.scrollLeft)<before,'Drag should move the scene')
   await $('#viewport').evaluate(e=>e.dispatchEvent(new WheelEvent('wheel',{deltaY:-90,ctrlKey:true,cancelable:true})))
   assert.ok(await percent()>120)
   await $('#fit').click()
   await $('#theme').click()
   if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,'graph-light.png')})
  }
  if(process.env.FP_CAPTURE&&width!==775)await p.screenshot({path:join(process.env.FP_CAPTURE,'graph-'+width+'.png')})
  const original=await percent()
  await $('#results .node').filter({hasText:'parcel.fee'}).click()
  await $('.open pre').waitFor()
  await click('Fit')
  await geometry($,2)
  await click('Impact')
  await $('#extra .branch').first().waitFor()
  await p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
  await geometry($,2)
  await $('#list').click()
  assert.equal(await $('#plus').isVisible(),false)
  await $('#map').click()
  await click('Fit')
  await geometry($,2)
  await p.keyboard.press('Escape')
  await $('.open').waitFor({state:'detached'})
  assert.equal(await percent(),original)
  await geometry($,7)
  await $('.node').filter({hasText:'orders.partner'}).click()
  await $('.wire.unresolved').waitFor({state:'attached'})
  await geometry($,1,false)
  assert.equal(await $('.wire.calls').count(),0)
  await p.close()
 }
 console.log('Graph geometry · fitted cards, seven connected paths, no overlap, zoom buttons, keys, wheel and drag')
 console.log('Graph navigation · 320–1230 px, impact reflow, list, map, Back and unresolved call')
}
