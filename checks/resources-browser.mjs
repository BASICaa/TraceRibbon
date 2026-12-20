import assert from 'node:assert/strict'
import {mkdirSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'

const logo=color=>`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect x="0" y="0" width="64" height="64" fill="${color}"/><path d="M12 32 L26 46 L52 17 L44 14 L26 34 L18 26 Z" fill="#ffffff"/></svg>`

export function fixture(root){
 mkdirSync(join(root,'ui'),{recursive:true})
 const files={
  'package.json':'{"dependencies":{"@store/ui":"^4.2.0","icons":"git+https://PRIVATE@registry"}}',
  'ui/tokens.css':':root {--brand:#dc8157}',
  'ui/shop.css':'@import "./tokens.css";\n.checkout{color:var(--brand);background:url(./verified.svg)}\n.receipt{border-color:var(--brand)}',
  'ui/Receipt.tsx':`import {Panel} from "@store/ui"
import "./shop.css"
import check from "./verified.svg"
export class Receipt extends Panel {
 render(){return <img src={check} className="receipt"/>}
}
export function Checkout(){
 const mode = process.env.SHOP_MODE || "PRIVATE"
 return <div className="checkout"><Receipt/></div>
}`,
  'ui/verified.svg':logo('#bb6331'),
  'ui/unsafe.svg':'<svg width="20" height="20" onload="PRIVATE"><script>PRIVATE</script></svg>',
  'index.html':'<img src="./ui/verified.svg"><img src="lost.png"><img src="https://PRIVATE/other.svg">',
  '.env':'SHOP_MODE=PRIVATE'
 }
 for(const [path,code] of Object.entries(files))writeFileSync(join(root,path),code)
}

export async function testResources(app,root,messages){
 const {p,f,$}=await app(1120)
 const click=name=>f.getByRole('button',{name,exact:true}).click()
 const card=name=>$('#results .node').filter({has:f.getByText(name,{exact:true})})
 const here=name=>$('#context strong').filter({hasText:name}).waitFor()
 const capture=async name=>{if(process.env.FP_CAPTURE){
  mkdirSync(process.env.FP_CAPTURE,{recursive:true})
  await p.screenshot({path:join(process.env.FP_CAPTURE,name+'.png')})
 }}
 const choose=async name=>{
  await click('Resources')
  await $('.resourceList .entry').first().waitFor()
  await $('.resourceList .entry').filter({hasText:name}).press('Enter')
  await here(name)
 }
 await here('index.html')
 await click('Project')
 await click('Explore web')
 await here('index.html')
 await click('Resources')
 await $('.resourceList .entry').first().waitFor()
 await capture('resources')
 await $('#body input').fill('token')
 await $('#body input').press('Enter')
 await $('#feedback').filter({hasText:'1 of 1'}).waitFor()
 await $('.resourceList .entry').click()
 await here('--brand')
 await card('.receipt').waitFor()
 await capture('token')
 await card('.receipt').click()
 await card('Receipt').click()
 await here('Receipt')
 await card('@store/ui').click()
 await here('@store/ui')
 assert.match(await $('#context').innerText(),/Declared \^4.2.0/)
 await $('#context .tool').click()
 await $('.webSite').filter({hasText:'extends Panel'}).waitFor()
 await click('Close')
 console.log('M12 tokens passed · searchable token, selector, class, declared package and version')
 await choose('verified.svg')
 await card('Receipt').waitFor()
 await card('.checkout').waitFor()
 const pixel=()=>$('.webThumb').evaluate(e=>Array.from(e.getContext('2d').getImageData(4,4,1,1).data))
 assert.deepEqual(await pixel(),[187,99,49,255])
 await capture('image')
 await choose('unsafe.svg')
 await $('#context').filter({hasText:'Preview blocked'}).waitFor()
 assert.equal(await $('.webThumb').count(),0)
 await $('.webPicker').selectOption({label:'index.html'})
 await card('Image not found').click()
 await $('.webSite').filter({hasText:'No matching image'}).waitFor()
 await click('Close')
 await p.setViewportSize({width:320,height:780})
 await click('List functions and files')
 await choose('SHOP_MODE')
 await card('Checkout').waitFor()
 assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth))
 await capture('key')
 await card('Checkout').press('Enter')
 await here('Checkout')
 await $('#context .tool').click()
 await $('.webSite').filter({hasText:'SHOP_MODE'}).waitFor()
 assert.doesNotMatch(await $('#body').innerText(),/PRIVATE|Lnull/)
 await click('Close')
 console.log('M12 privacy passed · safe SVG pixels, unsafe refused, missing image, 320px key names and source evidence')
 await choose('verified.svg')
 writeFileSync(join(root,'ui/verified.svg'),logo('#235b93'))
 await card('Receipt').click()
 await $('#notice').filter({hasText:'Web files changed'}).waitFor()
 await click('Reload web')
 await here('verified.svg')
 await $('#notice').filter({hasText:'Selection retained'}).waitFor()
 assert.deepEqual(await pixel(),[35,91,147,255])
 assert.equal(messages.length,0)
 await p.close()
 console.log('M12 refresh passed · changed image rejected, reloaded thumbnail updated, no messages')
}
