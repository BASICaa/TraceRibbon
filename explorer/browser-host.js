// Standalone terminal bridge. Keep the one-use capability out of HTTP URLs.
const canvasHost=(()=>{
 const launch=location.hash.slice(1)
 history.replaceState(null,'','/')
 const storageKey='traceribbon.session'
 let credential,ended=false
 function finish(title,message){
  if(ended)return
  ended=true
  stopSync()
  if(replay)endReplay()
  try{sessionStorage.removeItem(storageKey)}catch{}
  document.querySelectorAll('dialog[open]').forEach(d=>d.close())
  const panel=el('dialog')
  panel.append(el('h2','',title),el('p','',message))
  panel.setAttribute('aria-label',title)
  panel.oncancel=e=>e.preventDefault()
  // Keep the nodes for pending animation and dialog callbacks until unload.
  document.querySelectorAll('header,main,footer').forEach(e=>e.hidden=true)
  document.body.append(panel)
  panel.showModal()
 }
 async function request(path,data){
  const res=await fetch(path,{method:'POST',credentials:'omit',redirect:'error',
   headers:{'Content-Type':'application/json',Authorization:'Bearer '+credential},body:JSON.stringify(data)})
  const value=await res.json()
  if(!res.ok)throw Error(value.error||'session_expired')
  return value
 }
 async function close(){
  if(ended)return
  try{
   await request('/close',{})
   finish('Session ended','You can close this tab. Saved maps stay in the project folder.')
  }catch{
   finish('Disconnected','Press Ctrl+C in the terminal if TraceRibbon is still running.')
  }
 }
 async function connect(onOpen){
  try{
   credential=launch||sessionStorage.getItem(storageKey)
   if(!credential)throw Error('missing_link')
   const data=await request('/connect',{})
   credential=data.token
   sessionStorage.setItem(storageKey,credential)
   const end=button('End session',()=>{
    if(busy)return
    sheet('End this session?',button('Keep working',()=>dialog.close()),button('End session',close,'primary'))
    body.append(el('p','','This stops the local server and any active run. Saved work stays in your project.'))
   })
   end.style.cssText='flex:none;margin-left:auto;font-size:12px;padding:2px 6px;min-height:26px'
   document.querySelector('footer').append(end)
   onOpen(data,{canSend:false})
  }catch(e){
   const invalid=['missing_link','session_expired'].includes(e.message)
   finish(invalid?'Launch link unavailable':'Cannot open the project',
    invalid?'Use the original tab or run traceribbon canvas again. Each link opens once.':
    'Check the project folder and terminal, then run traceribbon canvas again.')
  }
 }
 async function action({operation,version,args}){
  try{return await request('/action',{operation,version,args})}
  catch(e){
   if(e instanceof TypeError && (args.background||['creation_status','cancel_creation'].includes(operation)))throw Error('timeout')
   if(e instanceof TypeError||e.message==='session_expired'){
    finish('Connection lost','Check the terminal and run traceribbon canvas again. Your last action was not retried.')
   }
   throw e
  }
 }
 return {connect,action,close,arrangementHost:'Claude Code'}
})()
