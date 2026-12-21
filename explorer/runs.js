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
   try{await advance(()=>token===serial)}catch(e){fail(e);stop();return}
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
 body.append(button('Open fixture recording',chooseRecording,'entry'))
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
 const gap=result.timeline?.events.find(e=>e.kind==='gap')
 if(gap)runBar.append(el('small','warning','Recording gap · '+gap.reason+' at event '+gap.sequence))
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
 const stopAt=()=>result.events[position]?.gap||result.events[position]?.kind==='exception'||replay!==result
 holdStep(prev,live=>step(position-1,false,live),stopAt)
 holdStep(next,live=>step(position+1,false,live),stopAt)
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
 function step(index,verified=false,live){
  if(replay!==result||!result.events[index])return
  if(traceMap&&!verified)return traceMap.seek(index,false,live)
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

function chooseRecording(){
 sheet('Private recording',closeWalk())
 body.append(el('small','','Open a local TraceRibbon fixture JSON. Unverified import · separate from your static project. Closing discards the view.'))
 const input=el('input')
 input.type='file';input.accept='.json'
 input.onchange=async()=>{
  const file=input.files[0]
  if(!file)return
  try{
   if(file.size>300000)throw Error()
   const recording=JSON.parse(await file.text())
   if(!dialog.open||!input.isConnected)return
   validateRecording(recording)
   showRecording(recording)
  }catch{if(input.isConnected)$('feedback').textContent='Unsupported or incomplete recording.'}
 }
 body.append(input)
}
function validateRecording(r){
 const id=n=>Number.isSafeInteger(n)&&n>0
 if(r.schema!==1||!(/^[a-f0-9]{32}$/).test(r.run)||!(/^[a-f0-9]{64}$/).test(r.snapshot)||
  !Array.isArray(r.events)||!r.events.length||r.events.length>500)throw Error()
 // Pin source bounds to the disposable probe revisions. The Python contract
 // test below checks these constants against the actual bundled sources.
 const godot=r.snapshot==='50ae5ed888f169808697e4cd4c8d8300b3d69ddcc93f598aa5e2e0d740b541da'
 if(!godot&&r.snapshot!=='c5e64965608e44c0741607376675b34a3c4197f9f6ba216a8f2450832057425e')throw Error()
 const consumed=new Set()
 const expected='enter:1 enter:2 connect:2 enter:3 connect:3 disconnect:3 emit:1 delivery:2 exit:2 exit:3 exit:1 transition:4'.split(' ')
 for(const [i,e] of r.events.entries()){
  if(e.sequence!==i+1||e.redacted!==true)throw Error()
  if(e.kind==='gap'&&i===r.events.length-1&&e.parent==null)continue
  if(e.adapter==='browser'||e.adapter==='server'){
   const allowed=e.adapter==='browser'?['request','response','failure','timeout','redirect','retry']:['receive','respond','failure']
   if(godot||e.line>71||!allowed.includes(e.kind)||e.path!=='http-probe.mjs'||!id(e.line)||
     e.correlation!==null&&!id(e.correlation))throw Error()
   const parents={
    request:['root','browser.retry','browser.redirect'],retry:['browser.failure','browser.timeout'],
    redirect:['browser.request','server.respond'],timeout:['browser.request'],
    failure:e.adapter==='browser'?['browser.request','server.failure']:['server.receive'],
    response:['browser.request','server.respond'],receive:[e.correlation?'browser.request':'root'],
    respond:['server.receive']
   }
   if(e.parent===null&&!parents[e.kind].includes('root'))throw Error()
   if(e.parent!==null){
    if(!id(e.parent)||e.parent>=e.sequence)throw Error()
    const prior=r.events[e.parent-1]
    if(!parents[e.kind].includes(prior.adapter+'.'+prior.kind))throw Error()
    const origin=e.adapter==='browser'&&prior.adapter==='server'?r.events[prior.parent-1].parent:e.parent
    const key=e.adapter+'/'+origin
    if(consumed.has(key))throw Error()
    consumed.add(key)
    if(prior.correlation!==e.correlation||prior.adapter!==e.adapter&&!e.correlation)throw Error()
   }
   continue
  }
  if(!godot||e.line>40||(e.kind!=='delivery'&&e.parent!=null)||r.events[0].adapter!=='godot'||expected[i]!==e.kind+':'+e.instance||i===r.events.length-1&&e.kind!=='transition')throw Error()
  if(e.adapter!=='godot'||e.path!=='probe.gd'||!id(e.instance)||!id(e.line)||
   !['connect','disconnect','emit','delivery','enter','exit','transition'].includes(e.kind))throw Error()
  if(e.kind==='delivery'&&(!id(e.parent)||e.parent>=e.sequence||r.events[e.parent-1].kind!=='emit'))throw Error()
 }
}
function showRecording(recording,start=0){
 sheet('Fixture replay · unverified import',closeWalk())
 const events=recording.events
 const card=el('div','webSite'),status=el('small'),speed=el('select')
 speed.setAttribute('aria-label','Playback speed')
 for(const n of [.5,1,2,4])speed.append(new Option(n+'×',n,false,n===1))
 const reduced=matchMedia('(prefers-reduced-motion: reduce)')
 const prev=button('Previous',()=>step(-1)),next=button('Next event',()=>step(1))
 const play=button('Play',()=>playing?pause():resume(),'primary')
 const slider=el('input')
 slider.type='range';slider.min=1;slider.max=events.length
 slider.setAttribute('aria-label','Recorded event')
 slider.oninput=()=>{pause();paint(Number(slider.value)-1)}
 body.append(status,card,slider,el('small','','Observation order only. No captured values to compare.'))
 actions.append(prev,play,next,speed)
 let playing=false,timer,animation
 const stopped=()=>events[start].kind==='gap'
 function pause(){
  clearTimeout(timer);playing=false;play.textContent='Play'
  animation?.cancel();animation=null
 }
 function step(delta){
  pause()
  if(events[start+delta])paint(start+delta)
 }
 holdStep(next,()=>step(1),stopped)
 holdStep(prev,()=>step(-1),stopped)
 function paint(i){
  animation?.cancel();animation=null
  start=i
  const e=events[i]
  status.textContent=(i+1)+' / '+events.length
  slider.value=i+1
  const label=e.adapter==='godot'?e.kind+' · instance '+e.instance:
   e.adapter+' · '+e.kind+' · '+(e.correlation?'track '+e.correlation:'uncorrelated')
  card.replaceChildren(el('strong','',e.kind==='gap'?'Gap · observation missing':label))
  if(e.kind!=='gap')card.append(el('small','',e.path+' · L'+e.line))
  if(e.kind!=='gap'&&e.parent){
   const from=events[e.parent-1],track=el('div','')
   const marker=el('span','','●')
   track.style.cssText='position:relative;margin:18px 10px;border-top:2px solid currentColor'
   marker.style.cssText='position:absolute;top:-11px;transform:translateX(-50%);color:var(--accent)'
   track.append(marker)
   card.append(el('small','','#'+e.parent+' '+from.kind+' → '+(e.kind==='delivery'?'receiver '+e.instance:'#'+e.sequence+' '+e.kind)),track)
   marker.style.left='100%'
   if(playing&&!reduced.matches)animation=marker.animate([{left:'0%'},{left:'100%'}],{duration:1350/Number(speed.value),easing:'ease-in-out'})
  }
  prev.disabled=!i;next.disabled=i===events.length-1||stopped()
  if(next.disabled){
   if(playing&&animation&&e.kind!=='gap'){
    const final=animation
    final.onfinish=()=>{if(animation===final)pause()}
   }else pause()
  }
 }
 function resume(){
  if(events.length===1)return
  playing=true;play.textContent='Pause'
  function advance(){
   if(!playing||!dialog.open||!card.isConnected)return pause()
   paint(next.disabled?0:start+1)
   if(playing&&!next.disabled)timer=setTimeout(advance,(events[start].parent?1950:950)/Number(speed.value))
  }
  advance()
 }
 window.addEventListener('blur',pause)
 document.addEventListener('visibilitychange',pause)
 dialog.addEventListener('close',()=>{
  pause();window.removeEventListener('blur',pause)
  document.removeEventListener('visibilitychange',pause)
  if(card.isConnected){body.replaceChildren();actions.replaceChildren()}
 },{once:true})
 paint(start)
}
