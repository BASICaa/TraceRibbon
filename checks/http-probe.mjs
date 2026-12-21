// Explicit, loopback-only browser fixture. No user site, page data or profile.
import {createServer} from 'node:http'
import {randomBytes} from 'node:crypto'
import {createRequire} from 'node:module'
import {homedir} from 'node:os'
import {join} from 'node:path'
import {once} from 'node:events'
if(process.argv[2]!=='--record')throw Error('Explicit recording required')
const require=createRequire(import.meta.url)
let pw
try{pw=require('playwright')}catch{pw=require(join(homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const token=randomBytes(16).toString('hex')
const events=[]
let stopped=false
function mark(adapter,kind,correlation,parent,caught=false){
 if(stopped||events.length>=500)throw Error('Recording stopped')
 events.push({adapter,kind,correlation,parent,caught})
 return events.length
}
const server=createServer((req,res)=>{
 if(req.headers['x-fixture']!==token||stopped)return res.writeHead(404).end()
 if(req.url==='/')return res.writeHead(200,{'content-type':'text/html'}).end('<title>Local fixture</title>')
 if(!['/same','/fail','/redirect','/slow'].includes(req.url))return res.writeHead(204).end()
 const id=Number(req.headers['x-track'])||null
 const parent=id?Number(req.headers['x-parent']):null
 const received=mark('server','receive',id,parent)
 if(req.url==='/slow')return
 const code=req.url==='/fail'?503:req.url==='/redirect'?302:200
 setTimeout(()=>{
  if(stopped||res.destroyed)return
  const answer=mark('server',code===503?'failure':'respond',id,received)
  res.writeHead(code,{'x-answer':answer,'x-track':id||'',...(code===302?{location:'/same'}:{})}).end()
 },id===1?80:5)
})
server.listen(0,'127.0.0.1')
await once(server,'listening')
let browser
try{
 browser=await pw.chromium.launch({channel:process.env.STUDY_BROWSER||'msedge',headless:true})
 const page=await browser.newPage({extraHTTPHeaders:{'x-fixture':token}})
 await page.goto('http://127.0.0.1:'+server.address().port+'/')
 await page.exposeFunction('recordStep',(kind,id,parent,caught)=>mark('browser',kind,id,parent,caught))
 await page.evaluate(async()=>{
  async function get(url,id,prior=null){
   const start=await window.recordStep('request',id,prior)
   const ctrl=new AbortController()
   const timer=setTimeout(()=>ctrl.abort(),url==='/slow'?300:5000)
   try{
    const reply=await fetch(url,{headers:id?{'x-track':String(id),'x-parent':String(start)}:{},
     redirect:'manual',signal:ctrl.signal,cache:'no-store'})
    const parent=id&&Number(reply.headers.get('x-track'))===id?Number(reply.headers.get('x-answer')):start
    const kind=reply.type==='opaqueredirect'?'redirect':reply.ok?'response':'failure'
    return await window.recordStep(kind,id,parent)
   }catch(e){return window.recordStep(e.name==='AbortError'?'timeout':'failure',id,start,true)}
   finally{clearTimeout(timer)}
  }
  await Promise.all([get('/same',1),get('/same',2)])
  const fail=await get('/fail',3)
  await get('/same',3,await window.recordStep('retry',3,fail))
  await get('/same',4,await get('/redirect',4))
  await get('/same',null)
  await get('/slow',5)
 })
 stopped=true
 process.stdout.write(JSON.stringify(events))
}finally{
 stopped=true
 server.closeAllConnections()
 server.close()
 await browser?.close()
}
