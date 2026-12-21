// Web, Godot and .NET references are a private, independently versioned layer on the existing map.
const webOpen=(key=null,revision=null,offset=0,layer=current?.args.layer||'web',lens='behavior')=>jump({op:'web',args:{key,revision,offset,layer,...(layer==='web'?{lens}:{})}})
const isDotNet=()=>current?.args.layer==='dotnet'
const isGodot=()=>current?.args.layer==='godot'
const layerName=()=>isGodot()?'Godot':isDotNet()?'.NET':'Web'
const catalogName=()=>isGodot()?'Scene nodes & symbols':isDotNet()?'C# types':'Resources'
const webName=id=>items.find(n=>n.id===id)?.name
const webEdge=s=>pageEdges.find(e=>e.source===s.id||e.target===s.id)
function webRelation(s){
 if(s.anchor)return 'Selected'
 const edge=webEdge(s)
 return edge.source===s.id?edge.label+' →':'← '+edge.label
}
function followWeb(s){
 if(s.unresolved)return webEvidence(webEdge(s))
 if(s.anchor)return webEvidence()
 return webOpen(s.id,projection.revision)
}
const pythonSearch=$('query').oninput,pythonEnter=$('query').onkeydown
function configureWebSearch(active){
 const input=$('query')
 input.placeholder=active?(isGodot()?'Find a Godot file':isDotNet()?'Find a .NET file':'Find a web file'):'Find a file or function'
 input.setAttribute('aria-label',active?input.placeholder:'Find code')
 input.oninput=active?()=>{
  const q=input.value.trim().toLowerCase()
  const picker=document.querySelector('.webPicker')
  const matches=projection.files.filter(file=>file.path.toLowerCase().includes(q))
  picker.replaceChildren(...matches.map(file=>new Option(file.path,file.id,false,file.path===projection.focus.path)))
  picker.disabled=!matches.length
  if($('resetWeb'))$('resetWeb').hidden=!q&&!current.args.offset&&!projection.counts.filtered_groups
  $('notice').textContent=!matches.length?'No matching files.':q?'Enter opens '+picker.selectedOptions[0].text:''
 }:pythonSearch
 input.onkeydown=active?e=>{
  const id=document.querySelector('.webPicker').value
  if(e.key==='Enter'&&id)webOpen(id,projection.revision)
 }:pythonEnter
}
const webLocation=s=>s.path+(s.line?' · L'+s.line:'')
const usage=s=>s.uses+' consumer'+(s.uses===1?'':'s')
function resourceCatalog(){
 const revision=projection.revision
 sheet(catalogName(),closeWalk())
 const input=field('Find by name, type or file','',120)
 input.type='search'
 input.placeholder=isGodot()?'Scene node, function, class or signal':isDotNet()?'Class, record, interface or file':'Token, image, package, class or environment key'
 const rows=el('div','resourceList')
 const show=(offset=0)=>submit(async()=>{
  const {resources,total}=await call('web',{catalog:input.value.trim(),layer:current.args.layer,revision,offset})
  rows.replaceChildren()
  $('feedback').textContent=total?(offset+1)+'–'+(offset+resources.length)+' of '+total:'No matching resources.'
  for(const entry of resources){
   const b=button('',()=>{dialog.close();webOpen(entry.id,revision)},'entry')
   b.append(el('small','',entry.type),el('code','',entry.name),el('span','',isGodot()?'':isDotNet()?entry.namespace:usage(entry)),el('small','',webLocation(entry)))
   rows.append(b)
  }
  actions.replaceChildren()
  if(offset)actions.append(button('Previous',()=>show(offset-32)))
  if(offset+32<total)actions.append(button('Next',()=>show(offset+32)))
  actions.append(closeWalk())
  dialog.scrollTop=0
 })
 input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();show()}}
 const find=button('Search',()=>show())
 body.append(find,rows)
 show().then(()=>input.focus())
}
function webThumbnail(data){
 if(data.error)return el('small','warning',data.error)
 const canvas=el('canvas','webThumb')
 canvas.setAttribute('role','img')
 canvas.setAttribute('aria-label','Preview of '+projection.focus.name)
 const ctx=canvas.getContext('2d')
 if(data.pixels){
  canvas.width=data.width
  canvas.height=data.height
  const pixels=Uint8ClampedArray.from(atob(data.pixels),c=>c.charCodeAt(0))
  ctx.putImageData(new ImageData(pixels,data.width,data.height),0,0)
 }else{
  const [x,y,w,h]=data.box
  const scale=96/Math.max(w,h)
  canvas.width=Math.max(1,Math.round(w*scale))
  canvas.height=Math.max(1,Math.round(h*scale))
  ctx.scale(scale,scale)
  ctx.translate(-x,-y)
  for(const [kind,color,args] of data.shapes){
   const shape=kind==='path'?new Path2D(args):new Path2D()
   if(kind==='circle')shape.arc(...args,0,Math.PI*2)
   if(kind==='rect')shape.rect(...args)
   ctx.fillStyle=color
   ctx.fill(shape)
  }
 }
 return canvas
}
function requestSites(revision,start=0){
 sheet('Possible routes',closeWalk())
 submit(async()=>{
  const data=await call('web',{revision,layer:'web',http_offset:start})
  body.append(el('strong','',data.sites+' matching sites · '+data.endpoints+' possible handlers'),
   el('small','',data.wrapper_sites+' wrapper calls · '+data.wrapper_endpoints+' possible handlers through wrappers'),
   el('small','','Method and local route pattern match. Proxies, rewrites and the running environment can change delivery.'))
  for(const row of data.rows){
   const b=button('',()=>{dialog.close();webOpen(row.id,revision)},'entry')
   b.append(el('code','',row.method+' '+row.name),el('small','',(row.via||'fetch')+' · '+webLocation(row)+' · '+row.status))
   body.append(b)
  }
  if(start)actions.append(button('Previous',()=>requestSites(revision,start-24)))
  if(start+24<data.sites)actions.append(button('Next',()=>requestSites(revision,start+24)))
 })
}
function webControls(bar,context){
 const {focus,files,omitted,invalid,broken,total,revision}=projection
 for(const edge of pageEdges){
  if(edge.guarded)edge.label=edge.verb+(edge.guarded===edge.size?' · if':' · '+edge.guarded+'/'+edge.size+' conditional')
  const event=edge.sites.find(s=>s.verb==='handles')
  const prop=edge.sites.find(s=>s.verb==='passes')
  const name=event?.detail||(prop?'passes':null)
  if(name&&name.length<=9)edge.label=name+(edge.size>1?' · '+edge.size:'')
 }
 const {offset,key}=current.args
 bar.append(button('Project',()=>browse('project'),'level'),tool(isGodot()?'Reload Godot':isDotNet()?'Reload .NET':'Reload web','refresh',()=>refreshSelection(current)))
 const picker=el('select','webPicker')
 picker.setAttribute('aria-label',layerName()+' file')
 for(const file of files)picker.append(new Option(file.path,file.id,false,file.path===focus.path))
 picker.onchange=()=>webOpen(picker.value,revision)
 bar.append(picker)
 if(projection.http?.sites)bar.append(button('Routes',()=>requestSites(revision),'level'))
 if(projection.resourceCount)bar.append(button(catalogName(),resourceCatalog,'resourceButton'))
 if(!files.some(file=>file.id===focus.id))bar.append(button('Open file',()=>webOpen(files.find(file=>file.path===focus.path).id,revision)))
 if(projection.mixed&&current.args.layer==='web'){
  const design=current.args.lens==='design'
  context.append(button(current.args.lens?'All relations':'Show behavior only',()=>webOpen(key,revision,0,'web',current.args.lens?null:'behavior'),'level'))
  context.append(button(design?'Show behavior':'Show design',()=>webOpen(key,revision,0,'web',design?'behavior':'design'),'level'))
 }
 context.append(button('Follow this action',()=>startAction(focus),'level'))
 if(activeAction&&activeAction.layer===current.args.layer&&activeAction.revision===revision)
  context.append(button('Resume path',()=>showAction(activeAction),'level'))
 if(projection.preview)context.append(webThumbnail(projection.preview))
 context.append(el('strong','',focus.name),el('small','',subtitle(focus)))
 for(const [role,witness] of Object.entries(focus.roles||{})){
  context.append(el('small','',role+' · '+witness.verb+' · '+webLocation(witness)))
 }
 if(focus.type==='signal'&&mode==='list')signalPorts(context)
 if(focus.type==='request')context.append(el('small','',(focus.http_method||'Method unknown')+' via '+(focus.via||'fetch')+' · delivery unknown'))
 if(focus.handler)context.append(el('small','','Server handler · route convention'))
 if(focus.type==='package')context.append(el('small','',focus.version?'Declared '+focus.version:'Version unavailable'))
 if(focus.type==='environment key')context.append(el('small','','Name only'))
 if(focus.namespace)context.append(el('small','',focus.namespace))
 if(focus.uses!=null&&!isDotNet())context.append(el('small','usage',usage(focus)))
 const reset=button('Reset filters',()=>webOpen(key,revision,0,current.args.layer,null))
 reset.id='resetWeb'
 reset.hidden=!$('query').value&&!offset&&!projection.counts.filtered_groups
 context.append(reset)
 if(total)context.append(tool('Relationships · '+total,'bundles',()=>webEvidence()))
 else context.append(el('small','','No supported relationships here.'))
 if(offset)context.append(button('Previous links',()=>webOpen(key,revision,offset-8,current.args.layer,current.args.lens)))
 if(offset+8<total)context.append(button('Next links',()=>webOpen(key,revision,offset+8,current.args.layer,current.args.lens)))
 const skipped=projection.diagnostics?.skipped_ranges
 if(skipped?.length){
  const ranges=el('details','packedRanges')
  ranges.append(el('summary','',skipped.length+' packed arrays skipped'),
   el('small','','Payload lines · '+skipped.map(r=>r[0]).join(', ')))
  context.append(ranges)
 }
 if(broken)context.append(el('small','warning','Syntax error in this file. References unavailable.'))
 if(isDotNet() && projection.semantic)context.append(el('small','',projection.semantic.mode==='syntax'?projection.semantic.reason:'Roslyn · '+projection.semantic.matches+' matches'))
 if(focus.frameworks?.length || focus.startup)context.append(el('small','',[...(focus.frameworks||[]),focus.startup?'Startup candidate':''].filter(Boolean).join(' · ')))
 if(focus.conditional)context.append(el('small','warning','Conditional compilation · flags unknown'))
 if(focus.signature)context.append(el('code','',focus.signature))
 if(projection.partial)context.append(el('small','warning','Partial index · some files or links are outside the graph budget.'))
 if(omitted||invalid)context.append(el('small','warning',[invalid&&invalid+' could not be parsed',omitted&&omitted+' omitted'].filter(Boolean).join(' · ')))
 $('count').textContent=layerName()+' · '+files.length+' files'
}
function signalPorts(parent){
 const ports=el('span','signalPorts')
 for(const [verb,title] of [['emits','→ Emits'],['connects','Listeners →']]){
  const count=projection.ports[verb]
  const port=button(title+' · '+count,()=>webEvidence(null,verb),'level')
  port.disabled=!count
  port.title='All indexed sites. No delivery inferred.'
  ports.append(port)
 }
 parent.append(ports)
}
// Only indexed endpoints are visible. A registration says nothing about delivery.
function sceneRegistration(row,site,receiver){
 const c=site.connection
 const resolved=site.status==='resolved'&&receiver?.type==='function'
 const details=el('dl','signalDetails')
 function field(label,value){
  details.append(el('dt','',label),el('dd','',value))
 }
 field('From',c.sender||'Unknown node')
 field('Signal',c.signal||'Unknown signal')
 field('To',c.receiver||'Unknown node')
 field('Method',c.method?c.method+'()':'Unknown method')
 row.append(el('strong','','Signal connection'),details,
  el('small','',webLocation(site)+' · '+(resolved?'Registered in scene. Execution unknown.':'Callback definition unresolved.')))
 if(!resolved)return
 const controls=el('div','row callbackTools')
 const preview=el('pre','callbackPreview')
 preview.hidden=true
 const toggle=action('Show method',async()=>{
  if(preview.hidden){
   const {item}=await call('web',{layer:'godot',revision:current.args.revision,key:receiver.id,logic:true})
   preview.replaceChildren()
   renderSource(preview,item)
   if(item.truncated)preview.append(el('small','','Partial source'))
  }
  preview.hidden=!preview.hidden
  toggle.textContent=preview.hidden?'Show method':'Hide method'
  toggle.setAttribute('aria-expanded',String(!preview.hidden))
  $('feedback').textContent=''
 })
 toggle.setAttribute('aria-expanded','false')
 controls.append(toggle,button('Function view',()=>{dialog.close();openLogic(receiver.id)}))
 row.append(el('small','callbackLocation',webLocation(receiver)),controls,preview)
}
function webEvidence(only,port,start=0){
 const {offset}=current.args
 sheet(layerName()+' relationships',closeWalk())
 submit(async()=>{
  const data=await call('web',port?{...current.args,port,offset:start}:current.args)
  const edges=port?data.edges.filter(e=>e.verb===port):only?data.edges.filter(e=>e.source===only.source&&e.target===only.target&&e.status===only.status&&(only.relations>1||e.verb===only.verb)):data.edges
  sheet(only?'Source evidence':'Relationships · '+data.focus.name,closeWalk())
  if(!port){
   if(!only||!isGodot())body.append(el('small','',coverageSummary(data)))
   actions.append(button('Coverage',showCoverage))
  }
  if(!edges.length)body.append(el('small','','No supported references.'))
  if(port){
   body.append(el('small','',(port==='emits'?'Emissions':'Registrations · delivery unknown')+' · '+(start+1)+'–'+(start+edges.length)+' of '+data.total))
   if(start)actions.append(button('Previous',()=>webEvidence(null,port,start-8)))
   if(start+8<data.total)actions.append(button('Next',()=>webEvidence(null,port,start+8)))
  }
  if(!port&&!only&&data.total>8)body.append(el('small','','Showing '+(offset+1)+'–'+(offset+edges.length)+' of '+data.total+'. Change pages on the map.'))
  const followed=new Set()
  for(const edge of edges){
   const other=edge.source===data.focus.id?edge.target:edge.source
   const peer=data.items.find(n=>n.id===other)
   const group=el('div','webGroup')
   function addSite(site){
    const row=el('div','webSite')
    if(site.connection&&isGodot()){
     sceneRegistration(row,site,data.items.find(n=>n.id===site.target))
     group.append(row)
     return
    }
    const verb=(site.guard?'Conditional · '+site.guard+' · ':'')+site.verb+(site.detail?' · '+site.detail:'')
    const target=site.target?data.items.find(n=>n.id===site.target)?.name:'Unresolved'
    row.append(el('strong','',data.items.find(n=>n.id===site.source)?.name+' → '+target),
     el('small','',verb+' · '+webLocation(site)+(site.column==null?'':' · byte '+(site.column+1))+' · '+site.status),
     el('pre','',site.code+(site.clipped?'…':'')))
    const source=data.items.find(n=>n.id===site.source)
    if(source&&logicType(source.type)&&source.path===site.path){
     const expand=action('Expand source',async()=>{
      const {item}=await call('web',{layer:current.args.layer,revision:data.revision,key:source.id,logic:true})
      const lines=item.source.split('\n'),at=site.line-item.line
      if(at<0||at>=lines.length){
       expand.textContent='Outside available excerpt'
       return
      }
      const details=el('details'),pre=el('pre')
      details.open=true
      details.append(el('summary','','Source · quoted values hidden'),pre)
      const first=Math.max(0,at-2)
      renderSource(pre,{line:item.line+first,source:lines.slice(first,at+3).join('\n')})
      pre.children[at-first]?.classList.add('highlight')
      expand.replaceWith(details)
     })
     row.append(expand)
    }
    if(peer.unresolved)row.append(el('small','warning',site.detail.startsWith('Ambiguous')?
     'Multiple local declarations match. No target was selected.':site.detail==='Image not found'?'No matching image in the indexed files.':'Dynamic, external or ambiguous reference. No confirmed local target.'))
    for(const option of site.alternatives||[]){
     row.append(el('small','','Possible · '+option.name+' · '+webLocation(option)))
    }
    group.append(row)
   }
   edge.sites.forEach(addSite)
   let shown=edge.sites.length
   if(edge.size>shown){
    const more=action('More sites · '+shown+' of '+edge.size,async()=>{
     const page=await call('web',{...current.args,witness:edge.sites[0].occurrence,site_offset:shown})
     const batch=page.edges[0].sites
     batch.forEach(addSite)
     shown+=batch.length
     if(shown>=edge.size)more.remove()
     else{more.textContent='More sites · '+shown+' of '+edge.size;group.append(more)}
    })
    group.append(more)
   }
   if(!peer.unresolved&&peer.id!==data.focus.id&&!followed.has(peer.id))group.append(tool('Follow '+peer.name,'forward',()=>{dialog.close();followWeb(peer)}))
   followed.add(peer.id)
   body.append(group)
  }
 })
}

// Only this private canvas holds action drafts. Recheck the revision before each hop.
let activeAction=null
const actionTours=new Set()
function startAction(focus){
 showAction({layer:current.args.layer,revision:projection.revision,
  steps:[{target:focus.id,name:focus.name,path:focus.path,line:focus.line,status:'resolved'}]})
}
function showAction(path,offset=0,edit=false){
 sheet('Action path',closeWalk())
 submit(async()=>{
  const {steps,layer,revision}=path,last=steps.at(-1)
  let data
  try{data=await call('web',{layer,revision,key:last.target,action:true,offset})}
  catch(error){
   if(!actionTours.has(path))throw error
   sheet('Archived action tour',closeWalk())
   body.append(el('small','warning','Source changed or unavailable. These saved notes are read-only. Traversal is disabled.'))
   for(const s of steps)body.append(el('strong','',s.name),el('small','',actionLabel(s)),el('p','',s.note||'No note'))
   return
  }
  activeAction=path
  sheet(edit?'Edit action tour':'Action path',closeWalk())
  body.append(el('small','','Static connections · execution unknown. Notes stay in this canvas session.'))
  for(const [i,s] of steps.entries()){
   const row=el('div','webSite')
   row.append(el('strong','',(i+1)+' · '+s.name),el('small','',actionLabel(s)))
   if(s.status!=='resolved')row.style.borderLeft='2px dashed currentColor'
   body.append(row)
   if(edit){
    const note=field('Stop '+(i+1)+' notes',s.note||'',500,2)
    note.oninput=()=>s.note=note.value
   }else if(s.note)row.append(el('p','',s.note))
  }
  actions.append(button('Architecture',()=>{dialog.close();webOpen(last.target,revision,0,layer,null)}))
  if(steps.length>1)actions.append(button('Previous step',()=>showAction({...path,steps:steps.slice(0,-1).map(step=>({...step}))})))
  if(edit){actions.append(button('Done',()=>showAction(path)));return}
  if(steps.length>1)actions.append(button('Edit as tour',()=>{actionTours.add(path);showAction(path,0,true)}))
  body.append(el('small','',data.skipped+' structural or unsupported links skipped.'+
   (data.partial||data.partial_scope?' Partial scan.':'')))
  if(steps.length>=13||!data.total){
   body.append(el('strong','',data.total?'Depth limit · start a new path from Architecture.':'No further supported action. Inspect Architecture.'))
   return
  }
  body.append(el('strong','','Choose next step · '+data.total))
  for(const s of data.steps){
   const cycle=steps.some(prev=>prev.target===s.target)
   const blocked=cycle||!s.target||!['resolved','candidate'].includes(s.status)
   const b=button((cycle?'Cycle · ':blocked?'Stopped · ':'')+(s.name||s.detail||s.verb),
    ()=>showAction({...path,steps:[...steps.map(step=>({...step})),s]}),'entry')
   b.disabled=blocked
   b.append(el('small','',actionLabel(s)),el('small','',s.destination||'No supported destination'))
   if(s.status!=='resolved')b.style.borderLeft='2px dashed currentColor'
   body.append(b)
  }
  if(offset)actions.append(button('Earlier choices',()=>showAction(path,offset-16)))
  if(offset+16<data.total)actions.append(button('More choices',()=>showAction(path,offset+16)))
 })
}
function actionLabel(s){
 return [s.verb||'Start',s.status,s.guard?'Conditional · '+s.guard:'',webLocation(s)+(s.column==null?'':' · byte '+(s.column+1))].filter(Boolean).join(' · ')
}

function coverageSummary(data){
 const c=data.counts
 const here=data.edges.reduce((n,e)=>n+e.size,0)
 const visible=data.edges.reduce((n,e)=>n+e.sites.length,0)
 return 'Selection · '+c.groups+' groups = '+data.edges.length+' on page + '+(data.total-data.edges.length)+' other pages + '+c.filtered_groups+' filtered. '+
  c.sites+' sites = '+visible+' previewed + '+(here-visible)+' grouped behind previews + '+(c.sites-c.filtered_sites-here)+' other pages + '+c.filtered_sites+' filtered. '+
  c.unsupported_sites+' unsupported within the filter. Layer · '+data.files.length+' indexed files, '+data.invalid+' parse issues, '+(data.omitted+(data.excluded_files||0))+' omitted.'
}

async function refreshSelection(view){
 const {key,layer,lens}=view.args
 const saved=snapshot()
 if(view.op==='logic')saved.stepMatch=projection.steps[view.step]
 const ok=await jump({op:'web',args:{key,layer,lens:lens??null,offset:view.args.offset||0,retain:true}},false,view.op==='web'?saved:null)
 if(!ok)return false
 if(projection.retired){
  $('notice').textContent='Selection retired · the previous target is unavailable. Showing the entry view.'
 }else{
  if(view.op==='logic'&&logicType(projection.focus.type)&&!await jump({op:'logic',args:{key,layer,revision:projection.revision,logic:true}},false,saved))return false
  $('notice').textContent=current.stepRetired||projection.resetPage?'Selection retained · previous step or page unavailable.':'Selection retained · relationships refreshed from local files.'
 }
 return true
}
