// A view records its query, not the source it returned. Reopen through the
// current revision so old history never silently supplies obsolete code.
const levels={project:'Project',files:'Files',symbols:'Functions'}
let future=[],current=null,automatic=false,loading=false,projection=null
function subtitle(s){
 if(s.kind==='web')return s.type+' · '+webLocation(s)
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
  query:current.query,code:code&&[code.scrollLeft,code.scrollTop]}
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
function resetNavigation(){
 current=null;stack=[];future=[];selected=null;detail=null;items=[];pageEdges=[];drawResults();automatic=map.definitions>24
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
   context.append(el('small','',subtitle(s)+' · '+total+(total===1?' call':' calls')),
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
 if(start+items.length<total)bar.append(button('Next',()=>page(start+items.length)))
 const unit=spec.op==='browse'?({areas:'items',project:'groups',files:'files',symbols:'symbols'})[spec.args.level]:'symbols'
 $('count').textContent=total>items.length?(start+1)+'–'+(start+items.length)+' of '+total+' '+unit:
  spec.op==='search'&&spec.args.query?total+(total===1?' match':' matches'):''
}
async function jump(spec,remember=true,restore=null,onSuccess=null){
 if(traceMap)traceMap.close()
 const ticket=++epoch
 loading=true
 $('notice').textContent=''
 try{
  const result=await call(spec.op,spec.args)
  if(ticket!==epoch)return
  studio.remember()
  if(remember&&current){
   record(stack,snapshot(spec.args.symbol_id))
   future=[]
  }
  onSuccess?.()
  projection=result
  if(restore)setMode(restore.mode,false)
  current={op:spec.op,args:spec.args,title:spec.title||result.item?.name,picked:restore?.picked}
  if(spec.op==='search')$('query').value=spec.args.query
  else $('query').value=spec.op==='inspect'?(restore?.query??$('query').value):''
  current.path=!!result.alternatives
  current.query=$('query').value
  if(spec.op==='function'){
   current.step=restore?.step??0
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
    stack=stack.filter(live);future=future.filter(live)
    current.args={layer:result.layer,key:result.focus.id,revision:result.revision,offset:spec.args.offset||0}
    current.title=result.focus.name
    $('pages').replaceChildren();$('count').textContent=''
   }else pagination(current,result.total)
   drawResults()
   if(!restore&&current.args.level==='areas'&&current.args.scope)
    document.querySelector('#results .node:not(.boundary)')?.focus({preventScroll:true})
  }
  if(restore){
   if(restore.view)graphView.restore(restore.view)
   if(restore.code)document.querySelector('.open pre')?.scrollTo(...restore.code)
   scrollTo(0,restore.y)
   const target=Array.from(document.querySelectorAll('#results [data-id]')).find(b=>b.dataset.id===restore.from)
   if(!selected&&current.op!=='function')(target||$('query')).focus({preventScroll:true})
  }
 }catch(e){if(ticket===epoch)fail(e)}
 finally{if(ticket===epoch)loading=false}
}
function back(){
 if(stack.length)return restoreAt(stack.length-1)
 if(selected)resetNavigation()
}
function crumb(state){
 const {op,args,title}=state
 if(op==='function')return 'Inside '+title
 if(op==='route'&&state.path)return 'Path '+(args.choice+1)
 if(op==='focus')return title+' · '+({in:'Callers',out:'Callees',both:'Both'})[args.direction]+' '+args.depth
 return title+(args.offset?' · p'+(1+args.offset/24):'')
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
 if(current.op==='web')return webControls(bar,context)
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
