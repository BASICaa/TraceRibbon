// The same canvas handles commands and ordinary clicks. Never synthesize approval.
function confirmWorkspace(data){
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
  await submit(async()=>{summary=await call('initialize')})
  if(!summary)return
  dialog.close()
  document.querySelector('main').inert=false
  document.querySelector('header').inert=false
  load({...data,confirm:null,map:summary}).catch(fail)
 },'primary'))
 body.append(el('code','runReview',data.confirm),el('p','','TraceRibbon will save a project map in .flowpilot, index Python and list companion files by name. Caches, vendor dependencies and build folders are skipped.'),
  el('p','','In Project, choose Explore Godot, Explore web or Explore .NET to read those sources locally. Creating the map runs no project code.'))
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
