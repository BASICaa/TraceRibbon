// Private playback of the already approved run. Never infer a transfer from adjacency.
let traceMap=null
function createTraceMap(run,step,toggle,failure){
 const events=run.events, surface=$('surface'), original=surface.className
 const camera=graphView.capture(), reduced=matchMedia('(prefers-reduced-motion: reduce)')
 const tools=el('div','row traceTools'),caption=el('div','traceCaption')
 const play=button('Play',()=>playing?pause():start(),'primary')
 const restart=button('Restart',()=>seek(0))
 const into=button('Step into',()=>seek(events[position].into))
 const out=button('Step out',()=>seek(events[position].out))
 const speed=el('select')
 speed.setAttribute('aria-label','Playback speed')
 for(const n of [.25,.5,1,2,4])speed.append(new Option(n+'×',n,false,n===1))
 const groups=button('Areas',()=>{
  pause()
  grouped=!grouped
  groups.setAttribute('aria-pressed',String(grouped))
  mount()
  render(position)
 })
 groups.setAttribute('aria-pressed','false')
 const follow=button('Follow',()=>{
  tracking=!tracking
  follow.setAttribute('aria-pressed',String(tracking))
  follow.textContent=tracking?'Follow':'Fixed'
  if(tracking)render(position)
 })
 follow.title='Follow the active call or keep the camera fixed'
 follow.setAttribute('aria-pressed','true')
 const stop=el('input')
 stop.type='checkbox';stop.checked=true
 const label=el('label','row')
 label.append(stop,'Pause on exception')
 const motion=el('small','motionHint')
 tools.append(play,restart,into,out,speed,el('span','divider'),groups,follow,label,motion)
 caption.setAttribute('role','status')
 let grouped=false,tracking=true,playing=false,serial=0,raf,progress=0,move
 const key=call=>call.symbol&&(grouped?'dir:'+call.area:call.symbol)
 const title=call=>call.category==='module'?call.path:call.name
 function mount(){
  const nodes=new Map(),edges=new Map()
  events.forEach((call,i)=>{
   if(call.kind!=='call'||!call.symbol)return
   const id=key(call)
   if(!nodes.has(id)){
    const card={id,kind:grouped?'folder':call.category,name:grouped?call.area||'Root files':title(call),
     path:call.path,count:0,traceSelect:()=>{
      if(grouped){
       if(key(events[events[position].frame])!==id)seek(i,true)
       else groups.click()
      }else if(events[position].symbol===id)source()
      else seek(i)
     }}
    nodes.set(id,card)
   }
   const node=nodes.get(id)
   node.count++
   node.traceLocation=(grouped||call.category==='module'?'':call.path+' · ')+node.count+(node.count===1?' call':' calls')
   if(call.edge==null)return
   const from=key(events[call.edge])
   if(!grouped||from!==id)edges.set(JSON.stringify([from,id]),{source:from,target:id,kind:'calls'})
  })
  graphView.clear()
  $('blank').hidden=true
  graphView.mount([...nodes.values()],[...edges.values()])
 }
 function render(index){
  step(index,true)
  const event=events[index],call=events[event.frame],parent=events[event.edge]
  const reverse=event.kind==='return'||event.kind==='unwind'
  const raised=event.kind==='exception'||event.kind==='unwind'
  const gap=event.gap||!event.symbol
  toggle.textContent=event.symbol?'View source':'Back to map'
  const name=title(call)||event.path
  let text=name
  if(parent)text=reverse?name+' → '+title(parent):title(parent)+' → '+name
  const end=index===events.length-1
  const note=gap?'Gap · '+(event.symbol?'Caller outside trace':'Unmapped event'):
   index===failure?'Failure':end&&run.incomplete?'Trace ends here':event.kind
  caption.classList.toggle('raised',raised)
  caption.classList.toggle('gap',gap)
  caption.replaceChildren(el('strong','',note),el('code','',text))
  if(call.area)caption.append(el('small','',call.area))
  into.disabled=event.into==null
  out.disabled=event.out==null
  move=graphView.traceEvent(key(call),parent&&key(parent),reverse,tracking,raised)
  if(move&&!reduced.matches&&playing)move(progress)
 }
 function pause(){
  ++serial
  cancelAnimationFrame(raf)
  playing=false
  play.textContent='Play'
 }
 async function checked(index,token){
  try{
   await runCall('frame',{run_id:run.id,index})
   return token===serial
  }catch(err){
   if(token===serial){
    endReplay()
    $('notice').textContent=['source_changed','stale_snapshot'].includes(err.message)?
     'Source changed. Refresh and run again.':'Recording unavailable. Reopen Debug to check the latest recording.'
   }
   return false
  }
 }
 async function seek(index,expand=false,live=()=>true){
  if(!events[index])return
  pause()
  if(!await checked(index,serial)||!live())return
  progress=0
  if(expand){grouped=false;groups.setAttribute('aria-pressed','false');mount()}
  render(index)
 }
 async function start(){
  const token=++serial
  playing=true
  play.textContent='Pause'
  const begin=position===events.length-1?0:position
  if(!await checked(begin,token))return
  if(begin!==position)progress=0
  render(begin)
  let last=performance.now()
  const tick=async now=>{
   if(token!==serial)return
   const duration=events[position].edge!=null?1450:780
   progress=Math.min(1,progress+Math.max(0,now-last)*Number(speed.value)/duration)
   last=now
   if(!reduced.matches&&move)move(progress)
   if(progress<1){raf=requestAnimationFrame(tick);return}
   const next=position+1
   if(!events[next]){pause();return}
   if(!await checked(next,token))return
   progress=0
   render(next)
   if((events[next].gap&&!events[next-1].gap)||next===failure||(stop.checked&&events[next].kind==='exception')){
    pause();return
   }
   last=performance.now()
   raf=requestAnimationFrame(tick)
  }
  raf=requestAnimationFrame(tick)
 }
 function preference(){
  motion.textContent=reduced.matches?'Reduced motion':''
  if(reduced.matches)move?.(null)
 }
 function visibility(){if(document.hidden)pause()}
 function outside(e){
  if(e.target.closest('.compareLink')||(!surface.contains(e.target)&&!e.target.closest('#theme')))pause()
 }
 async function open(){
  const token=++serial
  runBar.inert=true
  try{
   if(!await checked(position,token))return
  }finally{runBar.inert=false}
  toggle.textContent='View source'
  surface.className='map tracing'
  runBar.append(tools,caption)
  reduced.addEventListener('change',preference)
  window.addEventListener('blur',pause)
  document.addEventListener('visibilitychange',visibility)
  document.addEventListener('click',outside,true)
  preference()
  mount()
  render(position)
  play.focus({preventScroll:true})
 }
 function close(redraw=true){
  pause()
  traceMap=null
  runBar.inert=false
  window.removeEventListener('blur',pause)
  document.removeEventListener('visibilitychange',visibility)
  document.removeEventListener('click',outside,true)
  reduced.removeEventListener('change',preference)
  tools.remove();caption.remove()
  toggle.textContent='Trace map'
  surface.className=original
  if(redraw){
   drawResults()
   if(camera)graphView.restore(camera)
  }
 }
 function source(){
  close()
  step(position)
 }
 return {open,close,source,seek,pause}
}
