import assert from 'node:assert/strict'
import {mkdirSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'

export function fixture(root){
 mkdirSync(root,{recursive:true})
 for(let i=0;i<50;i++)writeFileSync(join(root,'m'+i+'.py'),'def f(): return 1\n'+'f()\n'.repeat(10))
 writeFileSync(join(root,'caller.py'),'import m1\nm1.f()\n')
}

export async function measure(app,edge,playwright){
 const start=performance.now()
 const {p,f,$}=await app(1230)
 const openMs=performance.now()-start
 const cdp=await p.context().newCDPSession(p)
 const heap=async()=> (await cdp.send('Runtime.getHeapUsage')).usedSize
 const initial=await heap()
 const out={edge,node:process.version,playwright,openMs,initial}
 const samples={feedback:[],zoom:[],scroll:[]}
 const add=(name,i,x)=>{if(i>=0)samples[name].push(x)}
 await $('#query').fill('m1.f')
 const card=$('#results .node').filter({hasText:'m1.f'}).first()
 for(let i=-2;i<30;i++){
  await card.waitFor()
  const reading=await card.evaluate(async el=>{
   const start=performance.now()
   el.click()
   if(!document.querySelector('#progress[open],.open pre'))throw Error('Missing local feedback')
   return new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(performance.now()-start))))
  })
  add('feedback',i,reading)
  await $('.open pre').filter({hasText:'def f'}).waitFor()
  await p.keyboard.press('Escape')
  await $('.open').waitFor({state:'detached'})
 }
 await $('#query').fill('f')
 await $('#results .node').nth(10).waitFor()
 await f.getByRole('button',{name:'Reset to 100%',exact:true}).click()
 for(let i=-2;i<30;i++){
  const zoom=f.getByRole('button',{name:i%2?'Zoom out':'Zoom in',exact:true})
  const ms=await zoom.evaluate(b=>{
   const old=document.querySelector('#zoom').textContent,start=performance.now()
   b.click()
   return new Promise((ok,no)=>requestAnimationFrame(()=>requestAnimationFrame(()=>{
    if(old===document.querySelector('#zoom').textContent)no(Error('No zoom change'))
    else ok(performance.now()-start)
   })))
  })
  add('zoom',i,ms)
  const scroll=await $('#viewport').evaluate(view=>{
   const start=performance.now(),key=view.scrollHeight>view.clientHeight?'scrollTop':'scrollLeft'
   const from=view[key]
   view[key]+=from>50?-50:50
   if(from===view[key])throw Error('No scroll range')
   return new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(performance.now()-start))))
  })
  add('scroll',i,scroll)
 }
 out.final=await heap()
 for(const [name,v] of Object.entries(samples)){
  v.sort((a,b)=>a-b)
  out[name]={n:v.length,p50:v[14],p95:v[28]}
 }
 console.log(JSON.stringify(out))
 await p.close()
 assert.ok(out.feedback.p95<=100)
}
