import assert from 'node:assert/strict'
import {join} from 'node:path'
import {geometry} from './graph-browser.mjs'

export async function testLayout(app,messages){
 for(const width of [1230,320]){
  const {p,$}=await app(width)
  const capture=async name=>{
   if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,name+width+'.png')})
  }
  const direction=$('#direction')
  const fee=$('.tile').filter({hasText:'parcel.fee'}).first()
  const wait=()=>p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
  const pick=async mode=>{await direction.selectOption(mode);await wait();await $('#fit').click();await wait()}
  const coords=()=>fee.evaluate(n=>[n.offsetLeft,n.offsetTop])
  const orientation=()=>$('.wire.calls').first().evaluate(path=>{
   const a=path.getPointAtLength(0),b=path.getPointAtLength(3)
   return Math.abs(a.x-b.x)>Math.abs(a.y-b.y)?'horizontal':'vertical'
  })
  assert.equal(await direction.inputValue(),'auto')
  for(const mode of ['horizontal','vertical','radial','auto','free']){
   await pick(mode)
   await capture(mode)
   if(['vertical','horizontal'].includes(mode))assert.equal(await orientation(),mode)
   await geometry($,7)
   assert(await $('body').evaluate(b=>b.scrollWidth<=innerWidth))
  }
  await fee.locator('.node').click()
  await $('#paintTarget').selectOption('all')
  await $('#swatches [value=blue]').click()
  assert.equal(await fee.getAttribute('data-paint'),'blue')
  assert.equal(await $('.wire.calls[data-paint=blue]').count(),2)
  await $('#paintTarget').selectOption({index:3})
  await $('#swatches [value=red]').click()
  assert.equal(await $('.wire[data-paint=red]').count(),1)
  await capture('paint')
  const hit=await $('.wire.calls').first().evaluate(path=>{
   const matrix=path.getScreenCTM()
   for(const at of [.5,.3,.7,.15,.85]){
    const point=path.getPointAtLength(path.getTotalLength()*at).matrixTransform(matrix)
    if(document.elementFromPoint(point.x,point.y)===path.nextElementSibling)return [point.x,point.y]
   }
  })
  assert.ok(hit,'A connector must be directly selectable')
  await p.mouse.click(...hit)
  await $('#swatches [value=violet]').click()
  assert.equal(await $('.wire.calls[data-paint=violet]').count(),1)
  await $('#theme').click()
  await capture('light')
  await $('#theme').click()
  const start=await coords()
  await fee.locator('.node').focus()
  await p.keyboard.press('Shift+ArrowRight')
  assert.equal((await coords())[0],start[0]+40)
  await $('#undoLayout').click()
  assert.deepEqual(await coords(),start)
  await $('#redoLayout').click()
  const box=await fee.boundingBox(),x=box.x+box.width/2,y=box.y+box.height/2
  await p.mouse.move(x,y);await p.mouse.down()
  await p.mouse.move(x-15,y+12,{steps:5});await p.mouse.up()
  await wait()
  const end=await coords()
  assert.ok(end[1]>start[1],JSON.stringify({start,end}))
  await $('#fit').click()
  await geometry($,7)
  const dragFrom=await fee.boundingBox(),occupied=await $('.tile').filter({hasText:'orders.checkout'}).first().boundingBox()
  await p.mouse.move(dragFrom.x+12,dragFrom.y+12)
  await p.mouse.down()
  await p.mouse.move(occupied.x+12,occupied.y+12,{steps:6})
  await p.mouse.up()
  assert.deepEqual(await coords(),end,'Dropping onto another card must revert')
  assert.equal(await $('.blocked').count(),0)
  await $('#arrange').click()
  await $('#refresh').click()
  await wait()
  await fee.waitFor()
  assert.deepEqual(await coords(),end)
  assert.equal(await fee.getAttribute('data-paint'),'blue')
  assert.equal(await $('.wire.calls[data-paint=violet]').count(),1)
  await $('#arrange').click()
  await $('#resetLayout').click()
  assert.equal(await $('.wire[data-paint],.tile[data-paint]').count(),0)
  await p.keyboard.press('Escape')
  assert.equal(await $('#arranger').isVisible(),false)
  await pick('vertical')
  await fee.locator('.node').click()
  await $('.open pre').waitFor()
  await $('#fit').click()
  await geometry($,2)
  await pick('radial')
  await geometry($,2)
  await p.close()
  console.log('Layouts, colors, move, undo, refresh, reset and expanded cards passed at',width)
 }
 assert.deepEqual(messages,[])
}
