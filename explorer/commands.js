// The same canvas handles commands and ordinary clicks. Never synthesize approval.
async function indexInBackground(start,selection){
 const stop=$('stopIndex'),details=$('indexDetails'),label=$('progressText')
 const phases={discovering:'Finding source files…',indexing:'Indexing Python…',resolving:'Connecting definitions…',
  checking:'Verifying source…',saving:'Saving and opening map…',verifying:'Checking saved revision…',stopping:'Cancelling…'}
 const job=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')
 const version=map?.version||{}
 const first={job,background:true,...(selection?{excluded:selection()}: {})}
 let cancel=false,started=false,retries=0,interrupt
 const cancelled=new Promise(resolve=>{interrupt=resolve})
 const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms))
 stop.hidden=details.hidden=false
 stop.disabled=false
 details.textContent='Starting local scan'
 stop.onclick=()=>{cancel=true;stop.disabled=true;label.textContent='Cancelling…';interrupt()}
 try{
  const title={initialize:'Creating project map…',scope_apply:'Applying scope…',refresh:'Refreshing project…'}
  return await working(title[start],async()=>{
   stop.focus()
   for(;;){
    const operation=cancel?'cancel_creation':started?'creation_status':start
    let response
    try{
     const args=operation===start?first:{job,poll:true,early:cancel&&!started}
     const pending=canvasHost.action({token,operation,version,args})
     // Never queue a cancellation behind a slow status acknowledgement.
     response=operation==='cancel_creation'?await pending:await Promise.race([pending,cancelled])
     if(cancel&&operation!=='cancel_creation')continue
     retries=0
    }catch(error){
     if(error.message==='busy')throw Error('index_busy')
     if(start==='initialize'&&['source_changed','stale_snapshot'].includes(error.message))throw Error('reopen_workspace')
     if(!['timeout','missing_data'].includes(error.message)||++retries>3)throw error
     label.textContent='Reconnecting to indexing…'
     await (cancel?pause(350):Promise.race([pause(350),cancelled]))
     continue
    }
    if(job!==response.job)throw Error('index_failed')
    if(response.error)throw Error(response.error)
    if(operation===start){started=true;continue}
    if(response.phase==='ready')return response.map
    if(!phases[response.phase])throw Error('index_failed')
    label.textContent=phases[response.phase]
    details.textContent=response.entries.toLocaleString()+' entries scanned · '+response.parsed.toLocaleString()+' Python files parsed'
    if(['saving','verifying'].includes(response.phase))stop.disabled=true
    await (cancel?pause(250):Promise.race([pause(250),cancelled]))
   }
  })
 }finally{stop.hidden=details.hidden=true;stop.onclick=null}
}

async function scopeEditor(container){
 const {folders,excluded}=await call('scope_preview')
 $('feedback').textContent=''
 const list=el('div'),total=el('p','scopeTotal')
 const amount=(n,name)=>n.toLocaleString()+' '+name+(n===1?'':'s')
 total.setAttribute('role','status')
 const rows=folders.map(folder=>{
  const label=el('label','scopeFolder'),box=el('input'),text=el('span','',folder.name)
  box.type='checkbox'
  box.checked=!excluded.includes(folder.name)
  const reason=folder.unreadable?'Incomplete count · check permissions or exclude this folder':folder.missing?'Folder missing':folder.python||folder.resources?
    folder.python+' Python · '+amount(folder.resources,'companion file'):'No supported code or assets detected'
  text.append(el('small','',amount(folder.files,'file')+' · '+reason+
   (folder.anchors?' · '+amount(folder.anchors,'saved reference'):'')))
  box.onchange=update
  label.append(box,text);list.append(label)
  return {folder,box}
 })
 function omitted(){return rows.filter(r=>!r.box.checked)}
 function update(){
  const hidden=omitted(),count=key=>hidden.reduce((n,r)=>n+r.folder[key],0)
  total.textContent=hidden.length?amount(hidden.length,'folder')+' excluded · '+amount(count('files'),'file')+
   ' omitted · '+amount(count('anchors'),'saved reference')+' affected. Saved work is retained.':'All eligible folders included.'
 }
 const reset=button('Reset scope',()=>{for(const r of rows)r.box.checked=true;update()})
 const toolbar=el('div','scopeToolbar')
 toolbar.append(el('strong','','Included folders'),reset)
 container.replaceChildren(toolbar,el('small','','Uncheck a folder to omit it and its subfolders. Root files stay included. Counts use filenames only.'),total,list)
 if(!rows.length)list.append(el('p','','No eligible subfolders found.'))
 update()
 return ()=>omitted().map(r=>r.folder.name)
}

$('manageScope').onclick=async()=>{
 if(busy||!map)return
 const apply=action('Apply scope',async()=>{
  const summary=await indexInBackground('scope_apply',selection)
  ++epoch
  dialog.close()
  $('query').value=''
  await load({token,map:summary})
 },'primary')
 let selection
 apply.disabled=true
 sheet('Project scope',closeWalk(),apply)
 await submit(async()=>{selection=await scopeEditor(body)})
 apply.disabled=!selection
}

function confirmWorkspace(data){
 let selection
 const cancel=()=>{
  dialog.close()
  if(canvasHost.close)return canvasHost.close()
  $('stats').textContent='No project opened. Use traceribbon open to try again.'
 }
 $('stats').textContent='Waiting for project confirmation'
 document.querySelector('main').inert=true
 document.querySelector('header').inert=true
 sheet('Open this project?',button('Cancel',cancel),button('Create map',async()=>{
  if(busy)return
  let summary
  await submit(async()=>{summary=await indexInBackground('initialize',selection)})
  if(!summary)return
  dialog.close()
  document.querySelector('main').inert=false
  document.querySelector('header').inert=false
  load({...data,confirm:null,map:summary}).catch(fail)
 },'primary'))
 body.append(el('code','runReview',data.confirm),el('p','','TraceRibbon will save a project map in .flowpilot, index Python and list companion files by name. Caches, vendor dependencies and build folders are skipped.'),
  el('p','','In Project, choose Explore Godot, Explore web or Explore .NET to read those sources locally. Creating the map runs no project code.'))
 const options=el('section')
 const choose=action('Project scope',async()=>{
  selection=await scopeEditor(options)
  choose.remove()
  options.querySelector('button').focus()
 })
 body.append(choose,options)
 const onCancel=e=>{if(!busy){e.preventDefault();cancel()}}
 dialog.addEventListener('cancel',onCancel)
 dialog.addEventListener('close',()=>dialog.removeEventListener('cancel',onCancel),{once:true})
}

async function pickDefinition(title,query,choose,functionsOnly=false){
 sheet(title,closeWalk())
 const input=el('input')
 input.type='search';input.maxLength=160;input.value=query
 input.setAttribute('aria-label','Find a file or function')
 const results=el('div','destinations')
 body.append(input,results)
 let sequence=0
 async function find(offset=0){
  const n=++sequence
  results.replaceChildren()
  try{
   const matches=await call('search',{query:input.value,offset,functions_only:functionsOnly})
   if(n!==sequence||!input.isConnected)return
   for(const hit of matches.items){
    const row=button(hit.name,()=>{dialog.close();choose(hit).catch(fail)},'entry')
    row.append(el('small','',subtitle(hit)))
    results.append(row)
   }
   if(!matches.total)results.append(el('p','','No matches. Try another name.'))
   if(offset)results.append(button('Previous',()=>find(offset-24)))
   if(offset+24<matches.total)results.append(button('More',()=>find(offset+24)))
  }catch{if(input.isConnected)$('feedback').textContent='Refresh the map and try again.'}
 }
 input.oninput=()=>find()
 input.focus();await find()
}

async function resolveTarget(title,query,choose){
 if(query){
  const matches=await call('search',{query})
  const exact=matches.items.filter(s=>s.name===query||(s.kind==='module'&&s.path===query))
  if(exact.length===1&&matches.total<=matches.items.length)return choose(exact[0])
 }
 return pickDefinition(title,query,choose)
}

async function runCommand({command,target,destination}){
 if(command==='refresh'){
  $('notice').textContent=map.parsed?'Refreshed · '+map.parsed+' files parsed':'Up to date · Saved map reused'
  return
 }
 if(command==='debug'){
  if(target){
   const files=await runCall('entries',{query:target})
   const exact=files.items.find(f=>f.path===target)
   if(exact)return reviewScript(exact.id)
  }
  return $('runs').onclick()
 }
 if(command==='export'){
  sheet('Choose a walkthrough to export',closeWalk())
  if(!map.routes.length)body.append(el('p','','Create a walkthrough before exporting.'),button('Walkthroughs',library))
  for(const r of map.routes)body.append(action(r.question,async()=>{
   const {tour}=await walk('open',{route_id:r.id})
   chooseShare(tour)
  },'entry'))
  return
 }
 if(command==='present'&&!target)return library()
 if(command==='open'&&!target)return
 if(command==='open'&&/(?:\.(?:tscn|tres|gd)|(?:^|\/)project\.godot)$/i.test(target)){
  const path=target.replaceAll('\\','/').replace(/^(?:res:\/\/|\.\/)/,'')
  return webOpen('godot-file:'+path,null,0,'godot')
 }
 const labels={open:'Open source',impact:'Inspect impact',trace:'Trace from',explain:'Explain a definition',present:'Start a walkthrough'}
 await resolveTarget(labels[command],target,async s=>{
  await visit(s.id)
  if(selected?.item.id!==s.id)return
  if(command==='explain')return question([s.id])
  if(command==='impact')return impact(s.id,1)
  if(command==='present')return startRoute([s])
  if(command==='trace'){
   if(!destination)return chooseDestination(s)
   return resolveTarget('Trace to',destination,async t=>{
    await jump({op:'route',title:s.name+' → '+t.name,args:{source:s.id,target:t.id,choice:0}})
   })
  }
 })
}
