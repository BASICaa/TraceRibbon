// One optional panel for the current investigation. Unreviewed stops stay in this frame.
const studio=(()=>{
 const panel=$('studio'),heading=$('studioTitle'),content=$('dockBody'),foot=$('dockFoot')
 let pane='',draft=null,playing=null,depth=3,shownCall=null,returnFocus=null
 const cameras=new Map()
 const source=()=>selected?.item||(current?.op==='function'?projection.item:null)
 const stale=()=>draft&&draft.version!==map.version.snapshot_id
 const note=text=>el('small','dockNote',text)
 const section=text=>el('h3','dockLabel',text)
 const number=i=>el('span','ordinal',String(i+1).padStart(2,'0'))
 function row(name,sub,click,mark){
  const b=button('',click,'dockItem')
  const label=el('span','dockText')
  label.append(el('code','',name),el('small','',sub))
  if(mark)b.append(mark)
  b.append(label,icon('arrow'))
  return b
 }
 function headerState(){
  panel.dataset.pane=pane
  const target=pane==='record'||pane==='present'?'routes':pane==='calls'||(!pane&&replay)?'runs':'explore'
  for(const id of ['explore','runs','routes'])$(id).classList.toggle('chosen',id===target)
  $('explore').setAttribute('aria-expanded',String(pane==='explore'))
  $('routes').classList.toggle('hasDraft',!!draft)
  $('resume').hidden=pane==='present'&&!request
 }
 function frame(name){
  heading.textContent=name
  content.replaceChildren()
  foot.replaceChildren()
 }
 function open(name){
  if(pane==='record'&&name!=='record'&&draft)draft.live=false
  if(name!==pane){
   if(!panel.contains(document.activeElement))returnFocus=document.activeElement
   pane=name
   content.scrollTop=0
  }
  panel.hidden=false
  paint()
  heading.focus({preventScroll:true})
 }
 function hide(){
  remember()
  const prior=pane
  if(prior==='record'&&draft)draft.live=false
  pane=''
  panel.hidden=true
  frame('')
  headerState()
  paintLines()
  if(returnFocus?.isConnected&&!returnFocus.closest('dialog'))returnFocus.focus({preventScroll:true})
  else $(prior==='explore'?'explore':prior==='calls'?'runs':'routes').focus({preventScroll:true})
 }
 function reset(){
  if(draft)draft.live=false
  playing=null
  cameras.clear()
  shownCall=null
  pane=draft?'record':''
  panel.hidden=!pane
 }
 $('hideStudio').onclick=hide
 $('explore').onclick=()=>{
  if(!map||busy)return
  if(pane==='explore')return hide()
  if(traceMap)traceMap.close()
  open('explore')
 }
 function paint(){
  headerState()
  if(!pane)return
  if(pane==='explore')explore()
  if(pane==='record')recordPanel()
  if(pane==='present')presentation()
  requestAnimationFrame(paintLines)
 }

 // Follow only resolved Python edges. Test names are a navigation aid, never coverage.
 function explore(){
  frame('Explore')
  if(current?.op==='web'){
   const item=projection.focus
   content.append(section('Static references'),el('code','dockName',item.name),note(webLocation(item)))
   for(const e of pageEdges){
    const peer=items.find(n=>n.id===(e.target===item.id?e.source:e.target))
    content.append(row(peer.name,e.label+' · '+webLocation(e.sites[0]),()=>webEvidence(e),icon(peer.unresolved?'alert':e.source===item.id?'forward':'back')))
   }
   if(!pageEdges.length)content.append(note('No supported references for this item.'))
   if(projection.resourceCount)foot.append(button(isGodot()?catalogName():isDotNet()?'Browse C# types':'Browse resources',resourceCatalog,'primary'))
   return
  }
  if(current?.op==='route'&&projection.alternatives){
   const path=current.args,steps=items
   frame('Call path')
   content.append(section('Static source · '+steps.length+' stops'))
   steps.forEach((s,i)=>content.append(row(s.name,subtitle(s),()=>visit(s.id),number(i))))
   content.append(note('Each arrow follows a resolved call. Use a link on the map to inspect the call site.'))
   if(canSend&&steps.length<=8)foot.append(button('Draft with __HOST_NAME__',()=>pathPrompt(steps,path)))
   foot.append(button('Tour this path',()=>fromPath(steps,path),'primary'))
   return
  }
  const s=source()||items.find(item=>item.anchor)
  if(!s){
   content.append(section('Start with a definition'),note('Choose a function to see where it is called and which tests might be affected.'))
   content.append(tool('Find a definition','search',()=>pickDefinition('Explore a definition','',hit=>visit(hit.id))))
   const examples=items.filter(s=>isFunction(s)).sort((a,b)=>b.connections-a.connections).slice(0,6)
   if(examples.length)content.append(section('Connected functions in view'))
   for(const s of examples)content.append(row(s.name,subtitle(s),()=>visit(s.id),symbolIcon(s)))
   return
  }
  frame('Change impact')
  content.append(el('code','dockName',s.name),note(subtitle(s)))
  const options=el('div','row dockDepth')
  options.append(el('small','','Caller depth'))
  for(let n=1;n<=3;n++){
   const b=button(String(n),()=>{depth=n;explore();content.querySelector('[aria-pressed=true]').focus()})
   b.setAttribute('aria-pressed',String(n===depth))
   options.append(b)
  }
  const results=el('div','')
  results.append(note('Checking callers…'))
  content.append(options,results)
  foot.append(button('Route to…',()=>chooseDestination(s)),button('Focus map',()=>focusOn(s,depth,'in'),'primary'))
  call('impact',{symbol_id:s.id,depth}).then(data=>{
   if(!results.isConnected)return
   results.replaceChildren()
   const isTest=p=>/(^|\/)(tests?\/|test_[^/]+\.py$|[^/]+_test\.py$)/i.test(p.path)
   for(const [label,paths] of [['Callers in test files',data.paths.filter(isTest)],['Other callers',data.paths.filter(p=>!isTest(p))]]){
    results.append(section(label+' · '+paths.length))
    if(!paths.length)results.append(note(label==='Possible tests'?'No test files found at this depth.':'No other resolved callers.'))
    for(const p of paths){
     const path=()=>jump({op:'route',title:p.caller.name+' → '+s.name,args:{source:p.caller.id,target:s.id,choice:0}})
     const item=row(p.caller.name,p.path+' · L'+p.line+' · '+p.level+(p.level===1?' hop':' hops'),path,icon('route'))
     item.title='Show path to '+s.name
     results.append(item)
    }
   }
   results.append(note('File names suggest tests. Only a run can confirm which code they reached.'))
   if(data.limited)results.append(note('Stopped at the depth or 32-caller limit.'))
  }).catch(()=>{if(results.isConnected)results.replaceChildren(note('Unable to verify callers. Refresh the project and reselect.'))})
 }
 function pathPrompt(steps,path){
  sheet('Draft a tour',closeWalk())
  const q=field('Question','How does '+steps[0].name+' reach '+steps.at(-1).name+'?',400)
  const audience=field('Audience','New developer',100)
  body.append(note('Preview the exact source excerpts before sending this path.'))
  actions.append(action('Preview __HOST_NAME__ request',()=>previewDraft({question:q.value,audience:audience.value,ids:steps.map(s=>s.id),path}),'primary'))
  q.focus()
 }
 function fromPath(steps,path){
  if(!begin(steps,'Call path',false))return
  draft.path=path
  draft.title='From '+draft.steps[0].title+' to '+draft.steps.at(-1).title
  for(let i=0;i<draft.steps.length-1;i++){
   draft.steps[i].claim=draft.steps[i].title+' calls '+draft.steps[i+1].title+'.'
  }
  paint()
 }

 // Replay is a private source of navigation. Only selected definitions enter a draft.
 function calls(run,step){
  traceMap?.pause()
  open('calls')
  frame('Recorded calls')
  const query=el('input')
  query.type='search';query.placeholder='Filter by function or file';query.setAttribute('aria-label','Filter recorded calls')
  const results=el('div',''),count=section('')
  content.append(query,count,results)
  const calls=run.events.flatMap((e,index)=>e.kind==='call'&&e.symbol?[{id:e.symbol,name:e.category==='module'?e.path:e.name,kind:e.category,path:e.path,line:e.line,index,invocation:e.invocation}]:[])
  const draw=()=>{
   const q=query.value.trim().toLowerCase()
   const found=calls.filter(c=>(c.name+' '+c.path).toLowerCase().includes(q))
   count.textContent=found.length+' of '+calls.length+' mapped calls'
   results.replaceChildren()
   if(!found.length)results.append(note('No matching recorded calls.'))
   for(const c of found){
    const go=async()=>{
     try{
      await runCall('frame',{run_id:run.id,index:c.index})
      if(replay===run)step(c.index)
     }catch(e){if(replay===run){endReplay();fail(e)}}
    }
    const b=row(c.name,c.path+' · L'+c.line,go,el('span','ordinal','#'+c.invocation))
    b.dataset.event=c.index
    results.append(b)
   }
   const create=button('Tour these calls',()=>begin(found.slice(0,24),'Recorded selection',false),'primary')
   create.disabled=!found.length
   foot.replaceChildren(note('Use '+(found.length>24?'the first 24':'these')+' definitions in visit order. Values and trace data stay private.'),create)
   markCall(position)
  }
  query.oninput=draw
  draw()
  query.focus({preventScroll:true})
 }
 function markCall(index){
  if(pane!=='calls')return
  shownCall?.removeAttribute('aria-current')
  shownCall=content.querySelector('[data-event="'+replay.events[index].frame+'"]')
  shownCall?.setAttribute('aria-current','step')
 }
 function interrupt(){
  if(pane==='record'||pane==='present'||pane==='explore')hide()
 }
 function syncTour(tour){
  if(pane!=='present')return
  if(playing.id!==tour.id||tour.stops.some(s=>s.status!=='current')){
   hide()
   return
  }
  playing=tour
  paint()
 }
 function stopReplay(){
  if(pane==='calls')hide()
  shownCall=null
 }

 // Capture deliberately opened source cards. Camera positions are private to this canvas.
 function makeStop(s){
  // A default caption may be exported. Keep qualified names and paths in private labels.
  const title=s.kind==='module'?'Module':s.name.split('.').at(-1).slice(0,100)
  return {id:s.id,name:s.name,path:s.path,line:s.line,offset:null,title,
   claim:'Inspect '+title+' in the source.',why:'Check the definition and its callers.'}
 }
 function begin(steps,origin,live){
  if(draft){
   open('record')
   $('notice').textContent='Finish or discard the current draft before starting another tour.'
   return false
  }
  if(replay&&running(replay)){$('notice').textContent='Wait for this run to finish.';return false}
  if(replay)endReplay()
  playing=null
  draft={steps:steps.map(makeStop),title:'',origin,live,version:map.version.snapshot_id,selected:0}
  open('record')
  return true
 }
 function library(container){
  const launch=button(draft?'Resume draft · '+draft.steps.length+' stops':'Record tour',()=>{
   dialog.close()
   if(draft)open('record')
   else begin(source()?[source()]:[],'Manual recording',true)
  },'primary')
  launch.disabled=!draft&&!map.definitions
  container.append(launch,note(draft?'This unsaved draft stays in this canvas.':'Record the Python definitions you open. Add a line highlight or a caption before saving.'))
  if(current?.op==='route'&&projection.alternatives&&!draft){
   container.append(button('Tour this path',()=>{dialog.close();fromPath(items,current.args)}))
  }
  if(map.routes.length)container.append(section('Saved tours'))
 }
 function remember(){
  if(!draft||pane!=='record')return
  const stop=draft.steps[draft.selected]
  if(stop&&selected?.item.id===stop.id&&mode==='map')stop.camera=graphView.capture()
 }
 function visited(s,restoring){
  if(pane!=='record'||!draft?.live||restoring||stale()||draft.steps.at(-1)?.id===s.id)return
  add(s)
 }
 function add(s){
  if(draft.steps.length===24){draft.live=false;return}
  draft.path=null
  draft.steps.push(makeStop(s))
  draft.selected=draft.steps.length-1
  if(draft.steps.length===24)draft.live=false
 }
 function recordPanel(){
  const {steps,live}=draft
  frame(live?'Recording tour':'Tour draft')
  const outdated=stale(),step=steps[draft.selected]
  const bar=el('div','row dockActions')
  const pause=button(live?'Pause recording':'Resume recording',()=>{draft.live=!live;paint()})
  pause.disabled=outdated||steps.length===24
  const s=source()
  const capture=button('Add current',()=>{add(s);paint()})
  capture.disabled=!s||outdated||steps.length===24
  bar.append(pause,capture)
  content.append(bar)
  if(outdated)content.append(el('p','warning','Source changed. This draft cannot be saved against a new snapshot. Review your captions before discarding it.'))
  else content.append(note(steps.length===24?'24 stops reached. Remove a stop to record more.':live?'Open Python definitions to add stops. Select a line number to highlight it.':'Paused. Select a stop to inspect or edit it.'))
  content.append(section(draft.origin+' · '+steps.length+' / 24'))
  const list=el('div','stopList')
  steps.forEach((item,i)=>{
   const b=row(item.title,item.path+' · L'+(item.line+(item.offset??0)),async()=>{
    remember();draft.live=false;draft.selected=i;paint()
    if(!outdated)await openSource(item.id,item.camera)
   },number(i))
   if(i===draft.selected)b.setAttribute('aria-current','step')
   list.append(b)
  })
  content.append(list)
  if(step){
   function move(delta){
    const from=draft.selected
    steps.splice(from,1)
    if(delta)steps.splice(from+delta,0,step)
    draft.selected=Math.max(0,Math.min(steps.length-1,from+delta))
    draft.path=null
    paint()
    heading.focus({preventScroll:true})
   }
   const tools=el('div','row dockActions')
   const earlier=button('Earlier',()=>move(-1)),later=button('Later',()=>move(1))
   earlier.disabled=draft.selected===0;later.disabled=draft.selected===steps.length-1
   tools.append(button('Caption',()=>caption(step)),earlier,later,button('Remove',()=>move(0)))
   content.append(tools)
   if(draft.path&&canSend&&steps.length<=8&&!outdated)content.append(button('Draft with __HOST_NAME__',()=>pathPrompt(steps,draft.path)))
   requestAnimationFrame(()=>{const active=list.querySelector('[aria-current]');if(active)list.scrollTop=active.offsetTop-list.clientHeight+active.offsetHeight})
  }
  const review=button('Review tour',reviewDraft,'primary')
  review.disabled=!steps.length||outdated
  foot.append(button('Discard',()=>{
   sheet('Discard this draft?',button('Keep editing',()=>dialog.close()),button('Discard draft',()=>{
    draft=null;dialog.close();hide()
   },'primary'))
   body.append(note('Saved walkthroughs will stay in your project.'))
  }),review)
 }
 function caption(step){
  sheet('Edit caption',closeWalk())
  const title=field('Title',step.title,100)
  const claim=field('What should the reader notice?',step.claim,600,3)
  const why=field('Why does it matter?',step.why,240,2)
  actions.append(button('Apply',()=>{
   if(![title,claim,why].every(x=>x.value.trim())){$('feedback').textContent='Fill in all three fields.';return}
   Object.assign(step,{title:title.value,claim:claim.value,why:why.value})
   dialog.close();paint()
  },'primary'))
  title.focus()
 }
 function reviewDraft(){
  remember()
  draft.live=false
  paint()
  const steps=draft.steps
  sheet('Review tour',button('Back to draft',()=>dialog.close()))
  const title=field('Tour question or title',draft.title||'Inside '+steps[0].title,400)
  const audience=field('Audience',draft.audience||'New developer',100)
  title.oninput=()=>{draft.title=title.value}
  audience.oninput=()=>{draft.audience=audience.value}
  body.append(note('Saved locally as an authored walkthrough. Stop order does not establish a call. No trace values, camera positions or code are saved in the tour.'))
  steps.forEach((step,i)=>{
   const line=el('div','reviewLine')
   const words=el('div','')
   words.append(el('strong','',step.title),note(step.path+' · L'+(step.line+(step.offset??0))),el('p','',step.claim),note(step.why))
   line.append(number(i),words)
   body.append(line)
  })
  actions.append(action('Save tour',async()=>{
   const result=await walk('record',{question:title.value,audience:audience.value,
    steps:steps.map(({id,title,claim,why,offset})=>({id,title,claim,why,offset}))})
   result.tour.stops.forEach((stop,i)=>{if(steps[i].camera)cameras.set(stop.id,steps[i].camera)})
   draft=null
   map=result.map
   header()
   play(result.tour)
  },'primary'))
  title.focus()
 }
 function paintLines(){
  const recording=pane==='record'&&!stale()&&draft.steps[draft.selected]
  const playingStop=pane==='present'?playing?.stops.find(stop=>stop.id===playing.current):null
  const active=recording?.id===selected?.item.id&&recording
  const highlight=active?active.offset:playingStop&&playingStop.anchors[0]===selected?.item.id?playingStop.highlight:null
  const rows=document.querySelectorAll('#results .open pre .sourceRow')
  rows.forEach((row,i)=>{
   row.classList.toggle('tourLine',i===highlight)
   const marker=row.querySelector('i')
   if(!active){
    if(marker.hasAttribute('role'))marker.replaceWith(el('i','',marker.textContent))
    return
   }
   marker.tabIndex=0
   marker.setAttribute('role','button')
   marker.setAttribute('aria-label','Highlight line '+marker.textContent)
   marker.setAttribute('aria-pressed',String(i===highlight))
   marker.onclick=()=>{active.offset=active.offset===i?null:i;paint()}
   marker.onkeydown=e=>{
    if(e.key===' '||e.key==='Enter'){e.preventDefault();marker.click()}
   }
  })
 }
 async function openSource(id,camera){
  await visit(id)
  if(selected?.item.id!==id)return
  if(camera&&mode==='map'&&!camera.fitMode)graphView.restore(camera)
  paintLines()
  const line=document.querySelector('.open .tourLine')
  if(line)line.parentNode.scrollTop=Math.max(0,line.offsetTop-48)
 }
 function play(tour){
  dialog.close()
  if(draft)draft.live=false
  if(replay&&running(replay)){$('notice').textContent='Wait for this run to finish.';return}
  if(replay)endReplay()
  playing=tour
  activeRoute=tour.id
  routeHeader()
  open('present')
  const stop=tour.stops.find(s=>s.id===tour.current)
  openSource(stop.anchors[0],cameras.get(stop.id))
 }
 function presentation(){
  const {stops,current:here,id}=playing
  const i=stops.findIndex(s=>s.id===here),stop=stops[i]
  frame('Tour · '+(i+1)+' of '+stops.length)
  content.append(el('h3','tourTitle',playing.question))
  const steps=el('div','row tourSteps')
  const go=n=>submit(async()=>{
   const result=await walk('go',{route_id:id,stop:stops[n].id})
   map=result.map
   header()
   play(result.tour)
  })
  stops.forEach((s,n)=>{
   const b=button(n+1,()=>go(n))
   b.setAttribute('aria-label','Go to stop '+(n+1)+' · '+s.title)
   if(i===n)b.setAttribute('aria-current','step')
   steps.append(b)
  })
  const noteText=el('div','tourClaim')
  noteText.append(section(stop.origin==='suggestion'?'AI suggestion':'Author'),el('h3','',stop.title),el('p','',stop.claim),note(stop.why))
  if(stop.outcome)noteText.append(note(stop.outcome))
  content.append(steps,noteText)
  const ref=stop.references[0],detour=selected?.item.id!==stop.anchors[0]
  const label=detour?'Return to stop '+(i+1):ref.name
  content.append(row(label,(detour?ref.name+' · ':'')+'L'+(ref.line+(stop.highlight??0)),()=>openSource(stop.anchors[0],cameras.get(stop.id)),icon(detour?'back':'code')))
  const prev=button('Previous',()=>go(i-1))
  prev.disabled=i===0
  foot.append(button('Edit & export',()=>openRoute(id)),prev,i<stops.length-1?button('Next stop',()=>go(i+1),'primary'):button('Finish',hide,'primary'))
 }
 return {paint,interrupt,syncTour,header:headerState,library,visited,remember,fromPath,hide,reset,play,calls,stopReplay,markCall}
})()
