// The canvas checks privately. An edit never authorizes chat, a draft or a run.
const stopSync=(()=>{
 let stopped=false,timer,active=false,lastInput=0
 const retry=$('syncRetry')
 retry.querySelector('button').onclick=()=>$('refresh').click()
 const interacted=()=>{lastInput=performance.now()}
 for(const event of ['pointerdown','keydown','input','wheel'])
  window.addEventListener(event,interacted,{capture:true,passive:true})

 function idle(){
  return !stopped&&map&&current&&!document.hidden&&!busy&&!loading&&!outstanding&&
   !dialog.open&&!replay&&!traceMap&&$('studio').hidden&&retry.hidden&&
   performance.now()-lastInput>1000
 }
 async function update(){
  const view=current, camera=graphView.capture()
  await locked(async()=>{
   try{
    const next=await call('refresh')
    if(view.op==='web')$('query').value=''
    await load({token,map:next})
    if(view.op==='web'){
     await webOpen(view.args.key,null,view.args.offset,view.args.layer)
     if(current?.op!=='web')await webOpen(null,null,0,view.args.layer)
    }else if(['inspect','function','browse'].includes(view.op)){
     await jump(view,false)
    }
    if(camera&&current?.op===view.op)graphView.restore(camera)
    if(!$('notice').textContent)$('notice').textContent='Updated from local changes.'
   }catch(e){
    retry.hidden=false
    fail(e)
   }
  })
 }
 function schedule(delay){
  clearTimeout(timer)
  if(!stopped)timer=setTimeout(poll,delay)
 }
 async function poll(){
  if(stopped||active)return
  active=true
  let delay=3000
  try{
   if(!idle())return
   const before=map, ticket=epoch
   const args=current.op==='web'?{layer:current.args.layer}:
    current.args.level==='areas'?{layer:'areas'}:{}
   const result=await canvasHost.action({operation:'sync',version:map.version,token,args})
   if(result.state==='pending')delay=800
   if(result.state==='changed'&&idle()&&before===map&&ticket===epoch)await update()
  }catch{
   if(!stopped)retry.hidden=false
  }finally{active=false;schedule(delay)}
 }
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)schedule(1100)})
 schedule(3000)
 return ()=>{stopped=true;clearTimeout(timer)}
})()
