// Free placement invalidates the column gutters. Route between the visible
// sides of cards, detouring around intervening boxes via their padded corners.
function canvasRouter(nodes){
 const boxes=nodes.map(n=>[n.x-8,n.y-8,n.x+n.w+8,n.y+n.h+8])
 const corners=boxes.flatMap(([l,t,r,b])=>[[l,t],[l,b],[r,t],[r,b]])
 function clear([x,y],[u,v]){
  for(const [l,t,r,b] of boxes){
   if(Math.min(x,u)>=r||Math.max(x,u)<=l||Math.min(y,v)>=b||Math.max(y,v)<=t)continue
   const dx=u-x,dy=v-y
   if(!dx||!dy)return false
   const a=(l-x)/dx,c=(r-x)/dx,d=(t-y)/dy,f=(b-y)/dy
   if(Math.max(0,Math.min(a,c),Math.min(d,f))<Math.min(1,Math.max(a,c),Math.max(d,f))-1e-8)return false
  }
  return true
 }
 const dist=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1])
 const neighbors=new Map()
 function route(start,end){
  if(clear(start,end))return [start,end]
  const queue=new Set([start]),cost=new Map([[start,0]]),prior=new Map()
  while(queue.size){
   let best=Infinity,at
   for(const p of queue){
    const score=cost.get(p)+dist(p,end)
    if(score<best){at=p;best=score}
   }
   if(clear(at,end)){
    const path=[end]
    for(let p=at;p;p=prior.get(p))path.push(p)
    return path.reverse()
   }
   queue.delete(at)
   if(!neighbors.has(at))neighbors.set(at,corners.filter(p=>p!==at&&clear(at,p)))
   for(const next of neighbors.get(at)){
    const value=cost.get(at)+dist(at,next)
    if(value>=(cost.get(next)??Infinity))continue
    cost.set(next,value);prior.set(next,at);queue.add(next)
   }
  }
  return [start,end] // Only possible while previewing overlapping cards.
 }
 function port(a,b,e){
  const dx=b.x+b.w/2-a.x-a.w/2,dy=b.y+b.h/2-a.y-a.h/2
  const side=Math.abs(dx)/(a.w+b.w)>Math.abs(dy)/(a.h+b.h)
  const links=[...a.incoming,...a.out]
  const fraction=(links.indexOf(e)+1)/(links.length+1)
  const x=side?a.x+(dx>0?a.w:0):a.x+12+(a.w-24)*fraction
  const y=side?a.y+12+(a.h-24)*fraction:a.y+(dy>0?a.h:0)
  return [[x,y],[x+(side?Math.sign(dx)*8:0),y+(side?0:Math.sign(dy)*8)]]
 }
 return e=>{
  const a=e.from,b=e.to
  if(a===b){
   const x=a.x+a.w,y=a.y+a.h/2
   return 'M'+x+','+(y-14)+' c22,-15 22,43 0,28'
  }
  const [start,out]=port(a,b,e),[end,into]=port(b,a,e)
  return 'M'+[start,...route(out,into),end].join(' L')
 }
}

function radialLayout(nodes,center){
 // Keep connected branches adjacent on the ring.
 const seen=new Set([center]),others=[]
 function visit(n){
  if(seen.has(n))return
  seen.add(n);others.push(n)
  for(const e of n.incoming)visit(e.from)
  for(const e of n.out)visit(e.to)
 }
 for(const e of center.incoming)visit(e.from)
 for(const e of center.out)visit(e.to)
 nodes.forEach(visit)
 const diameter=Math.max(0,...others.map(n=>Math.hypot(n.w,n.h)))+48
 const radius=Math.max(Math.hypot(center.w,center.h)/2+diameter/2+26,
  diameter/(2*Math.sin(Math.PI/Math.max(2,others.length))))
 const place=(n,x,y)=>{n.x=x-n.w/2;n.y=y-n.h/2}
 place(center,0,0)
 others.forEach((n,i)=>{
  const angle=i*Math.PI*2/others.length-Math.PI/2
  place(n,radius*Math.cos(angle),radius*Math.sin(angle))
 })
 const left=Math.min(...nodes.map(n=>n.x)),top=Math.min(...nodes.map(n=>n.y))
 for(const n of nodes){n.x+=32-left;n.y+=32-top}
}

// View preferences never enter the source graph, host messages or shared tours.
function createArranger(scene,redraw,zoom,frameGroup,camera){
 const direction=$('direction'),bar=$('arranger'),toggle=$('arrange')
 const picker=$('paintTarget'),palette=$('swatches'),help=$('arrangeHelp')
 const annotate=$('annotate'),notes=$('mapNotes'),weight=$('lineWeight')
 const colors=['default','blue','violet','green','amber','red']
 const modes=['auto','horizontal','vertical','radial','free']
 const memory=new Map()
 const multi=$('multiLayout'),snap=$('snapLayout'),lock=$('lockLayout'),align=$('alignLayout')
 const publish=$('saveLayout'),status=$('layoutStatus')
 let nodes=[],edges=[],view,project,scope,scopeId,revision,editing=false,selection=[],drag,trace=false
 let past=[],future=[],persistent=true,frame=0,adding=false
 let named=[],graph
 const paths=createPathGroups(scene,change,()=>{
  if(picker.value!=='node')return targets().filter(t=>t.line)
  if(selection.length===1)return [...selection[0].incoming,...selection[0].out]
  return edges.filter(e=>selection.includes(e.from)&&selection.includes(e.to))
 },()=>{if(editing)edit(false)},frameGroup)
 function signature(){
  return JSON.stringify([scope,graph,direction.value,view,nodes.map(n=>[n.key,n.x,n.y,n.w,n.h])])
 }
 const organizer=createOrganizer({
  read:()=>({nodes,edges,view,fixed,valid,overlaps}),
  signature,current:value=>editing&&!drag&&!trace&&signature()===value,
  apply:positions=>{
   select(null)
   commit(positions)
   redraw(true)
  }
 })
 function key(text){
  // Stable compact identifiers avoid storing file names or search text.
  let a=2166136261,b=5381
  for(const c of text){a=Math.imul(a^c.codePointAt(0),16777619);b=Math.imul(b,33)^c.codePointAt(0)}
  return (a>>>0).toString(36)+'-'+(b>>>0).toString(36)
 }
 function read(id){
  if(memory.has(id))return memory.get(id)
  try{return JSON.parse(localStorage.getItem(id))}catch{persistent=false;return null}
 }
 function write(id,value){
  memory.set(id,value)
  try{localStorage.setItem(id,JSON.stringify(value))}catch{persistent=false}
 }
 const repair=button('Review layout',()=>{},'level')
 repair.hidden=true
 $('mapTools').append(repair)
 function layoutScope(args,data){
  return key(JSON.stringify([current?.op,args,data?.item?.id],(field,value)=>field==='revision'?undefined:value))
 }
 function reviewLegacy(dataView){
  repair.hidden=true
  if(trace||!current?.args)return
  const items=new Map((projection?.items||[]).map(item=>[item.id,item]))
  const anchor=items.get(current.args.key)
  const prior=current.op==='web'&&anchor?.legacy_id?layoutScope({...current.args,key:anchor.legacy_id}):null
  const saved=prior&&map.layouts?.[prior],local=prior&&read(project+'.'+prior)
  const legacy=saved&&saved.revision!==local?.revision?saved.layout:local
  const lookup=new Map(),visible=new Set(),ambiguous=[]
  for(const n of nodes){
   const item=items.get(n.el.querySelector('[data-id]')?.dataset.id)
   visible.add(n.key)
   if((n.conflict&&!n.conflict.startsWith("owner:"))||item?.conflict){ambiguous.push(n.title);continue}
   if(!item?.legacy_id)continue
   n.legacy='n'+key(item.legacy_id)+'_0'
   lookup.set(n.legacy,n)
  }
  for(const e of edges){
   visible.add(e.key)
   if(!e.from.legacy||!e.to.legacy||e.site)continue
   const id='e'+key(e.from.legacy+'|'+e.to.legacy+'|'+e.kind)
   lookup.set(id,{key:e.key,title:e.from.title+' → '+e.to.title})
  }
  const source=dataView||legacy
  const orphaned=new Set()
  const translate=id=>{
   if(dataView&&visible.has(id))return id
   if(!dataView&&lookup.has(id))return lookup.get(id).key
   orphaned.add(id)
   return id
  }
  function copy(raw){
   const out={...raw}
   for(const field of ['places','colors','annotations','weights']){
    out[field]=Object.fromEntries(Object.entries(raw[field]||{}).map(([k,v])=>[translate(k),v]))
   }
   out.locks=(raw.locks||[]).map(translate)
   out.groups=readLayout(raw).groups.map(g=>({...g,edges:g.edges.map(translate)}))
   return out
  }
  const old=source&&readLayout(source)
  const mapped=old&&copy({...old,mode:source.mode})
  const oldGraph=key(JSON.stringify([nodes.map(n=>n.legacy).sort(),edges.map(e=>'e'+key(e.from.legacy+'|'+e.to.legacy+'|'+e.kind)).sort()]))
  const views=readNamedViews(source?.views,readLayout,modes).map(v=>({...v,
   graph:v.graph===oldGraph?graph:v.graph,layout:copy(v.layout)}))
  if(!ambiguous.length&&!orphaned.size&&(dataView||!legacy))return
  repair.hidden=false
  repair.onclick=()=>{
   sheet('Review layout',closeWalk())
   const target=$('body')
   if(ambiguous.length)target.append(el('p','warning','Repeated definitions · '+ambiguous.join(', ')+'. Confirm ownership before adding a new note.'))
   if(orphaned.size)target.append(el('p','warning',orphaned.size+' saved references are outside this map or changed. Reopen the original source or recreate the markings on verified targets.'))
   if(source){
    for(const [id,entry] of Object.entries(old.annotations)){
     const title=dataView?nodes.find(n=>n.key===id)?.title:lookup.get(id)?.title
     target.append(el('p','',(title||'Check target')+' · '+entry.label+' '+entry.note))
    }
   }
   if(!dataView&&legacy&&mapped){
    target.append(el('p','','An earlier layout used source positions. Check these targets before copying. The original stays available.'))
    for(const n of nodes)if(n.legacy)target.append(el('div','',n.title+' · '+items.get(n.el.querySelector('[data-id]').dataset.id).path))
    if(!orphaned.size&&!ambiguous.length&&modes.includes(mapped.mode)){
     $('actions').append(button('Copy to current map',()=>{
      if(read(scope)||map.layouts?.[scopeId])return dialog.close()
      dialog.close()
      direction.value=mapped.mode
      view=readLayout(mapped)
      named=views
      save();redraw(true)
      repair.hidden=true
     },'primary'))
    }
   }
  }
 }
 function mount(list,links,data,isTrace){
  nodes=list;edges=links;trace=isTrace
  project='traceribbon.layout.1.'+map.version.project_id
  // A web snapshot revision changes on refresh. Its view identity does not.
  scopeId=layoutScope(current?.args,data)
  scope=project+'.'+scopeId
  const saved=trace?null:map.layouts?.[scopeId]
  revision=saved?.revision??null
  const local=read(scope)
  // Never apply a stale draft over a newer project save.
  const dataView=trace?null:(saved&&local?.revision!==revision?saved.layout:local)
  const mode=dataView?.mode||read(project)
  direction.value=modes.includes(mode)?mode:'auto'
  direction.querySelector('[value=free]').disabled=trace
  if(trace&&direction.value==='free')direction.value='auto'
  $('mapViews').hidden=trace
  publish.hidden=map.layouts===undefined
  publish.disabled=map.layouts===null
  status.textContent=publish.disabled?'Project layouts unavailable · Local edits only':
   dataView?.dirty?(persistent?'Local changes':'Session only'):saved?'Project layout':''
  const seen=new Map()
  const witnesses=new Map((projection?.items||[]).map(item=>[item.id,item.witness]))
  for(const n of nodes){
   const id=n.identity||n.el.querySelector('[data-id]')?.dataset.id||n.el.textContent
   const count=seen.get(id)||0
   seen.set(id,count+1)
   n.conflict=map.layoutConflicts?.[id]
   const witness=n.conflict||witnesses.get(id)
   n.key='n'+key(witness?id+'|'+witness:id)+'_'+count
   n.title=n.el.querySelector('code')?.textContent||'Node'
  }
  for(const e of edges){
   e.key='e'+key(e.from.key+'|'+e.to.key+'|'+e.kind)
   e.groupKey=e.site&&!e.from.conflict&&!e.to.conflict?'e'+key(JSON.stringify(e.site)):e.key
  }
  graph=key(JSON.stringify([nodes.map(n=>n.key).sort(),edges.map(e=>e.groupKey).sort()]))
  paths.mount(nodes,edges,trace)
  view=readLayout(dataView)
  named=readNamedViews(dataView?.views,readLayout,modes)
  reviewLegacy(dataView)
  past=[];future=[];paint()
 }
 function readLayout(dataView){
  const view={base:'auto',places:{},colors:{},weights:{},annotations:{},locks:[],snap:dataView?.snap===true}
  if(modes.slice(0,-1).includes(dataView?.base))view.base=dataView.base
  view.groups=readPathGroups(dataView?.groups)
  // Ignore malformed stored values, including non-finite coordinates.
  for(const [id,p] of Object.entries(dataView?.places||{})){
   if(/^n[\w-]+$/.test(id)&&Array.isArray(p)&&p.length===2&&p.every(v=>Number.isFinite(v)&&v>=12&&v<50000))view.places[id]=p
  }
  for(const [id,c] of Object.entries(dataView?.colors||{})){
   if(/^[ne][\w-]+$/.test(id)&&colors.includes(c))view.colors[id]=c
  }
  for(const [id,w] of Object.entries(dataView?.weights||{})){
   if(/^e[\w-]+$/.test(id)&&['fine','medium','bold'].includes(w))view.weights[id]=w
  }
  for(const [id,a] of Object.entries(dataView?.annotations||{})){
   if(/^[ne][\w-]+$/.test(id)&&validNote(a))view.annotations[id]={label:a.label,note:a.note}
  }
  if(Array.isArray(dataView?.locks))view.locks=dataView.locks.filter(k=>typeof k==='string'&&Object.hasOwn(view.places,k))
  return view
 }
 const fixed=n=>view.locks.includes(n.key)
 function validNote(a){
  return typeof a?.label==='string'&&typeof a.note==='string'&&
   [...a.label].length<=40&&[...a.note].length<=500&&(a.label.trim()||a.note.trim())&&
   !/[\n\t]/.test(a.label)&&!/[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]/u.test(a.label+a.note)
 }
 function subject(t){
  return t.line?t.from.title+' → '+t.to.title+' · '+t.kind:t.title
 }
 function marked(){return [...nodes,...edges].filter(t=>view.annotations[t.key])}
 function renderNote(t){
  const entry=view.annotations[t.key]
  if(!entry){t.tag?.remove();t.tag=null;return}
  if(!t.tag){
   t.tag=el('span','authorTag')
   t.tag.dir='auto'
   if(t.line)scene.append(t.tag)
   else t.el.append(t.tag)
  }
  const caption=entry.label||'Note'
  if(t.tag.textContent!==caption)t.tag.textContent=caption
  t.tag.title=['Map note',entry.label,entry.note].filter(Boolean).join('\n')
 }
 function openNote(target){
  const value=view.annotations[target.key]
  const label=el('input'),note=el('textarea')
  label.maxLength=40;note.maxLength=500;note.rows=4
  label.dir=note.dir='auto'
  label.value=value?.label||'';note.value=value?.note||''
  const short=el('label','','Map label · 40 characters'),long=el('label','','Note · 500 characters')
  short.append(label);long.append(note)
  $('heading').textContent=value?'Edit map note':'Add map note'
  $('body').replaceChildren(el('strong','noteSubject',subject(target)),short,long)
  $('feedback').textContent='Apply keeps this note in browser storage when available.'+
   (publish.hidden?'':' Save to project also writes it to the layout file. Anyone with that file can read it.')
  function apply(entry){
   if(entry&&!validNote(entry)){
    $('feedback').textContent='Enter a label or note using plain text.'
    return
   }
   change(()=>{
    if(entry)view.annotations[target.key]=entry
    else delete view.annotations[target.key]
   })
   $('dialog').close()
   redraw()
  }
  const actions=$('actions')
  actions.replaceChildren(button('Cancel',()=>$('dialog').close()))
  if(value)actions.append(button('Remove',()=>apply(null)))
  actions.append(button('Apply',()=>apply({label:label.value.trim(),note:note.value.trim()}),'primary'))
  $('dialog').showModal();label.focus()
 }
 annotate.onclick=()=>openNote(targets()[0])
 notes.onclick=()=>{
  $('heading').textContent='Map notes'
  $('body').replaceChildren(...marked().map(t=>{
   const {label,note}=view.annotations[t.key]
   const row=el('section','noteEntry')
   row.append(el('small','noteSubject',subject(t)))
   if(label)row.append(el('strong','',label))
   if(note)row.append(el('p','',note))
   return row
  }))
  $('feedback').textContent='Added in Arrange. Select a card or line there to edit its note.'
  $('actions').replaceChildren(button('Close',()=>$('dialog').close()))
  $('dialog').showModal()
 }
 weight.onchange=()=>change(()=>{
  for(const t of targets().filter(t=>t.line)){
   if(weight.value)view.weights[t.key]=weight.value
   else delete view.weights[t.key]
  }
 })
 function paint(){
  for(const n of nodes){
   renderNote(n)
   n.el.classList.toggle('picked',selection.includes(n))
   n.el.classList.toggle('fixed',editing&&fixed(n))
   n.el.classList.remove('blocked')
   if(view.colors[n.key])n.el.dataset.paint=view.colors[n.key]
   else delete n.el.dataset.paint
  }
  const picked=targets()
  for(const e of edges){
   renderNote(e)
   if(view.weights[e.key])e.line.dataset.weight=view.weights[e.key]
   else delete e.line.dataset.weight
   if(view.colors[e.key])e.line.dataset.paint=view.colors[e.key]
   else delete e.line.dataset.paint
   e.line.classList.toggle('chosen',picked.includes(e))
  }
  const count=marked().length
  notes.hidden=!count
  notes.textContent='Notes ('+count+')'
  annotate.hidden=picked.length!==1
  annotate.textContent=view.annotations[picked[0]?.key]?'Edit note':'Add note'
  const weights=new Set(picked.filter(t=>t.line).map(t=>view.weights[t.key]||''))
  weight.hidden=!weights.size
  weight.value=weights.size>1?'mixed':[...weights][0]||''
  multi.setAttribute('aria-pressed',String(adding))
  snap.setAttribute('aria-pressed',String(view.snap))
  $('viewport').classList.toggle('snapGrid',editing&&view.snap)
  lock.disabled=!selection.length
  lock.textContent=selection.some(fixed)?'Unlock':'Lock'
  align.disabled=selection.length<2||selection.some(fixed)
  align.querySelector('optgroup:last-child').disabled=selection.length<3
  for(const b of palette.children)b.setAttribute('aria-pressed',String(picked.length>0&&picked.every(t=>(view.colors[t.key]||'default')===b.value)))
  $('undoLayout').disabled=!past.length
  $('redoLayout').disabled=!future.length
  paths.render(view.groups)
  $('resetLayout').disabled=![view.places,view.colors,view.annotations,view.weights].some(m=>Object.keys(m).length)&&!view.snap&&!view.groups.length
 }
 function targets(){
  const links=[...new Set(selection.flatMap(n=>[...n.incoming,...n.out]))]
  if(picker.value==='all')return [...selection,...links]
  if(picker.value==='lines')return links
  if(picker.value==='node')return selection
  return links.filter(e=>e.key===picker.value)
 }
 function select(n,extend=false){
  if(!n)selection=[]
  else if(!extend)selection=[n]
  else if(selection.includes(n))selection=selection.filter(p=>p!==n)
  else selection.push(n)
  const many=selection.length>1,first=selection[0]
  help.textContent=many?selection.length+' selected':first?.title||
   (adding?'Select cards to group them':'Drag a card · Shift + click to select more')
  help.title=help.textContent
  picker.hidden=palette.hidden=!first
  picker.replaceChildren(new Option(many?'Selected nodes':'Node','node'))
  if(selection.some(p=>p.out.length||p.incoming.length)){
   picker.add(new Option(many?'Nodes and lines':'Node and lines','all'))
   picker.add(new Option('Connected lines','lines'))
   if(!many)for(const e of new Set([...first.incoming,...first.out])){
    picker.add(new Option((e.from===first?'To '+e.to.title:'From '+e.from.title)+' · '+e.kind,e.key))
   }
  }
  paint()
 }
 function edit(on){
  editing=on;adding=false
  if(on)paths.unfilter()
  for(const e of edges)e.line.classList.remove('active')
  for(const n of nodes)n.el.classList.remove('active')
  scene.classList.toggle('arranging',on)
  bar.hidden=!on
  toggle.textContent=on?'Done':'Arrange'
  toggle.setAttribute('aria-pressed',String(on))
  select(null)
 }
 function clear(){
  repair.hidden=true
  organizer.reset()
  cancelAnimationFrame(frame);frame=0
  drag=null
  if(editing)edit(false)
  paths.clear()
  $('mapViews').hidden=true
  for(const n of nodes){delete n.el.dataset.paint;n.tag?.remove()}
  notes.hidden=true
  nodes=[];edges=[];selection=[]
 }
 function manualCamera(currentGroup=false){
  const position=camera.capture(currentGroup)
  return position&&!position.fitMode?{scale:position.scale,left:position.left,top:position.top}:null
 }
 function snapshot(){
  const focus=paths.capture()
  if(focus?.only)focus.camera=manualCamera(true)
  return {graph,layout:{...structuredClone(view),mode:direction.value},focus,camera:manualCamera()}
 }
 // Entries are immutable. Undo can retain the previous list without recursively
 // copying every named layout on every drag.
 function state(){return {shot:snapshot(),named}}
 function layoutRecord(){return {...view,mode:direction.value,views:named}}
 function cache(dirty=false){
  write(scope,{...layoutRecord(),revision,dirty})
  write(project,direction.value)
 }
 function save(){
  cache(true);paint()
  status.textContent=publish.disabled?'Project layouts unavailable · Local edits only':
   persistent?'Local changes':'Session only'
 }
 publish.onclick=()=>locked(async()=>{
  if(drag||trace||!editing)return
  try{
   const record=await call('save_layout',{scope:scopeId,revision,layout:layoutRecord()})
   map.layouts[scopeId]=record
   revision=record.revision
   cache()
   status.textContent='Saved to project'
  }catch(err){
   status.textContent=err.message==='layout_conflict'?'Another session saved first. Refresh to load its layout.':
    err.message==='layout_limit'?'Layout storage full. Changes kept locally.':'Could not save. Refresh the map and try again.'
  }
 })
 function change(fn){
  if(drag)return
  past.push(state());if(past.length>32)past.shift()
  future=[];fn();save()
 }
 function undo(from,to){
  if(!from.length||drag)return
  to.push(state())
  const previous=from.pop()
  named=previous.named
  restoreView(previous.shot)
 }
 function restoreView(shot){
  paths.restore(null)
  direction.value=shot.layout.mode
  view=readLayout(structuredClone(shot.layout))
  save();redraw(true)
  if(shot.camera)camera.restore({...shot.camera,fitMode:null})
  if(shot.focus?.only&&editing)edit(false)
  paths.restore(shot.focus)
  if(shot.focus?.camera)camera.restore({...shot.focus.camera,fitMode:null})
 }
 $('mapViews').onclick=()=>{
  if(drag||trace||!nodes.length)return
  showMapViews({
   nodes,edges,graph,view,snapshot,entries:()=>named,
   replace:list=>change(()=>{named=list}),
   open:shot=>{
    past.push(state());if(past.length>32)past.shift()
    future=[]
    if(editing)edit(false)
    restoreView(shot)
   },
   storage:()=>persistent?'Stored in this browser when available.':'Session only.'
  })
 }
 $('undoLayout').onclick=()=>undo(past,future)
 $('redoLayout').onclick=()=>undo(future,past)
 $('resetLayout').onclick=()=>change(()=>{
  if(direction.value==='free')direction.value=view.base
  view.places={};view.colors={};view.weights={};view.annotations={};view.locks=[];view.snap=false;view.groups=[]
  paint();redraw(true)
 })
 picker.onchange=paint
 for(const color of colors){
  const b=button('',()=>change(()=>{
   for(const item of targets()){
    if(color==='default')delete view.colors[item.key]
    else view.colors[item.key]=color
   }
  }))
  b.value=color;b.dataset.paint=color
  b.title=color==='default'?'Default color':color[0].toUpperCase()+color.slice(1)
  b.setAttribute('aria-label',b.title);palette.append(b)
 }
 toggle.onclick=()=>edit(!editing)
 direction.onchange=()=>{
  if(!trace){
   if(direction.value==='free'&&!Object.keys(view.places).length){
    const previous=read(project)
    if(modes.slice(0,-1).includes(previous))view.base=previous
   }
   save()
  }
  if(direction.value==='free'&&!trace)edit(true)
  else if(editing)edit(false)
  redraw(true)
 }
 function base(){return direction.value==='free'?view.base:direction.value}
 function apply(list,focus){
  const radial=base()==='radial'
  if(radial)radialLayout(list,focus||list.find(n=>n.el.classList.contains('anchor'))||
   list.reduce((a,b)=>a.out.length+a.incoming.length>=b.out.length+b.incoming.length?a:b))
  const free=direction.value==='free'
  if(!free&&!drag&&!view.locks.length)return radial
  const placed=[],places=view.places
  const priority=n=>fixed(n)?2:free&&places[n.key]?1:0
  // Keep moved cards first. Route new cards around them after refresh or expansion.
  const sorted=list.slice().sort((a,b)=>priority(b)-priority(a))
  for(const n of sorted){
   if(priority(n))[n.x,n.y]=places[n.key]
   for(let other;(other=placed.find(p=>overlaps(n,p)));)n.y=other.y+other.h+32
   placed.push(n)
  }
  if(drag){
   const blocked=!valid(drag.preview)
   for(const [n,[x,y]] of drag.preview){
    n.x=x;n.y=y
    n.el.classList.toggle('blocked',blocked)
   }
  }
  return true
 }
 function overlaps(a,b){
  return a.x<b.x+b.w+22&&a.x+a.w+22>b.x&&a.y<b.y+b.h+22&&a.y+a.h+22>b.y
 }
 // Compute proposed positions without mutating either the scene or its history.
 function valid(positions){
  const cards=nodes.map(n=>positions.has(n)?{...n,x:positions.get(n)[0],y:positions.get(n)[1]}:n)
  return cards.every((n,i)=>!positions.has(nodes[i])||
   (n.x>=12&&n.y>=12&&n.x<50000&&n.y<50000&&cards.every(p=>p===n||!overlaps(n,p))))
 }
 function commit(positions){
  if(!valid(positions)){
   help.textContent='Leave space between nodes';redraw();return
  }
  change(()=>{
   if(direction.value!=='free'){
    view.base=direction.value
    view.places=Object.fromEntries(nodes.filter(fixed).map(n=>[n.key,[n.x,n.y]]))
    view.locks=Object.keys(view.places)
    direction.value='free'
   }
   for(const [n,p] of positions)view.places[n.key]=p
   redraw()
  })
 }
 function starts(){return new Map(selection.map(n=>[n,[n.x,n.y]]))}
 function translate(initial,anchor,dx,dy){
  const [x,y]=initial.get(anchor)
  if(view.snap){
   dx=Math.round((x+dx)/20)*20-x
   dy=Math.round((y+dy)/20)*20-y
  }
  const points=[...initial.values()]
  dx=Math.max(dx,20-Math.min(...points.map(p=>p[0])))
  dy=Math.max(dy,20-Math.min(...points.map(p=>p[1])))
  return new Map([...initial].map(([n,[a,b]])=>[n,[a+dx,b+dy]]))
 }
 multi.onclick=()=>{
  adding=!adding
  if(!selection.length)select(null)
  else paint()
 }
 snap.onclick=()=>change(()=>{view.snap=!view.snap})
 lock.onclick=()=>change(()=>{
  if(selection.some(fixed)){
   const keys=new Set(selection.map(n=>n.key))
   view.locks=view.locks.filter(k=>!keys.has(k))
  }else{
   for(const n of selection){
    view.locks.push(n.key)
    view.places[n.key]=[n.x,n.y]
   }
  }
  redraw()
 })
 align.onchange=()=>{
  const op=align.value
  align.value=''
  if(!op||selection.length<2||selection.some(fixed))return
  const along=['left','center','right','across'].includes(op)
  const axis=along?'x':'y',size=along?'w':'h'
  const ordered=selection.slice().sort((a,b)=>a[axis]-b[axis])
  const low=ordered[0][axis],high=Math.max(...ordered.map(n=>n[axis]+n[size]))
  const positions=starts()
  const spacing=op==='across'||op==='down'
  const gap=(high-low-ordered.reduce((total,n)=>total+n[size],0))/(ordered.length-1)
  if(spacing&&(ordered.length<3||gap<22)){
   help.textContent='Spread the outer cards farther apart';return
  }
  const fraction={left:0,top:0,center:.5,middle:.5,right:1,bottom:1}[op]
  let cursor=low
  for(const n of ordered){
   positions.get(n)[along?0:1]=spacing?cursor:low+(high-low-n[size])*fraction
   cursor+=n[size]+gap
  }
  commit(positions)
 }
 function nodeAt(e){return nodes.find(n=>n.el===e.target.closest('.tile'))}
 scene.addEventListener('pointerdown',e=>{
  if(!editing||e.button!==0||drag)return
  const n=nodeAt(e)
  if(!n)return
  scene.setPointerCapture(e.pointerId)
  const extend=e.shiftKey||e.ctrlKey||e.metaKey||adding
  const deselect=extend&&selection.includes(n)
  if(!selection.includes(n))select(n,extend)
  if(!selection.includes(n))return
  if(selection.some(fixed)){
   if(deselect){select(n,true);return}
   help.textContent='Unlock before moving';return
  }
  const initial=starts()
  drag={id:e.pointerId,node:n,startX:e.clientX,startY:e.clientY,initial,preview:initial,extend,deselect}
 })
 scene.addEventListener('pointermove',e=>{
  if(!drag||drag.id!==e.pointerId)return
  const dx=e.clientX-drag.startX,dy=e.clientY-drag.startY
  if(!drag.moved&&Math.hypot(dx,dy)<4)return
  drag.moved=true
  drag.preview=translate(drag.initial,drag.node,dx/zoom(),dy/zoom())
  if(!frame)frame=requestAnimationFrame(()=>{frame=0;redraw(false,true)})
 })
 function finish(e,cancel){
  if(!drag||drag.id!==e.pointerId)return
  const d=drag;drag=null
  cancelAnimationFrame(frame);frame=0
  for(const n of d.initial.keys()){
   n.el.classList.remove('blocked')
   ;[n.x,n.y]=d.initial.get(n)
  }
  if(cancel){redraw();return}
  if(!d.moved){
   if(d.deselect)select(d.node,true)
   else if(!d.extend)select(d.node)
   return
  }
  commit(d.preview)
 }
 scene.addEventListener('pointerup',e=>finish(e,false))
 scene.addEventListener('lostpointercapture',e=>finish(e,true))
 scene.addEventListener('click',e=>{
  if(!editing)return
  e.preventDefault();e.stopImmediatePropagation()
  const edge=edges.find(link=>link.hit===e.target||link.badge?.contains(e.target))
  if(edge){
   select(edge.from)
   picker.value=edge.key
   paint()
   return
  }
  const n=nodeAt(e)
  if(n&&e.detail===0)select(n,adding||e.shiftKey)
 },true)
 scene.addEventListener('keydown',e=>{
  if(!editing)return
  const n=nodeAt(e),step=e.shiftKey?40:view.snap?20:10
  const delta={ArrowLeft:[-step,0],ArrowRight:[step,0],ArrowUp:[0,-step],ArrowDown:[0,step]}[e.key]
  if(n&&delta&&!e.target.closest('pre,textarea,input')){
   e.preventDefault();e.stopPropagation()
   if(!selection.includes(n))select(n)
   if(selection.some(fixed)){help.textContent='Unlock before moving';return}
   commit(translate(starts(),n,...delta))
  }
 })
 document.addEventListener('keydown',e=>{
  if(!editing||e.key!=='Escape'||$('dialog').open)return
  if(drag)finish({pointerId:drag.id},true)
  edit(false);toggle.focus();e.stopImmediatePropagation()
 },true)
 return {mount,clear,base,apply,refreshPaths:()=>paths.render(view.groups),get editing(){return editing}}
}
