import assert from 'node:assert/strict'
import {mkdirSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'

export function fixture(root){
 const files={
  'Shop.sln':'Project("{a}") = "App", "App\\App.csproj", "{app}"\nEndProject\nProject("{b}") = "Domain", "Domain\\Domain.csproj", "{domain}"\nEndProject',
  'App/App.csproj':'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType></PropertyGroup><ItemGroup><ProjectReference Include="../Domain/Domain.csproj"/></ItemGroup></Project>',
  'App/Start.cs':'using Shop.Domain; namespace Shop.App; public class Startup { public IQuote Quote {get;set;} }',
  'Domain/Domain.csproj':'<Project Sdk="Microsoft.NET.Sdk"/>',
  'Domain/Quote.cs':`namespace Shop.Domain;
public class PriceRule {}
public interface IQuote { decimal Fee(Order order); }
public class DeliveryQuote : PriceRule, IQuote {
    public decimal Fee(Order order) => order.Total >= 50 ? 0 : 6;
}`,
  'Domain/Order.cs':'namespace Shop.Domain; public record Order(decimal Total);',
  'Domain/obj/Temporary.cs':'class PRIVATE {}',
  'Cart.vue':`<template>
 <ReceiptCard class="price" @click="save" />
 <component :is="PRIVATE" />
</template>
<script setup lang="ts">
import ReceiptCard from './ReceiptCard.vue'
const save = () => fetch('/api/orders')
</script>
<style scoped>.price{color:var(--brand)} :root{--brand:red}</style>`,
  'ReceiptCard.vue':'<template><button>Receipt</button></template>'
 }
 for(const folder of ['App','Domain/obj'])mkdirSync(join(root,folder),{recursive:true})
 for(const [name,source] of Object.entries(files))writeFileSync(join(root,name),source)
}

export async function testAdapters(app,root,messages){
 const {p,f,$}=await app(1120)
 const click=name=>f.getByRole('button',{name,exact:true}).click()
 const card=name=>$('#results .node').filter({has:f.getByText(name,{exact:true})})
 const here=name=>$('#context strong').filter({hasText:name}).waitFor()
 const capture=async name=>{
  assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth))
  if(process.env.FP_CAPTURE){
   mkdirSync(process.env.FP_CAPTURE,{recursive:true})
   await p.screenshot({path:join(process.env.FP_CAPTURE,name+'.png')})
  }
 }
 await here('App.csproj')
 await click('Project')
 await click('Explore .NET')
 await click('Coverage')
 assert.match(await $('#body').innerText(),/Roslyn/)
 await click('Close')
 await here('Shop.sln')
 await card('App.csproj').click()
 await here('App.csproj')
 await card('Domain.csproj').click()
 await here('Domain.csproj')
 assert.match(await $('#context').innerText(),/class library/)
 await card('Quote.cs').click()
 await card('DeliveryQuote').click()
 await here('DeliveryQuote')
 for(const name of ['Order','IQuote','PriceRule'])await card(name).waitFor()
 await capture('library')
 await $('.webLink').filter({hasText:'implements'}).click()
 await $('.webSite').filter({hasText:'Quote.cs · L4'}).waitFor()
 await click('Follow IQuote')
 await here('IQuote')
 await card('Order').click()
 await here('Order')
 assert.match(await $('#context').innerText(),/record/)
 await card('DeliveryQuote').click()
 await here('DeliveryQuote')
 assert.doesNotMatch(await $('body').innerText(),/PRIVATE/)
 console.log('M15 dotnet passed · solution, project reference, class library, model, base class and interface evidence')

 const file=join(root,'Domain/Other.cs')
 writeFileSync(file,'namespace Shop.Domain; public class Order {}')
 await card('Order').click()
 await $('#notice').filter({hasText:'.NET files changed'}).waitFor()
 await click('Reload .NET')
 await here('DeliveryQuote')
 await $('#notice').filter({hasText:'Selection retained'}).waitFor()
 const openType=async()=>{
  await click('C# types')
  await $('.resourceList .entry').filter({hasText:'DeliveryQuote'}).click()
  await here('DeliveryQuote')
 }
 await openType()
 await card('Ambiguous · Order').click()
 await $('#body').filter({hasText:'Multiple local declarations match'}).waitFor()
 assert.equal(await $('.webGroup button:not(.webSite button)').count(),0)
 await capture('ambiguous')
 await click('Close')
 writeFileSync(file,'namespace Shop.Domain; public class Invoice {}')
 await click('Reload .NET')
 await here('DeliveryQuote')
 await $('#notice').filter({hasText:'Selection retained'}).waitFor()
 await openType()
 await card('Order').waitFor()
 assert.equal(await card('Ambiguous · Order').count(),0)
 console.log('M15 refresh passed · stale edge blocked, duplicate unresolved with no Follow, rename restored link')

 await click('Project')
 await click('Explore web')
 await here('Cart.vue')
 await card('Cart').click()
 await here('Cart')
 await card('ReceiptCard').waitFor()
 await capture('vue')
 await p.setViewportSize({width:320,height:820})
 await click('List functions and files')
 await click('Coverage')
 assert.match(await $('#body').innerText(),/Cart.vue/)
 await click('Close')
 await card('Dynamic component').press('Enter')
 await $('.webSite').filter({hasText:'Unresolved'}).waitFor()
 assert.equal(await $('.webGroup button:not(.webSite button)').count(),0)
 await click('Close')
 await click('Show design')
 await card('.price').press('Enter')
 await card('--brand').waitFor()
 await card('Cart').press('Enter')
 await card('ReceiptCard').press('Enter')
 await here('ReceiptCard')
 await card('Cart').press('Enter')
 await here('Cart')
 await capture('compact')
 await card('save').press('Enter')
 await card('/api/orders').waitFor()
 await $('#context .tool').click()
 await $('.webSite').filter({hasText:'@click · Cart.vue · L2'}).waitFor()
 assert.doesNotMatch(await $('#body').innerText(),/PRIVATE/)
 assert.equal(messages.length,0)
 await p.close()
 console.log('M15 vue passed · imported component, scoped token, dynamic gap, event and request in keyboard List at 320px')
}
