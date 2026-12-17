// Codex MCP Apps transport. The renderer receives only private workspace data.
const canvasHost=(()=>{
 const waiting=new Map()
 let origin,seq=0,sendEnabled=false
 function post(body){
  parent.postMessage({jsonrpc:'2.0',...body},origin&&origin!=='null'?origin:'*')
 }
 function request(method,params){
  return new Promise((ok,no)=>{
   const id=++seq,timer=setTimeout(()=>{waiting.delete(id);no(Error('timeout'))},method==='tools/call'?60000:15000)
   waiting.set(id,msg=>{clearTimeout(timer);msg.error?no(Error('denied')):ok(msg.result)})
   post({id,method,params})
  })
 }
 function unpack(result){
  if(result?.isError)throw Error(result.content?.[0]?.text)
  if(!result?._meta?.explorer)throw Error('missing_data')
  return result._meta.explorer
 }
 async function connect(onOpen){
  if(parent===window)throw Error('missing_host')
  let ready=false
  window.addEventListener('message',e=>{
   const m=e.data
   if(e.source!==parent||(origin&&origin!==e.origin)||m?.jsonrpc!=='2.0')return
   if(!m.method&&waiting.has(m.id)){
    origin??=e.origin
    waiting.get(m.id)(m)
    waiting.delete(m.id)
   }else if(ready&&m.method==='ui/notifications/tool-result'&&m.params?._meta?.explorer?.token){
    onOpen(unpack(m.params),{canSend:sendEnabled})
   }
  })
  const protocolVersion='2026-01-26'
  const host=await request('ui/initialize',{appInfo:{name:'TraceRibbon Explorer',version:'__EXPLORER_VERSION__'},appCapabilities:{},protocolVersion})
  if(host.protocolVersion!==protocolVersion)throw Error('unsupported_host')
  sendEnabled=!!host.hostCapabilities?.message?.text
  ready=true
  post({method:'ui/notifications/initialized',params:{}})
 }
 async function action(payload){
  return unpack(await request('tools/call',{name:'map_action',arguments:payload}))
 }
 async function send(message){
  if(!sendEnabled)throw Error('denied')
  return request('ui/message',{role:'user',content:[{type:'text',text:message}]})
 }
 return {connect,action,send}
})()
