import assert from 'node:assert/strict'
import {writeFileSync} from 'node:fs'
import {join} from 'node:path'

export function fixture(root){
 writeFileSync(join(root,'basket.py'),`from parcel import fee

class Basket:
    def charge(self, prices: list[int], credit: int = 0) -> int:
        """Calculate the delivery fee after applying store credit."""
        amount = 0
        for price in prices:
            if price < 0:
                raise ValueError("Invalid price")
            amount += price
        self.last = amount
        return fee(amount - credit)

class TestDouble:
    def charge(self): return "PRIVATE"
`)
}

// Check the actual elbow positions after layout, including expanded source rows.
async function checkConnections($){
 const result=await $('.outline').evaluate(outline=>{
  const problems=[],near=(a,b)=>Math.abs(a-b)<1
  let arms=0
  for(const node of outline.querySelectorAll('.logicNode')){
   const card=node.querySelector(':scope > .logicRow > .logicStep')
   const elbow=getComputedStyle(card,'::before'),rail=getComputedStyle(node,'::before')
   if(node.parentElement===outline){
    if(elbow.content!=='none'||rail.content!=='none')problems.push('orphan line')
    continue
   }
   arms++
   const r=card.getBoundingClientRect(),box=node.getBoundingClientRect()
   const previous=node.previousElementSibling.getBoundingClientRect()
   if(!near(box.top,previous.bottom)||!near(r.top+parseFloat(elbow.top),box.top)
      ||!near(parseFloat(elbow.bottom),r.height/2)
      ||!near(parseFloat(elbow.left)+parseFloat(elbow.width),0)
      ||parseFloat(elbow.borderBottomWidth)===0)problems.push('detached branch')
   if(node.nextElementSibling){
    if(!near(parseFloat(rail.height),box.height)||rail.left!==elbow.left)problems.push('broken trunk')
   }else if(rail.content!=='none')problems.push('line beyond last child')
  }
  return {arms,problems}
 })
 assert.deepEqual(result.problems,[])
 assert.ok(result.arms>=2)
}

export async function testFunction(app,server,root,messages){
 const {p,f,$}=await app(1000)
 const click=name=>f.getByRole('button',{name,exact:true}).click()
 const title=name=>$('#logic h2').filter({hasText:name}).waitFor()
 const capture=async name=>{
  if(process.env.FP_CAPTURE)await p.screenshot({path:join(process.env.FP_CAPTURE,name+'.png')})
 }
 await $('#query').fill('Basket.charge')
 await $('#results .node').filter({hasText:'basket.Basket.charge'}).press('Enter')
 await $('.open pre').filter({hasText:'amount - credit'}).waitFor()
 await click('Zoom in')
 const zoom=await $('#zoom').textContent()
 await click('Function Canvas')
 await title('basket.Basket.charge')
 await $('.logicStep').filter({hasText:'price < 0'}).click()
 assert.equal(await $('.logicSource .highlight i').textContent(),'8')
 assert.equal(await $('.logicRow[data-kind=Write] code').textContent(),'self.last = amount')
 assert.match(await $('.logicRow[data-kind=Raise]').innerText(),/Each pass.*True/s)
 assert.doesNotMatch(await $('#logic').innerText(),/PRIVATE/)
 await checkConnections($)
 await capture('method')
 await $('.logicRow .tool').filter({hasText:'parcel.fee'}).click()
 await title('parcel.fee')
 assert.deepEqual(await $('.logicRow[data-kind=Return] button code').allTextContents(),['0','6'])
 await $('.logicStep').filter({hasText:'False'}).click()
 assert.equal(await $('.logicSource .highlight i').textContent(),'2')
 assert.match(await $('.origins').innerText(),/fee\(subtotal - credit\)/)
 assert.equal(await $('.logicNode:has(> .logicRow[data-kind=Condition]) > .logicNode').count(),2)
 await checkConnections($)
 await capture('fee')
 await $('.origin').filter({hasText:'orders.checkout'}).click()
 await title('orders.checkout')
 await click('← Back')
 await title('parcel.fee')
 assert.match(await $('.logicStep[aria-pressed=true]').textContent(),/False/)
 await click('← Back')
 await title('basket.Basket.charge')
 assert.equal(await $('.logicSource .highlight i').textContent(),'8')
 await click('← Back')
 await $('.open pre').filter({hasText:'amount - credit'}).waitFor()
 assert.equal(await $('#zoom').textContent(),zoom)
 assert.equal(messages.length,0)
 console.log('M10 logic passed · method, branches, linked call, caller, line citations and preserved camera')

 await click('Project')
 await $('#levels .level[aria-pressed=true]').filter({hasText:'Project'}).waitFor()
 await p.setViewportSize({width:320,height:780})
 await $('#functionView').press('Enter')
 await $('#body input').fill('charge')
 await $('#body .entry').filter({hasText:'basket.Basket.charge'}).press('Enter')
 await title('basket.Basket.charge')
 await $('.logicStep').filter({hasText:'price < 0'}).press('Enter')
 await $('.stepSource').filter({hasText:'price < 0'}).waitFor()
 await checkConnections($)
 await $('.logicRow[data-kind=Raise] button').press('Enter')
 await $('.stepSource').filter({hasText:'Invalid price'}).waitFor()
 assert.equal(await $('.stepSource i').textContent(),'9')
 assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth))
 await checkConnections($)
 await capture('compact')
 await p.keyboard.press('Escape')
 await $('#levels .level[aria-pressed=true]').filter({hasText:'Project'}).waitFor()
 assert.equal(messages.length,0)
 console.log('M10 compact passed · keyboard picker, same-name methods, inline source and Escape at 320px')

 await p.setViewportSize({width:1000,height:900})
 const chooseFee=async page=>{
  await page.$('#functionView').click()
  await page.$('#body input').fill('parcel.fee')
  await page.$('#body .entry').filter({hasText:'parcel.fee'}).click()
  await page.$('#logic h2').filter({hasText:'parcel.fee'}).waitFor()
 }
 const explain=async page=>{
  await page.$('.summaryTools button').last().click()
  await page.$('.summaryPreview').waitFor()
  return page.$('.summaryPreview').textContent()
 }
 const ticket=text=>JSON.parse(text.slice(text.indexOf('{'))).ticket
 const send=(ticket,lines)=>server.rpc('tools/call',{name:'propose_function_summary',arguments:{
  ticket,lines,text:'Returns 0 when the amount reaches 50 and 6 otherwise.'}})
 const rejected=await app(900,'reject')
 await chooseFee(rejected)
 const declined=await explain(rejected)
 await rejected.$('#actions .primary').click()
 await rejected.$('#feedback').filter({hasText:'declined'}).waitFor()
 assert.equal((await send(ticket(declined),[2])).isError,true)
 await rejected.p.close()
 const offline=await app(800,false)
 await chooseFee(offline)
 await explain(offline)
 assert.equal(await offline.$('#actions .primary').count(),0)
 await offline.p.close()

 await chooseFee({$})
 const canceled=await explain({$})
 await click('Cancel')
 assert.equal((await send(ticket(canceled),[2])).isError,true)
 assert.equal(messages.length,0)
 const preview=await explain({$})
 assert.doesNotMatch(preview,/PRIVATE|Basket|subtotal|orders.py|caller/)
 assert.match(preview,/return 0 if amount >= 50 else 6/)
 await click('Send to Codex')
 await $('.summaryTools').filter({hasText:'Check explanation'}).waitFor()
 assert.deepEqual(messages,[preview])
 const id=ticket(preview)
 assert.equal((await send(id,[99])).isError,true)
 assert.ok(!(await send(id,[2])).isError)
 assert.equal((await send(id,[2])).isError,true)
 await click('Check explanation')
 await $('.functionSummary').filter({hasText:'Unverified'}).waitFor()
 await click('Inspect citation at line 2')
 assert.equal(await $('.logicSource .highlight i').textContent(),'2')
 await checkConnections($)
 await capture('summary')
 await $('#theme').click()
 await checkConnections($)
 await capture('light')
 await $('#theme').click()
 await click('Project')
 await $('#levels .level[aria-pressed=true]').filter({hasText:'Project'}).waitFor()
 await chooseFee({$})
 assert.match(await $('.functionSummary').innerText(),/Returns 0/)
 const repeat=await explain({$})
 await click('Send to Codex')
 await $('.summaryTools').filter({hasText:'Check explanation'}).waitFor()
 writeFileSync(join(root,'parcel.py'),'def fee(amount):\n    return 7\n')
 assert.equal((await send(ticket(repeat),[2])).isError,true)
 await click('Check explanation')
 await $('#notice').filter({hasText:'refresh'}).waitFor()
 assert.doesNotMatch(await $('.functionSummary').innerText(),/Returns 0/)
 await click('Refresh')
 await $('#results .node').first().waitFor()
 await chooseFee({$})
 assert.equal(await $('.functionSummary').textContent(),'')
 assert.match(await $('.logicSource').innerText(),/return 7/)
 assert.equal(messages.length,2)
 console.log('M10 summary passed · simulated review, refusal, replay, cited reply, cache, stale response and refresh')
 await p.close()
}
