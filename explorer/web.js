// Web, Godot and .NET references are a private, independently versioned layer on the existing map.
const webOpen=(key=null,revision=null,offset=0,layer=current?.args.layer||'web')=>jump({op:'web',args:{key,revision,offset,layer}})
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
function webControls(bar,context){
 const {focus,files,omitted,invalid,broken,total,revision}=projection
 for(const edge of pageEdges){
  const event=edge.sites.find(s=>s.verb==='handles')
  const prop=edge.sites.find(s=>s.verb==='passes')
  const name=event?.detail||(prop?'passes':null)
  if(name&&name.length<=9)edge.label=name+(edge.size>1?' · '+edge.size:'')
 }
 const {offset,key}=current.args
 bar.append(button('Project',()=>browse('project'),'level'),tool(isGodot()?'Reload Godot':isDotNet()?'Reload .NET':'Reload web','refresh',()=>webOpen()))
 const picker=el('select','webPicker')
 picker.setAttribute('aria-label',layerName()+' file')
 for(const file of files)picker.append(new Option(file.path,file.id,false,file.path===focus.path))
 picker.onchange=()=>webOpen(picker.value,revision)
 bar.append(picker)
 if(projection.resourceCount)bar.append(button(catalogName(),resourceCatalog,'resourceButton'))
 if(!files.some(file=>file.id===focus.id))bar.append(button('Open file',()=>webOpen(files.find(file=>file.path===focus.path).id,revision)))
 if(projection.preview)context.append(webThumbnail(projection.preview))
 context.append(el('strong','',focus.name),el('small','',subtitle(focus)))
 if(focus.type==='package')context.append(el('small','',focus.version?'Declared '+focus.version:'Version unavailable'))
 if(focus.type==='environment key')context.append(el('small','','Name only'))
 if(focus.namespace)context.append(el('small','',focus.namespace))
 if(focus.uses!=null&&!isDotNet())context.append(el('small','usage',usage(focus)))
 if(total)context.append(tool('Relationships · '+total,'bundles',()=>webEvidence()))
 else context.append(el('small','','No supported relationships here.'))
 if(offset)context.append(button('Previous links',()=>webOpen(key,revision,offset-8)))
 if(offset+8<total)context.append(button('Next links',()=>webOpen(key,revision,offset+8)))
 if(broken)context.append(el('small','warning','Syntax error in this file. References unavailable.'))
 if(projection.partial)context.append(el('small','warning','Partial index · some files or links are outside the graph budget.'))
 if(omitted||invalid)context.append(el('small','warning',[invalid&&invalid+' could not be parsed',omitted&&omitted+' omitted'].filter(Boolean).join(' · ')))
 $('count').textContent=layerName()+' · '+files.length+' files'
}
function webEvidence(only){
 const {offset}=current.args
 sheet(layerName()+' relationships',closeWalk())
 submit(async()=>{
  const data=await call('web',current.args)
  const edges=only?data.edges.filter(e=>e.source===only.source&&e.target===only.target):data.edges
  sheet(only?'Source evidence':'Relationships · '+data.focus.name,closeWalk())
  if(!edges.length)body.append(el('small','','No supported references.'))
  if(!only&&data.total>8)body.append(el('small','','Showing '+(offset+1)+'–'+(offset+edges.length)+' of '+data.total+'. Change pages on the map.'))
  for(const edge of edges){
   const other=edge.source===data.focus.id?edge.target:edge.source
   const peer=data.items.find(n=>n.id===other)
   const group=el('div','webGroup')
   for(const site of edge.sites){
    const row=el('div','webSite')
    const verb=site.verb+(site.detail?' · '+site.detail:'')
    const target=site.target?webName(site.target):'Unresolved'
    row.append(el('strong','',webName(site.source)+' → '+target),
     el('small','',verb+' · '+webLocation(site)),
     el('pre','',site.code+(site.clipped?'…':'')))
    if(peer.unresolved)row.append(el('small','warning',site.detail.startsWith('Ambiguous')?
     'Multiple local declarations match. No target was selected.':site.detail==='Image not found'?'No matching image in the indexed files.':'Dynamic, external or ambiguous reference. No confirmed local target.'))
    group.append(row)
   }
   if(edge.size>edge.sites.length)group.append(el('small','','First 12 of '+edge.size+' sites shown.'))
   if(!peer.unresolved&&peer.id!==data.focus.id)group.append(tool('Follow '+peer.name,'forward',()=>{dialog.close();followWeb(peer)}))
   body.append(group)
  }
 })
}
