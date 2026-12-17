import assert from 'node:assert/strict'
import {mkdirSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'

export function fixture(root){
 mkdirSync(join(root,'ui'),{recursive:true})
 const files={
  'index.html':'<link rel="stylesheet" href="./ui/cart.css"><script src="./start.js"></script>',
  'start.js':"import Checkout from './ui/Checkout'; throw Error('DO_NOT_RUN')",
  'ui/Checkout.tsx':`import {useState} from "react"
import Pay from "./Pay"
import {order as submit} from "../api"
import "./cart.css"
export default function Checkout(){
 const [total, setTotal] = useState(4)
 const confirm = () => submit(total)
 return <Pay className="cart" amount={total} onClick={confirm}/>
}`,
  'ui/Pay.jsx':'export default function Pay(props){return <button onClick={props.onClick}/>}',
  'ui/cart.css':'.cart {display:flex}',
  'api.ts':'export function order(total: number){return fetch("/api/orders")}\nexport function dynamic(url:string){return fetch(url)}',
  '.env.ts':'PRIVATE'
 }
 for(const [path,code] of Object.entries(files))writeFileSync(join(root,path),code)
}

export async function testWeb(app,root,messages){
 const {p,f,$}=await app(1060)
 const click=name=>f.getByRole('button',{name,exact:true}).click()
 const card=name=>$('#results .node').filter({has:f.getByText(name,{exact:true})})
 const here=name=>$('#context strong').filter({hasText:name}).waitFor()
 const capture=async name=>{if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,name+'.png')})}
 await click('Explore web')
 await here('index.html')
 assert.equal(await $('.webPicker option').count(),6)
 await card('start.js').click()
 await here('start.js')
 await card('Checkout.tsx').click()
 await here('Checkout.tsx')
 await card('Checkout').click()
 await here('Checkout')
 await card('confirm').waitFor()
 await card('.cart').waitFor()
 await card('Pay').waitFor()
 await capture('web')
 await $('#context .tool').click()
 await $('.webSite').filter({hasText:'handles · onClick'}).waitFor()
 assert.match(await $('#body').innerText(),/Checkout.tsx · L8/)
 assert.doesNotMatch(await $('#body').innerText(),/PRIVATE|DO_NOT_RUN/)
 await click('Follow confirm')
 await here('confirm')
 await card('order').click()
 await here('order')
 await card('/api/orders').waitFor()
 await capture('api')
 await $('.webLink').filter({hasText:'requests'}).click()
 await $('.webSite pre').filter({hasText:'fetch("/api/orders")'}).waitFor()
 await click('Close')
 assert.equal(messages.length,0)
 console.log('M11 checkout passed · HTML, JavaScript, TSX, JSX, CSS, typed handler and literal endpoint')

 await p.setViewportSize({width:320,height:780})
 await click('List functions and files')
 await $('#query').fill('api.ts')
 await $('#query').press('Enter')
 await here('api.ts')
 await card('dynamic').press('Enter')
 await here('dynamic')
 await card('requests').press('Enter')
 await $('.webSite').filter({hasText:'Unresolved'}).waitFor()
 assert.equal(await $('.webGroup button').count(),0)
 await click('Close')
 await $('.webPicker').selectOption({label:'ui/cart.css'})
 await here('cart.css')
 await card('.cart').press('Enter')
 await here('.cart')
 assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth))
 await capture('compact')
 await card('Checkout').press('Enter')
 await card('confirm').press('Enter')
 await card('order').press('Enter')
 await card('/api/orders').waitFor()
 console.log('M11 uncertain passed · dynamic request, linked class, keyboard and 320 px List')

 writeFileSync(join(root,'api.ts'),'export function order(){return fetch("/api/confirm")}')
 await card('/api/orders').click()
 await $('#notice').filter({hasText:'Web files changed'}).waitFor()
 await click('Reload web')
 await here('index.html')
 await click('← Back')
 await $('#context').filter({hasText:'Explore web'}).waitFor()
 await click('Forward →')
 await here('index.html')
 await $('.webPicker').selectOption({label:'api.ts'})
 await card('order').click()
 await card('/api/confirm').waitFor()
 assert.doesNotMatch(await $('#results').innerText(),/api\/orders/)
 assert.equal(messages.length,0)
 writeFileSync(join(root,'shop.py'),'def checkout(): return 42\n')
 await $('#refresh').click()
 await card('shop.checkout').waitFor()
 await click('Project')
 await card('ui').press('Enter')
 await card('Checkout.tsx').click()
 await click('Inspect web links')
 await here('Checkout.tsx')
 await card('Checkout').waitFor()
 await p.close()
 console.log('M11 refresh passed · stale web evidence refused, endpoint updated, mixed project navigation')
}
