// A view records its query, not the source it returned. Reopen through the
// current revision so old history never silently supplies obsolete code.
const levels={project:'Project',files:'Files',symbols:'Functions'}
let future=[],current=null,automatic=false,loading=false,projection=null
// A role describes the current source context. It never implies execution.
const nodeRoles=new Map([
 ['function',['Function','Local callable. Inspect its inputs and returns.']],
 ['class',['Class','Owns fields and methods. Ownership does not imply a call.']],
 ['method',['Method','A callable belonging to a class.']],
 ['request',['API request','An outgoing HTTP site. Delivery is unknown.']],
 ['handler',['Server handler','Exported route function identified by convention.']],
 ['server request',['Server request','An HTTP request from a server handler.']],
 ['browser storage',['Storage','Browser storage operations. Keys and values are omitted.']],
 ['state binding',['State','A local state value or setter. Writes are static call sites.']],
 ['local value',['Value','An explicit assignment, argument or result.']],
 ['signal',['Signal','An event declaration linking emitters and listeners.']],
 ['emitter',['Emitter','Publishes an event.']],
 ['listener',['Listener','A callback registration. Only a recording can establish delivery.']]
])
function annotateRole(s,b,info){
 if(s.traceSelect)return ''
 const kind=s.kind==='web'?s.type:s.kind
 const roles=Object.keys(s.roles||{})
 const primary=s.handler?'handler':roles[0]||(kind==='request'?null:kind)
 if(!nodeRoles.has(primary))return ''
 const names=[primary,...roles.filter(r=>r!==primary&&nodeRoles.has(r))].map(r=>nodeRoles.get(r)[0])
 b.dataset.role=primary
 const tag=el('small','nodeRole',names.join(' · '))
 tag.title=nodeRoles.get(primary)[1]
 info.prepend(tag)
 return tag.textContent
}
function showRoleLegend(){
 sheet('Reading the map',closeWalk())
 if(current?.op!=='web' && map.coverage && map.files)actions.append(button('Coverage',showCoverage))
 for(const [role,[label,note]] of nodeRoles){
  const row=el('div','roleSample')
  row.dataset.role=role
  row.append(el('strong','nodeRole',label),el('span','',note))
  body.append(row)
 }
 body.append(el('p','','Static links describe source. A possible route is inferred. Ambiguous or unresolved links need more evidence. Select a connection label to inspect its source.'))
}
function subtitle(s){
 if(s.kind==='web')return (s.boundary?'Outside file · ':'')+s.type+' · '+webLocation(s)
 const outside=s.boundary?'Outside · ':''
 if(s.kind==='resource')return s.resource+' · Name only'
 if(s.kind==='folder')return outside+s.size+(s.size===1?' file':' files')
 if(s.kind==='module')return s.size==null?'Open source':outside+s.size+(s.size===1?' definition':' definitions')
 return s.path+' · L'+s.line+'–'+s.end
}
function snapshot(from){
 const active=document.querySelector('#results .node:focus')
 const code=document.querySelector('.open pre')
 return {...current,from:from||active?.dataset.id||current.picked,y:scrollY,mode,view:graphView.capture(),
  query:current.op==='web'?$('query').value:current.query,focusId:document.activeElement?.id,
  pane:[$('viewport').scrollLeft,$('viewport').scrollTop],code:code&&[code.scrollLeft,code.scrollTop]}
}
function record(destination,state){
 destination.push(state)
 if(destination.length>60)destination.shift()
}
function restoreAt(index){
 const prev=stack[index]
 if(!prev)return
 return jump(prev,false,prev,()=>{
  record(future,snapshot())
  while(stack.length>index+1)record(future,stack.pop())
  stack.pop()
 })
}
function forward(){
 const next=future.at(-1)
 if(next)return jump(next,false,next,()=>{record(stack,snapshot());future.pop()})
}
let startupWrite=Promise.resolve()
function rememberStartup(key){
 const owner=map
 startupWrite=startupWrite.then(()=>saveStartup(owner,key))
 return startupWrite
}
async function saveStartup(owner,key){
 if(owner!==map)return false
 try{
  if(!owner.startup)throw Error()
  owner.startup=await call('save_startup',{key,revision:owner.startup.revision})
  return true
 }catch{
  $('notice').textContent='Startup preference unavailable. Refresh and try again.'
  return false
 }
}
async function launchApp(option,remember){
 const result=await jump({op:'web',args:{layer:option.layer,...(option.layer==='web'?{lens:'behavior'}:{}),key:option.key,revision:null,offset:0},launch:option})
 if(result===false){
  if(!current)await browse('project')
  $('notice').textContent='Entry unavailable. Refresh or choose another application.'
 }else if(result&&remember){
  await rememberStartup(option.key)
 }
}
function launchPicker(bar){
 const choices=map.launch?.options||[]
 if(!choices.length&&!map.startup?.key&&!map.startup?.damaged)return
 const picker=el('select','startupPicker')
 picker.style.maxWidth='165px'
 picker.setAttribute('aria-label','Startup application')
 picker.append(new Option(map.startup?.damaged?'Repair startup…':'Open application…',''))
 for(const c of choices)picker.append(new Option(c.path+(c.profile?' · '+c.profile.replace('run/main_scene','Main'):'')+' · '+c.reason,c.key))
 picker.append(new Option('Restore automatic startup','auto'))
 if(map.startup?.damaged){
  picker.title='Saved startup is damaged. Choose an application or restore automatic startup to back up and replace the damaged file.'
  picker.setAttribute('aria-description',picker.title)
 }
 picker.onchange=async()=>{
  const option=choices.find(c=>c.key===picker.value)
  picker.value=''
  if(option)return launchApp(option,true)
  if(await rememberStartup(null))return resetNavigation()
 }
 bar.append(picker)
}
async function resetNavigation(){
 current=null;stack=[];future=[];selected=null;detail=null;items=[];pageEdges=[];drawResults();automatic=map.definitions>24
 const saved=map.startup?.key
 if(!$('query').value.trim()&&map.launch){
  const option=saved?map.launch.options.find(c=>c.key===saved):map.launch.preferred
  if(option)return launchApp(option,false)
  if(saved||map.launch.options.length&&!map.definitions){
   await browse('project')
   if(saved){
    $('notice').textContent='Saved startup unavailable. Choose another application or restore automatic startup.'
   }
   return
  }
 }
 return search()
}
function search(start=0){
 const query=$('query').value
 future=[]
 if(!query.trim()&&(!map.definitions||map.definitions>24)&&!start)return browse('project')
 return jump({op:'search',args:{query,offset:start},title:query||'Overview'},current?.op!=='search'||!current.args.query)
}
function browse(level,scope=null,title=levels[level]){
 if(level==='project')level='areas'
 return jump({op:'browse',args:{level,scope},title})
}
function openCard(s){
 if(s.inventory)return openInventory(s.inventory)
 if(s.kind==='web')return followWeb(s)
 if(s.kind==='resource'||s.kind==='folder')return pickArea(s)
 if(s.kind==='module'&&s.size>0)return browse('symbols',s.id,s.path)
 return visit(s.id)
}
// Folder selection is local. Only entry requests a new projection.
function pickArea(s){
 current.picked=s.id
 for(const b of document.querySelectorAll('#results .node[aria-pressed]'))
  b.setAttribute('aria-pressed',String(b.dataset.id===s.id))
 areaContext()
}
function enterArea(s){
 pickArea(s)
 return browse('areas',s.id,s.name)
}
function areaNode(b,s){
 if(s.boundary)b.classList.add('boundary')
 if(s.kind!=='folder'&&s.kind!=='resource')return
 b.removeAttribute('aria-expanded')
 b.setAttribute('aria-pressed',String(current?.picked===s.id))
 b.title=(s.path||s.name)+' · '+subtitle(s)
 if(s.kind==='folder'){
  b.ondblclick=()=>enterArea(s)
  b.onkeydown=e=>{
   if(e.key==='Enter'){e.preventDefault();if(!e.repeat)enterArea(s)}
  }
 }
}
function areaContext(){
 const context=$('context'),s=items.find(n=>n.id===current.picked)
 context.replaceChildren()
 if(s){
  const name=el('strong','areaName',s.path||s.name)
  name.title=name.textContent
  context.append(name)
  if(s.kind==='folder'){
   const total=s.connections+s.internal
   context.append(el('small','',subtitle(s)+' · '+(total?total+(total===1?' call':' calls'):'No confirmed calls')),
    tool(s.boundary?'Go to folder':'Open folder','arrow',()=>enterArea(s)))
  }else context.append(el('small','',s.resource+' · Filename only'))
 }else if(items.some(n=>n.kind==='folder')){
  context.append(el('small','','Select a folder to inspect it. Double-click or press Enter to open.'))
 }
 if(projection.godot&&(!s||s.kind==='folder'||s.godot)){
  const button=tool(s?.godot?'Inspect Godot links':'Explore Godot','code',()=>webOpen(s?.godot?s.id:null,null,0,'godot'))
  button.title='Read Godot scenes, project settings and GDScript references locally'
  context.append(button)
 }
 if(projection.dotnet&&!s?.web&&!s?.godot){
  const button=tool(s?.dotnet?'Inspect .NET links':'Explore .NET','code',()=>webOpen(s?.dotnet?s.id:null,null,0,'dotnet'))
  button.title='Read solution, project and C# declarations locally'
  context.append(button)
 }
 if(projection.web&&!s?.dotnet&&!s?.godot){
  const button=tool(s?.web?'Inspect web links':'Explore web','code',()=>webOpen(s?.web?s.id:null))
  button.title='Read supported web files locally and follow their static references'
  context.append(button)
 }
 if(!s&&!current.args.scope)context.append(button('Subsystems',()=>openSystems(),'level'))
 if(projection.limited)context.append(el('small','warning','Companion file limit reached. Some names are omitted.'))
}
function areaTrail(trail){
 const path=[{id:null,name:'Project'},...projection.trail]
 for(const [i,n] of path.entries()){
  if(i)trail.append(icon('arrow'))
  if(i===path.length-1){
   const here=el('span','here',crumb(current))
   here.title=n.name;here.setAttribute('aria-current','page')
   trail.append(here)
  }else{
   const b=button(n.name,()=>{
    const index=stack.findLastIndex(v=>v.args.level==='areas'&&v.args.scope===n.id)
    if(index>=0)return restoreAt(index)
    return browse('areas',n.id,n.name)
   })
   b.title=n.name;b.setAttribute('aria-label','Return to '+n.name)
   trail.append(b)
  }
 }
}
function visit(id,remember=true){
 return jump({op:'inspect',args:{symbol_id:id}},remember)
}
function pagination(spec,total){
 const bar=$('pages'),start=spec.args.offset||0
 bar.replaceChildren()
 const page=offset=>jump({...spec,args:{...spec.args,offset}})
 if(!items.length&&spec.op==='search')bar.append(button('Clear search',()=>{$('query').value='';search();$('query').focus()}))
 if(start)bar.append(button('Previous',()=>page(Math.max(0,start-24))))
 const size=projection.pageSize??items.length
 if(size&&start+size<total)bar.append(button('Next',()=>page(start+size)))
 const unit=spec.op==='system'?'files':spec.op==='browse'?({areas:'items',project:'groups',files:'files',symbols:'symbols'})[spec.args.level]:'symbols'
 $('count').textContent=total>size?(start+1)+'–'+(start+size)+' of '+total+' '+unit:
  spec.op==='search'&&spec.args.query?total+(total===1?' match':' matches'):''
}
async function jump(spec,remember=true,restore=null,onSuccess=null){
 if(traceMap)traceMap.close()
 const origin=remember&&current?snapshot(spec.args.symbol_id):null
 const ticket=++epoch
 loading=true
 $('notice').textContent=''
 try{
  const result=spec.op==='system'?await systemCanvas(spec):await call(spec.op==='logic'?'web':spec.op,spec.args)
  if(ticket!==epoch)return
  studio.remember()
  if(origin){
   record(stack,origin)
   future=[]
  }
  onSuccess?.()
  projection=result
  if(restore)setMode(restore.mode,false)
  current={op:spec.op,args:spec.args,launch:spec.launch,title:spec.title||result.item?.name,picked:restore?.picked}
  if(spec.op==='search')$('query').value=spec.args.query
  else $('query').value=spec.op==='inspect'?(restore?.query??$('query').value):''
  current.path=!!result.alternatives
  current.query=$('query').value
  if(spec.op==='function'||spec.op==='logic'){
   current.step=restore?.step??0
   if(restore?.stepMatch){
    const same=result.steps.map((s,i)=>s.kind===restore.stepMatch.kind&&s.text===restore.stepMatch.text?i:-1).filter(i=>i>=0)
    if(!same.includes(current.step))current.step=same.length===1?same[0]:0
    current.stepRetired=!same.includes(current.step)
   }
   current.title=result.item.name
   selected=null;detail=null;items=[];pageEdges=[]
   $('pages').replaceChildren()
   $('count').textContent=''
   drawResults()
  }else if(spec.op==='inspect'){
   // Keep the original result list with an inspection, even after a detour.
   if(restore){items=restore.list;pageEdges=restore.edges}
   current.list=items;current.edges=pageEdges
   $('pages').replaceChildren()
   $('count').textContent=''
   studio.visited(result.item,!!restore)
   show(result)
  }else{
   selected=null;detail=null
   items=result.items;pageEdges=result.edges||[]
   if(spec.op==='web'){
    // A reloaded web snapshot supersedes history that points at the old tree.
    const live=v=>v.op!=='web'||v.args.layer!==result.layer||v.args.revision===result.revision
    if(spec.args.retain){
     for(const frame of [...stack,...future]){
      if(['web','logic'].includes(frame.op)&&frame.args.layer===result.layer)frame.args={...frame.args,revision:result.revision}
     }
    }else{stack=stack.filter(live);future=future.filter(live)}
    current.args={layer:result.layer,...(result.layer==='web'?{lens:spec.args.lens??null}:{}),key:result.focus.id,revision:result.revision,offset:result.resetPage?0:spec.args.offset||0}
    for(const node of items)node.boundary=node.path!==result.focus.path
    current.title=result.focus.name
    $('pages').replaceChildren();$('count').textContent=''
   }else pagination(current,result.total)
   drawResults()
   if(!restore&&current.args.level==='areas'&&current.args.scope)
    document.querySelector('#results .node:not(.boundary)')?.focus({preventScroll:true})
  }
  if(restore&&!result.retired){
   if(current.op==='web'&&restore.query){
    $('query').value=restore.query
    $('query').oninput()
   }
   if(restore.pane)$('viewport').scrollTo(...restore.pane)
   if(restore.view)graphView.restore(restore.view)
   if(restore.code)document.querySelector('.open pre')?.scrollTo(...restore.code)
   scrollTo(0,restore.y)
   const target=Array.from(document.querySelectorAll('#results [data-id]')).find(b=>b.dataset.id===restore.from)
   if(!selected&&!['function','logic'].includes(current.op))(target||$(restore.focusId)||$('query')).focus({preventScroll:true})
  }
  return true
 }catch(e){if(ticket===epoch){
  fail(e)
  if(spec.args.retain&&['no_web_sources','no_godot_sources','no_dotnet_sources'].includes(e.message)){
   const keep=v=>v.args.layer!==spec.args.layer
   stack=stack.filter(keep);future=future.filter(keep)
   current=null;projection=null;items=[];pageEdges=[];selected=null;detail=null
   $('query').value=''
   drawResults()
   await jump({op:'browse',args:{level:'areas',scope:null},title:'Project'},false)
   $('notice').textContent='Selection retired · this layer has no remaining indexed files.'
   return false
  }
  if(restore&&['stale_snapshot','unknown_reference','unknown_symbol','invalid_scope','web_changed','godot_changed','dotnet_changed'].includes(e.message)){
   const index=stack.indexOf(restore)
   $('notice').textContent='That view is no longer available. '
   $('notice').append(button(index>0?'Try previous parent':'Return to project',()=>index>0?restoreAt(index-1):browse('project')))
  }else if(['unknown_reference','unknown_symbol','invalid_scope','no_web_sources','no_godot_sources','no_dotnet_sources'].includes(e.message)){
   $('notice').textContent='Target unavailable. '
   $('notice').append(button('Return to project',()=>browse('project')))
  }
  return false
 }}
 finally{if(ticket===epoch)loading=false}
}
function back(){
 if(stack.length)return restoreAt(stack.length-1)
 if(selected)resetNavigation()
}
function crumb(state){
 const {op,args,title}=state
 if(op==='function'||op==='logic')return 'Inside '+title
 if(op==='route'&&state.path)return 'Path '+(args.choice+1)
 if(op==='focus')return title+' · '+({in:'Callers',out:'Callees',both:'Both'})[args.direction]+' '+args.depth
 return title+(args.offset?' · p'+(1+args.offset/24):'')
}
function showCoverage(){
 const web=current.op==='web'
 const first=web?projection.coverage:map.coverage
 const args={...current.args}
 function render(data){
  sheet('Coverage · '+data.layer,closeWalk())
  const spec=data.contract
  if(web)body.append(el('small','',coverageSummary(projection)))
  body.append(el('small','',data.sites+' indexed sites · '+data.uncertain_sites+' uncertain, including '+data.unsupported_sites+' unsupported. Refresh rescans local changes. Dynamic behavior may still be missing.'))
  body.append(el('strong','',spec.supports),el('small','',spec.context+' · '+spec.version))
  if(data.helper)body.append(el('small','',data.helper.mode+' · '+data.helper.reason))
  body.append(el('small','',spec.fallback+' Missing links do not rule out callers.'))
  if(data.clipped)body.append(el('small','warning','Graph budget reached. Some relationships were omitted.'))
  const end=data.offset+data.issues.length
  body.append(el('strong','',data.total?'Files and sites to check · '+(data.offset+1)+'–'+end+' of '+data.total:'No recorded gaps within this scope.'))
  for(const entry of data.issues){
   const col=entry.column==null?'':' · byte '+(entry.column+1)
   body.append(el('small','',webLocation(entry)+col+' · '+entry.reason))
  }
  const go=offset=>submit(async()=>{
   if(!offset)return render(first)
   render(web?(await call('web',{...args,coverage_offset:offset})).coverage:await call('coverage',{offset}))
  })
  if(data.offset)actions.append(button('Previous',()=>go(Math.max(0,data.offset-24))))
  if(end<data.total)actions.append(button('Next',()=>go(end)))
 }
 render(first)
}
function navigationBar(){
 const bar=$('levels'),context=$('context')
 bar.replaceChildren();context.replaceChildren();$('trail').replaceChildren()
 $('surface').classList.toggle('webMap',current?.op==='web')
 $('surface').classList.toggle('netMap',current?.args.layer==='dotnet')
 $('surface').classList.toggle('godotMap',isGodot())
 configureWebSearch(current?.op==='web')
 if(!current)return
 if(stack.length||selected)$('focus').append(tool('← Back','back',back,true))
 if(future.length)$('focus').append(tool('Forward →','forward',forward,true))
 const trail=$('trail')
 const areas=current.args.level==='areas'
 context.classList.toggle('areaContext',areas)
 const footer=document.querySelector('footer')
 if(areas&&projection.godot&&!map.files){
  footer.dataset.godot=projection.godot+(projection.limited?'+':'')+(projection.godot===1?' Godot file':' Godot files')+' · Project overview'
 }else delete footer.dataset.godot
 if(areas){
  areaContext()
  if(stack.length||projection.trail.length)areaTrail(trail)
 }else if(stack.length){
  const stops=stack.slice(-2)
  if(stack.length>2)trail.append(el('span','','…'))
  stops.forEach((state,i)=>{
   const b=button(crumb(state),()=>restoreAt(stack.length-stops.length+i))
   b.title=state.title;b.setAttribute('aria-label','Return to '+crumb(state))
   trail.append(b,icon('arrow'))
  })
  const end=el('span','here',crumb(current))
  end.title=current.title;end.setAttribute('aria-current','page')
  trail.append(end)
 }
 const coverage=current.op==='web'?projection.coverage:map.coverage
 if(coverage && current.op==='web')bar.append(button('Coverage',showCoverage,'level'))
 if(mode==='list'&&['web','search','browse'].includes(current.op))bar.append(button('Map key',showRoleLegend,'level'))
 if(current.op==='system'){
  bar.append(button('Project',()=>browse('project')),button('Subsystems',()=>openSystems()))
  context.append(el('strong','',current.title),el('small','','Open a file to inspect its relationships. Dashed cards cross this boundary. Solid arrows show static references. Dashed links are route candidates.'))
  return
 }
 if(current.op==='web'){
  webControls(bar,context)
  launchPicker(bar)
  if(current.launch)context.append(el('small','',current.launch.reason+' · '+current.launch.path))
  return
 }
 if(current.op==='logic'){
  bar.append(button('Back to map',()=>chooseMode('map')))
  return
 }
 if(current.op==='function'){
  bar.append(button('Project',()=>browse('project'),'level'),tool('Choose function','search',chooseFunction))
  return
 }
 const level=areas?(current.args.scope&&!items.some(n=>!n.boundary&&n.kind==='folder')?'files':'project'):current.args.level
 for(const [key,title] of Object.entries(levels)){
  const b=button(title,()=>browse(key),'level')
  b.setAttribute('aria-pressed',String(level===key))
  bar.append(b)
 }
 const label=el('label','automatic'),check=el('input')
 check.type='checkbox';check.checked=automatic
 check.onchange=()=>{automatic=check.checked}
 label.append(check,el('span','','Auto detail'))
 check.setAttribute('aria-label','Auto detail')
 label.title='Zoom in on a node to open it. Zoom out to return.'
 bar.append(label)
 if(areas||current.op==='search')launchPicker(bar)
 if(current.op==='focus'||current.op==='route')pathControls(context)

 const grouped=pageEdges.filter(e=>e.count)
 const count=areas?projection.bundles:grouped.length
 if(!selected&&count)bar.insertBefore(tool('Calls · '+count,'bundles',()=>{
  if(areas)return areaBundles()
  callPairs(grouped)
 }),label)
}
function endpoint(s){
 const name=s.kind==='module'?s.path.split('/').pop():
  s.kind==='folder'?s.name.split('/').pop():s.name.split('.').slice(s.kind==='method'?-2:-1).join('.')
 const part=el('span','callEnd')
 part.append(el('code','',name))
 if(s.path&&s.path!==name)part.append(el('small','',s.path))
 part.title=s.name+(s.path?' · '+s.path:'')
 return part
}
function callPairs(edges,total=edges.length,returnToCalls=()=>callPairs(edges,total)){
 sheet('Who calls what?',closeWalk())
 body.append(el('small','',total+(total===1?' connection':' connections')+' · Select a row to see the lines where the calls appear.'))
 const filter=el('input')
 filter.type='search';filter.placeholder='Filter by function, file or folder'
 filter.setAttribute('aria-label','Filter calls on this page')
 const list=el('div','callPairs')
 const header=el('div','callColumns')
 header.append(el('small','','Caller'),el('span'),el('small','','Target'),el('small','','Sites'))
 body.append(filter,header,list)
 const rows=edges.map(edge=>{
  const get=(id,path)=>path?{kind:'folder',name:path,path}:items.find(s=>s.id===id)
  const a=get(edge.source,edge.caller),b=get(edge.target,edge.callee)
  const row=button('',()=>openBundle(edge,0,returnToCalls),'entry callColumns')
  row.append(endpoint(a),icon('forward'),endpoint(b),el('strong','',edge.count))
  row.setAttribute('aria-label',a.name+' → '+b.name+' · '+edge.count+' call sites')
  list.append(row)
  return {row,text:[a.name,a.path,b.name,b.path].join(' ').toLowerCase()}
 })
 filter.oninput=()=>{
  for(const {row,text} of rows)row.hidden=!text.includes(filter.value.trim().toLowerCase())
  $('feedback').textContent=rows.every(r=>r.row.hidden)?'No matching calls on this page.':''
 }
}
function semanticStep(factor,scale,x,y){
 if(current?.op==='web'||!automatic||loading||current?.op==='route'||current?.op==='focus'||mode!=='map'||current?.op==='inspect'&&factor>1)return false
 if(factor<1&&scale*factor<.48&&stack.length){back();return true}
 if(factor<1||scale*factor<1.6||!items.length)return false
 const rect=$('viewport').getBoundingClientRect()
 const px=rect.left+(x??rect.width/2),py=rect.top+(y??rect.height/2)
 const nodes=[...document.querySelectorAll('#results .card .node')]
 const distance=b=>{
  const r=b.getBoundingClientRect()
  return Math.hypot(px-r.left-r.width/2,py-r.top-r.height/2)
 }
 const closest=nodes.sort((a,b)=>distance(a)-distance(b))[0]
 if(!closest)return false
 const target=items.find(n=>n.id===closest.dataset.id)
 if(target?.kind==='resource')return false
 if(target?.kind==='folder')enterArea(target)
 else closest.click()
 return true
}
function areaBundles(offset=0){
 if(!dialog.open)sheet('Who calls what?',closeWalk())
 submit(async()=>{
  const data=await call('browse',{level:'area_links',scope:current.args.scope,offset})
  callPairs(data.edges,data.total,()=>areaBundles(offset))
  if(offset)actions.append(button('Previous bundles',()=>areaBundles(offset-24)))
  if(offset+data.edges.length<data.total)actions.append(button('More bundles',()=>areaBundles(offset+24)))
 })
}
function openBundle(edge,offset=0,returnToCalls=null){
 const {level,source,target}=edge
 if(!dialog.open)sheet('Call sites',closeWalk())
 submit(async()=>{
  const data=await call('bundle',{level,source,target,offset,scope:edge.scope})
  sheet('Call sites · '+data.total,closeWalk())
  if(returnToCalls)actions.prepend(button('Back to calls',returnToCalls))
  body.append(el('small','','Open the caller to inspect the source. These are resolved static calls.'))
  for(const site of data.sites){
   const b=button('',()=>{dialog.close();visit(site.caller.id)},'entry')
   const pair=el('span','callColumns')
   pair.append(endpoint(site.caller),icon('forward'),endpoint(site.target),el('strong','','L'+site.line))
   b.append(pair,el('small','',site.path+' · L'+site.line+' · col '+(site.column+1)+' · '+site.evidence))
   body.append(b)
  }
  if(offset)actions.append(button('Previous sites',()=>openBundle(edge,offset-24,returnToCalls)))
  if(offset+data.sites.length<data.total)actions.append(button('More sites',()=>openBundle(edge,offset+24,returnToCalls)))
 })
}

function focusOn(s,depth=1,direction='both'){
 return jump({op:'focus',title:'Focus · '+s.name,args:{symbol_id:s.id,depth,direction}})
}
function chooseDestination(s){
 sheet('Route from '+s.name,closeWalk())
 const field=el('input')
 field.type='search';field.placeholder='Find a destination function';field.setAttribute('aria-label','Route destination')
 const list=el('div','destinations')
 body.append(field,el('small','','Search all indexed symbols. Routes follow resolved calls only.'),list)
 let sequence=0
 async function find(offset=0){
  const n=++sequence
  list.replaceChildren()
  try{
   const result=await call('search',{query:field.value,offset})
   if(n!==sequence||!dialog.open)return
   for(const t of result.items){
    if(t.id===s.id)continue
    const b=button(t.name,()=>{
     dialog.close()
     jump({op:'route',title:s.name+' → '+t.name,args:{source:s.id,target:t.id,choice:0}})
    },'entry')
    b.append(el('small','',subtitle(t)))
    list.append(b)
   }
   if(!list.children.length)list.append(el('p','','No other matching definition.'))
   if(offset)list.append(button('Previous',()=>find(offset-24)))
   if(result.total>offset+24)list.append(button('More results',()=>find(offset+24)))
  }catch(e){if(n===sequence)$('feedback').textContent='Search unavailable. Refresh the map and try again.'}
 }
 field.oninput=()=>find()
 field.focus();find()
}
function pathControls(context){
 const args=current.args
 function option(label,key,value){
  const b=button(label,()=>jump({...current,args:{...args,[key]:value}}))
  b.setAttribute('aria-pressed',String(args[key]===value))
  context.append(b)
 }
 if(current.op==='focus'){
  context.append(el('small','eyebrow','Focus'))
  for(const [id,title] of [['both','Both'],['in','Callers'],['out','Callees']])option(title,'direction',id)
  context.append(el('small','','Depth'))
  for(let i=1;i<=3;i++)option(String(i),'depth',i)
  const anchor=items.find(s=>s.anchor)
  context.append(button('Route to…',()=>chooseDestination(anchor)))
  if(projection.limited)context.append(el('small','warning','Showing 24 symbols. Open a nearby node to refocus.'))
 }else{
  context.append(el('strong','',current.title))
  if(projection.reason){
   context.append(el('small','warning',projection.reason==='too_long'?
    'Path exceeds 24 symbols. Choose a closer endpoint.':'No resolved path in this direction. Unresolved calls may still exist.'))
   context.append(button('Reverse direction',()=>jump({op:'route',title:items[1].name+' → '+items[0].name,
    args:{source:args.target,target:args.source,choice:0}})))
   return
  }
  for(let i=0;i<projection.alternatives;i++)option('Path '+(i+1),'choice',i)
  if(projection.limited)context.append(el('small','','Search limited · up to three paths shown'))
  const tour=tool('Tour this path','book',()=>studio.fromPath(items,args))
  tour.classList.add('pathTour')
  context.append(tour)
  if(items.length<=8)context.append(button('Explain route',()=>question(items.map(s=>s.id),args)))
  else context.append(el('small','','Choose a shorter path to ask __HOST_NAME__ (up to 8 symbols).'))
 }
}
function branchButton(s){
 const text='+'+s.branches+' other call'+(s.branches===1?'':'s')+(s.unknown?' · '+s.unknown+' unresolved':'')
 return button(text,()=>showBranches(s),'moreCalls')
}
function showBranches(s,offset=0){
 const shown=pageEdges.filter(e=>e.source===s.id).map(e=>e.target)
 if(!dialog.open)sheet('Other calls',closeWalk())
 submit(async()=>{
  const data=await call('branches',{symbol_id:s.id,shown,offset})
  sheet('Other calls from '+s.name,closeWalk())
  for(const site of data.sites){
   const choose=t=>{dialog.close();visit(t.id)}
   const b=site.peer?button(site.peer.name,()=>choose(site.peer),'entry'):el('div','entry',site.expression+' · '+site.status)
   b.append(el('small','',site.path+' · L'+site.line+' · '+site.evidence))
   if(!site.peer)for(const t of site.candidates)b.append(button('Candidate · '+t.name,()=>choose(t)))
   body.append(b)
  }
  if(offset)actions.append(button('Previous calls',()=>showBranches(s,offset-24)))
  if(offset+data.sites.length<data.total)actions.append(button('More calls',()=>showBranches(s,offset+24)))
 })
}

// Presentation overrides are local to this canvas revision. No semantic edges change.
let systemView={revision:null,moves:new Map()}
function openSystems(offset=0,revision=null){
 sheet('Subsystems',closeWalk())
 submit(async()=>{
  const data=await call('architecture',{offset,revision})
  if(systemView.revision!==data.revision)systemView={revision:data.revision,moves:new Map()}
  const moves=systemView.moves
  const files=new Map(data.files.map(f=>[f.path,f]))
  const group=path=>moves.get(path)||files.get(path)?.group||'Outside inventory'
  const groups=[...new Set(data.files.map(f=>f.group))].sort()
  const summary=el('strong','',groups.length+' groups · '+data.files.length+' files · '+data.total+' possible crossings')
  const rows=el('div','systemGroups')
  const sites=el('div','systemSites')
  const filter=el('input')
  filter.type='search';filter.placeholder='Filter files';filter.setAttribute('aria-label','Filter subsystem files')
  const editor=el('div','systemEditor')
  function edit(file){
   const select=el('select')
   select.setAttribute('aria-label','Visual group')
   for(const name of groups)select.append(new Option(name,name,false,group(file.path)===name))
   editor.replaceChildren(el('code','',file.path),el('small','',file.reason),select,
    button('Move visually',()=>{
     if(select.value===file.group)moves.delete(file.path)
     else moves.set(file.path,select.value)
     editor.replaceChildren()
     draw(select.value)
    }))
   select.focus()
  }
  function draw(open){
   rows.replaceChildren();sites.replaceChildren()
   const query=filter.value.trim().toLowerCase()
   const buckets=new Map(groups.map(name=>[name,[]]))
   for(const file of data.files)if(file.path.toLowerCase().includes(query))buckets.get(group(file.path)).push(file)
   for(const [name,list] of buckets){
    if(!list.length&&query)continue
    const details=el('details')
    const title=el('summary','',name+' · '+list.length)
    details.append(title,button('Open canvas',()=>{
     dialog.close()
     jump({op:'system',title:name,args:{group:name,revision:data.revision,offset:0,filter:filter.value}})
    }))
    const populate=()=>{
     if(details.childElementCount>2)return
     for(const file of list){
      const b=button('',()=>edit(file),'entry')
      b.append(el('code','',file.path),el('small','',moves.has(file.path)?'Visual override · '+file.group:file.reason))
      details.append(b)
     }
    }
    details.ontoggle=()=>{if(details.open)populate()}
    if(name===open||query){details.open=true;populate()}
    rows.append(details)
   }
   for(const site of data.sites){
    const to=site.destination
    const detail=el('details')
    detail.append(el('summary','',site.method+' '+to.pattern+' · '+group(site.path)+' → '+group(to.path)),
     el('code','',webLocation(site)+(site.column==null?'':' · byte '+(site.column+1))),
     el('code','',webLocation(to)+' · '+to.name+' · definition L'+to.definition),
     el('small','','Method and local route match. Deployment and delivery are unknown.'))
    sites.append(detail)
   }
  }
  filter.oninput=()=>draw()
  body.append(summary,el('small','','Select a file to change its group for this canvas revision. Source and connections stay unchanged.'))
  if(data.partial)body.append(el('small','warning','Partial inventory · some sites or files are unavailable.'))
  body.append(filter,editor,rows,el('strong','','Route evidence'),sites)
  if(!data.total)body.append(el('small','','No supported matches in this scope.'))
  actions.append(button('Reset groups',()=>{moves.clear();editor.replaceChildren();draw()}))
  if(offset)actions.append(button('Previous',()=>openSystems(offset-32,data.revision)))
  if(offset+32<data.total)actions.append(button('Next',()=>openSystems(offset+32,data.revision)))
  draw()
 })
}
async function systemCanvas({args}){
 const data=await call('architecture',{revision:args.revision,offset:0})
 const group=f=>systemView.moves.get(f.path)||f.group
 const local=data.files.filter(f=>group(f)===args.group&&f.path.toLowerCase().includes(args.filter.trim().toLowerCase()))
 const shown=local.slice(args.offset,args.offset+24)
 const paths=new Set(shown.map(f=>f.path))
 const outside=new Set()
 const edges=[]
 const inventory=new Set(data.files.map(f=>f.path))
 for(const [a,b,kind] of [...data.crossings.map(pair=>[...pair,'unresolved']),...data.connections.map(pair=>[...pair,'web'])]){
  if(!inventory.has(a)||!inventory.has(b))continue
  if(!paths.has(a)&&!paths.has(b))continue
  if(!paths.has(a))outside.add(a)
  if(!paths.has(b))outside.add(b)
  edges.push({source:a,target:b,kind})
 }
 const cards=shown.concat(data.files.filter(f=>outside.has(f.path)))
 return {items:cards.map(f=>({id:f.path,name:f.path,path:f.path,kind:'resource',resource:group(f),
  inventory:f,boundary:group(f)!==args.group,connections:edges.filter(e=>[e.source,e.target].includes(f.path)).length})),
  edges,total:local.length,pageSize:shown.length}
}
function openInventory(file){
 if(file.module)return browse('symbols',file.module,file.path)
 const runtime=file.group.split(' · ').at(-1)
 if(runtime==='Python'){$('notice').textContent='Source unavailable. Choose another file in this subsystem.';return}
 return webOpen('inventory:'+file.path,null,0,({Godot:'godot','.NET':'dotnet'})[runtime]||'web')
}
