// Run permissions exist only in the private app. Keep observations separate
// from static graph edges, authored notes and chat previews.
const runCall=(command,args={})=>call('run',{command,...args})
const runBar=$('replay')
// One request at a time, even when source freshness checks take longer than a tick.
function holdStep(control,advance,stopAt=()=>false){
 let timer,active=false,repeated=false,serial=0
 const click=control.onclick
 control.classList.add('holdStep')
 control.title=control.title+' · Hold to keep stepping'
 const stop=()=>{
  active=false;serial++;clearTimeout(timer)
  control.classList.remove('holding')
  window.removeEventListener('blur',stop)
  document.removeEventListener('visibilitychange',stop)
  window.removeEventListener('keyup',releaseKey,true)
 }
 function releaseKey(e){
  if(!['Enter',' '].includes(e.key))return
  e.preventDefault()
  stop()
  if(!repeated&&control.isConnected&&!control.disabled)click()
 }
 function start(){
  if(active)return
  active=true;repeated=false
  const token=++serial
  window.addEventListener('blur',stop)
  document.addEventListener('visibilitychange',stop)
  async function repeat(){
   if(token!==serial)return
   if(!control.isConnected||control.disabled||dialog.open&&!dialog.contains(control)||outstanding)return stop()
   repeated=true;control.classList.add('holding')
   try{await advance()}catch(e){fail(e);stop();return}
   if(token!==serial)return
   if(control.disabled||stopAt())return stop()
   timer=setTimeout(repeat,160)
  }
  timer=setTimeout(repeat,330)
 }
 control.onpointerdown=e=>{
  if(!e.isPrimary||e.button!==0)return
  control.setPointerCapture(e.pointerId)
  start()
 }
 control.onpointerup=control.onpointercancel=control.onlostpointercapture=stop
 control.oncontextmenu=e=>e.preventDefault()
 control.onkeydown=e=>{
  if(!['Enter',' '].includes(e.key))return
  e.preventDefault()
  if(!e.repeat){start();window.addEventListener('keyup',releaseKey,true)}
 }
 control.onclick=e=>{
  if(!repeated||!e.detail)return click()
  repeated=false
 }
}
let replay=null,position=0,pollTimer,proposal=null
const running=r=>r.state==='running'||r.state==='canceling'
const runLabels={passed:'Finished',failed:'Failed',timeout:'Timed out',canceled:'Canceled',
 canceling:'Canceling…',running:'Running…',start_failed:'Could not start',incomplete:'Trace incomplete'}

$('runs').onclick=()=>submit(async()=>{
 const latest=await runCall('status')
 if(running(latest))return displayRun(latest)
 sheet('Choose a Python script',closeWalk())
 body.append(el('small','','Python replay only. Select a script to review it before running. Godot, web and .NET links are static.'))
 if(latest.state!=='empty'){
  const label=latest.entry+' · '+runLabels[latest.state]
  if(latest.stale)body.append(el('p','runWarning',label+' · Source changed. Replay unavailable.'))
  else body.append(button('Last run · '+label,()=>{dialog.close();displayRun(latest)},'entry'))
 }
 if(latest.has_values&&!latest.stale)body.append(action('Compare values',()=>openValues(latest.id),'entry'))
 if(latest.can_forget)body.append(action('Forget values',forgetValues))
 if(map.comparing)body.append(action('Compare changes',openComparison,'entry'))
 else if(canCompare(latest))body.append(button('Check a fix',()=>chooseScope(latest),'entry'))
 const input=el('input')
 input.type='search';input.maxLength=160;input.placeholder='Find a Python file'
 input.setAttribute('aria-label','Find a Python file')
 const list=el('div','destinations')
 body.append(input,list)
 let sequence=0
 async function find(offset=0){
  const revision=++sequence
  list.replaceChildren()
  try{
   const data=await runCall('entries',{query:input.value,offset})
   if(revision!==sequence||!input.isConnected)return
   for(const file of data.items)list.append(action(file.path,()=>reviewScript(file.id),'entry'))
   if(!data.total)list.append(el('p','',input.value?'No matching Python files.':'No runnable Python files. Use Project to explore Godot, web or .NET files.'))
   if(offset)list.append(button('Previous files',()=>find(offset-24)))
   if(offset+24<data.total)list.append(button('More files',()=>find(offset+24)))
  }catch{list.append(el('p','','Refresh the map and try again.'))}
 }
 input.oninput=()=>find()
 input.focus();await find()
})

async function reviewScript(id){
 const data=await runCall('preview',{symbol_id:id})
 proposal=data.ticket
 scriptReview(id,data)
}
function scriptReview(id,data,consent=null){
 sheet('Run '+data.entry+'?',
  action('Deny',denyScript),
  action('Approve and run',async()=>{
   const ticket=proposal
   proposal=null
   try{
    const result=await runCall('approve',{ticket})
    dialog.close();displayRun(result)
   }catch(e){dialog.close();throw e}
  },'primary'))
 body.append(el('strong','runWarning','Only run code you trust. It can access files and the network with your permissions.'),
  el('p','','Runs in a temporary copy of '+data.files+' indexed Python files. No data files or installed site packages are copied. Any previous replay will be replaced.'),
  el('small','eyebrow','Interpreter and arguments'),
  el('code','runReview',data.argv.map(arg=>/\s/.test(arg)?JSON.stringify(arg):arg).join(' ')),
  el('small','eyebrow','Temporary working directory'),el('code','runReview',data.cwd),
  el('small','runReview','Snapshot '+data.snapshot.slice(0,12)+' · Approval expires in '+data.expires+' seconds'),
  el('p','','One Python process, main thread only. Stops after '+data.timeout+' seconds. Records up to '+data.limit+' events in memory. Console output and exception messages are excluded.'))
 const fields=el('div','captureChoice')
 if(consent)fields.append(el('strong','','Approved for '+consent.name),el('code','',consent.fields.join(' · ')),
  action('Remove capture',()=>reviewScript(id)))
 else fields.append(el('strong','','Value capture off'),action('Review value capture',()=>chooseCapture(id,data)))
 fields.append(el('small','',consent?'This approval applies only to this run.':'Running without capture clears any previous values.'))
 body.append(fields)
}
async function denyScript(){
 const ticket=proposal
 proposal=null
 dialog.close()
 await runCall('deny',{ticket})
 $('notice').textContent='Run denied. No script started.'
}
dialog.addEventListener('cancel',e=>{
 if(proposal&&!busy){e.preventDefault();submit(denyScript)}
})
function endReplay(){
 studio.stopReplay()
 traceMap?.close()
 clearTimeout(pollTimer)
 replay=null
 studio.header()
 runBar.hidden=true;runBar.replaceChildren()
 document.querySelectorAll('.runEvidence').forEach(e=>e.remove())
 clearLine()
}
function clearLine(){
 document.querySelectorAll('.runLine').forEach(line=>line.classList.remove('runLine','raised'))
}
function annotateRun(card,s,code){
 if(!replay||running(replay)||replay.stale)return
 const calls=replay.events.filter(e=>e.kind==='call'&&e.symbol===s.id)
 const unknown=replay.incomplete||replay.events.some(e=>!e.symbol&&e.path===s.path)
 const label=calls.length?'Observed · '+calls.length+' invocation'+(calls.length===1?'':'s'):
  unknown?'Unknown · incomplete trace':'Not reached in this trace'
 const evidence=el('small','runEvidence',label)
 if(!calls.length)evidence.classList.add('notSeen')
 code.before(evidence)
 const event=replay.events[position]
 if(event?.symbol!==s.id)return
 const number=code.querySelectorAll('i')[event.line-s.line]
 if(!number){code.before(el('small','runEvidence','Event outside the source excerpt'));return}
 const row=number.parentNode
 row.classList.add('runLine')
 row.classList.toggle('raised',event.kind==='exception')
 requestAnimationFrame(()=>{if(row.isConnected)code.scrollTop=Math.max(0,row.offsetTop-45)})
}
function displayRun(result){
 studio.interrupt()
 endReplay()
 replay=result
 studio.header()
 runBar.hidden=false
 const row=el('div','row runSummary')
 runBar.dataset.state=result.state
 const status=el('strong','runState',runLabels[result.state])
 status.prepend(icon(result.state==='failed'?'alert':'run'))
 row.append(status,el('code','runEntry',result.entry))
 runBar.append(row)
 if(running(result)){
  const cancel=button('Cancel run',async()=>{
   cancel.disabled=true
   try{await runCall('cancel',{run_id:result.id})}catch(e){fail(e);cancel.disabled=false}
  })
  row.append(cancel)
  const poll=async()=>{
   if(replay!==result)return
   try{
    const next=await runCall('status')
    if(replay!==result)return
    if(!running(next))return displayRun(next)
    pollTimer=setTimeout(poll,230)
   }catch(e){endReplay();fail(e)}
  }
  pollTimer=setTimeout(poll,160)
  return
 }
 row.append(el('small','',result.duration_ms+' ms · '+result.events.length+' events'),
  tool('Exit replay','close',endReplay,true))
 if(result.cleanup_warning)runBar.append(el('small','warning','Temporary file cleanup was incomplete.'))
 if(result.stale||result.incomplete)runBar.append(el('small','warning',result.stale?
  'Source changed. Refresh and run again.':'Trace incomplete. Missing calls are unknown.'))
 if(!result.events.length||result.stale)return
 const where=result.failure
 const failure=where&&!result.incomplete?result.events.findLastIndex(e=>e.kind==='exception'&&e.path===where.path&&e.line===where.line):-1
 if(where){
  const failed=el('small','failureSite','Failure · '+where.path+' · L'+where.line)
  row.insertBefore(failed,row.lastChild)
 }
 const location=el('strong','runLocation'),controls=el('div','row transport')
 location.setAttribute('aria-live','polite')
 const prev=tool('Previous event','previous',()=>step(position-1),true)
 const next=tool('Next event','next',()=>step(position+1),true)
 next.prepend(el('span','','Continue'))
 next.title='Continue one event'
 const stopAt=()=>result.events[position]?.kind==='exception'||replay!==result
 holdStep(prev,()=>step(position-1),stopAt)
 holdStep(next,()=>step(position+1),stopAt)
 const seek=el('input')
 seek.style.minWidth='72px';seek.type='range';seek.min=1;seek.max=result.events.length;seek.setAttribute('aria-label','Trace event')
 seek.oninput=()=>traceMap?.pause()
 seek.onchange=()=>step(Number(seek.value)-1)
 const reading=el('span','reading')
 const track=el('div','track')
 track.append(seek)
 for(const [i,event] of result.events.entries()){
  if(event.kind!=='exception')continue
  const tick=el('span','tick')
  tick.style.left=(i/Math.max(1,result.events.length-1)*100)+'%'
  track.append(tick)
 }
 controls.append(prev,track,next,reading)
 if(failure>=0)row.insertBefore(button('Jump to failure',()=>step(failure)),row.lastChild)
 const traceButton=button('Trace map',()=>{
  if(traceMap)return traceMap.source()
  traceMap=createTraceMap(result,step,traceButton,failure)
  traceMap.open()
 },'traceToggle')
 row.insertBefore(traceButton,row.lastChild)
 row.insertBefore(button('Call list',()=>studio.calls(result,step)),row.lastChild)
 if(result.has_values)row.insertBefore(action('Compare values',()=>{
  traceMap?.pause()
  return openValues(result.id)
 },'valuesToggle'),row.lastChild)
 runBar.append(controls,location)
 function step(index,verified=false){
  if(replay!==result||!result.events[index])return
  if(traceMap&&!verified)return traceMap.seek(index)
  position=index
  studio.markCall(index)
  const e=result.events[index]
  seek.value=index+1;prev.disabled=!index;next.disabled=index===result.events.length-1
  reading.textContent=(index+1)+' / '+result.events.length
  location.classList.toggle('exception',e.kind==='exception')
  location.replaceChildren(el('b','',e.exception||e.kind),
   el('code','',e.path+':'+e.line),el('small','','Call #'+e.invocation+(e.parent?' from #'+e.parent:'')+(e.symbol?'':' · unmapped')))
  if(map.comparing)location.append(action('Compare changes',openComparison,'compareLink'))
  else if(canCompare(result))location.append(button('Check a fix',()=>chooseScope(result),'compareLink'))
  if(traceMap)return
  if(e.symbol){
   traceButton.disabled=true
   return visit(e.symbol,selected?.item.id!==e.symbol).then(()=>{
    if(replay!==result||index!==position)return
    traceButton.disabled=false
    const line=document.querySelector('.runLine')
    if(line&&line.getBoundingClientRect().bottom>innerHeight-30)runBar.scrollIntoView({block:'start'})
   })
  }else{
   traceButton.disabled=false
   clearLine()
  }
 }
 step(failure>=0?failure:0)
}
