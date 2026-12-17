import assert from 'node:assert/strict'
import {mkdirSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'

const code='from services.charge import fee\ndef quote(v): return fee(v)\n'
export function fixture(root){
 for(const path of ['ui/checkout','services','node_modules','ui/checkout/.env'])
  mkdirSync(join(root,path),{recursive:true})
 for(const [file,text] of Object.entries({
  'ui/checkout/page.py':code+'def confirm(v): return fee(v)\n',
  'services/charge.py':'def fee(v): return v + 1\n',
  'ui/checkout/Cart.tsx':'PRIVATE',
  'ui/checkout/theme.css':'PRIVATE',
  'ui/checkout/logo.svg':'<svg onload="throw 1">PRIVATE</svg>',
  'ui/checkout/.env/private.js':'PRIVATE',
  'node_modules/ignored.js':'PRIVATE'
 }))writeFileSync(join(root,file),text)
}

export async function testNested(app,root,messages){
 const {p,f,$}=await app(940)
 const click=name=>f.getByRole('button',{name,exact:true}).click()
 const card=name=>$('#results .node').filter({has: f.getByText(name,{exact:true})})
 const here=name=>$('#trail .here').filter({hasText:name}).waitFor()
 const capture=async name=>{
  if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,name+'.png')})
 }
 const camera=async()=>[await $('#zoom').textContent(),...await $('#viewport').evaluate(v=>[v.scrollLeft,v.scrollTop])]
 await click('Project')
 await card('ui').click()
 assert.equal(await card('ui').getAttribute('aria-pressed'),'true')
 await capture('project')
 await click('Open folder')
 await here('ui')
 await card('checkout').dblclick()
 await here('checkout')
 assert.deepEqual(await $('#trail button').allTextContents(),['Project','ui'])
 assert.equal(await $('.boundary').count(),1)
 assert.match(await $('.boundary').innerText(),/services.*Outside/s)
 assert.equal(await $('.bundle:visible').textContent(),'2')
 assert.equal(await $('.wire.calls').count(),1)
 assert.doesNotMatch(await $('#results').innerText(),/PRIVATE|private.js|ignored.js/)
 await capture('checkout')
 await $('.bundle').click()
 await $('#body .entry').nth(1).waitFor()
 const evidence=await $('#body .entry').allTextContents()
 assert.equal(evidence.length,2)
 assert.match(evidence.join(' '),/quote.*fee.*services\/charge.py.*page.py · L2/)
 assert.match(evidence.join(' '),/confirm.*fee.*services\/charge.py.*page.py · L3/)
 await $('#body .entry').first().click()
 await $('.open pre').filter({hasText:'return fee(v)'}).waitFor()
 await click('← Back')
 await here('checkout')
 console.log('M9 nested passed · checkout, one numbered edge, two distinct call sites and inline code')

 await $('#levels input').uncheck()
 await click('Reset to 100%')
 for(let i=0;i<4;i++)await click('Zoom in')
 await $('.boundary').click()
 const saved=await camera()
 assert.ok(saved.slice(1).some(n=>n>0))
 await click('Go to folder')
 await here('services')
 await card('services/charge.py').waitFor()
 assert.deepEqual(await $('#trail button').allTextContents(),['Project'])
 await click('← Back')
 await here('checkout')
 assert.deepEqual(await camera(),saved)
 assert.equal(await $('.boundary').getAttribute('aria-pressed'),'true')
 assert.ok(await $('.boundary').evaluate(e=>e===document.activeElement))
 await click('Return to ui')
 await here('ui')
 assert.equal(await card('checkout').getAttribute('aria-pressed'),'true')
 await click('List functions and files')
 await p.setViewportSize({width:320,height:800})
 await card('checkout').press('Enter')
 await here('checkout')
 await card('Cart.tsx').press('Space')
 await $('#context').filter({hasText:'Filename only'}).waitFor()
 assert.equal(await $('.open,#dialog[open]').count(),0)
 assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth))
 await capture('list')
 await click('Calls · 1')
 await $('#body').getByRole('button',{name:/ui\/checkout\/page.py .*services/}).click()
 await $('#body .entry').nth(1).waitFor()
 await click('Close')
 assert.equal(messages.length,0)
 console.log('M9 return passed · boundary, exact camera, focus, breadcrumbs, keyboard List and metadata only')

 writeFileSync(join(root,'ui/checkout/page.py'),code)
 await click('Calls · 1')
 await $('#feedback').filter({hasText:'Source changed'}).waitFor()
 assert.equal(await $('#body .entry').count(),0)
 await click('Close')
 await click('Refresh')
 await $('#trail').filter({hasNotText:'checkout'}).waitFor({state:'attached'})
 await click('Project')
 await card('ui').press('Enter')
 await here('ui')
 await card('checkout').press('Enter')
 await here('checkout')
 await click('Calls · 1')
 await $('#body').getByRole('button',{name:/services .*1 call/}).click()
 await $('#body .entry').filter({hasText:'quote'}).waitFor()
 assert.equal(await $('#body .entry').count(),1)
 assert.equal(messages.length,0)
 await p.close()
 console.log('M9 refresh passed · blocked old evidence and recovered with one call')
}
