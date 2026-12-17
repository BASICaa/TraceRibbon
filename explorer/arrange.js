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
function createArranger(scene,redraw,zoom){
 const direction=$('direction'),bar=$('arranger'),toggle=$('arrange')
 const picker=$('paintTarget'),palette=$('swatches'),help=$('arrangeHelp')
 const colors=['default','blue','violet','green','amber','red']
 const modes=['auto','horizontal','vertical','radial','free']
 const memory=new Map()
 let nodes=[],edges=[],view,project,scope,editing=false,selectedTile,drag,trace=false
 let past=[],future=[],persistent=true,frame=0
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
 function mount(list,links,data,isTrace){
  nodes=list;edges=links;trace=isTrace
  project='traceribbon.layout.1.'+map.version.project_id
  const saved=read(project)
  direction.value=modes.includes(saved)?saved:'auto'
  direction.querySelector('[value=free]').disabled=trace
  if(trace&&direction.value==='free')direction.value='auto'
  scope=project+'.'+key(JSON.stringify([current?.op,current?.args,data?.item?.id]))
  view={base:'auto',places:{},colors:{}}
  const dataView=trace?null:read(scope)
  if(modes.slice(0,-1).includes(dataView?.base))view.base=dataView.base
  const seen=new Map()
  for(const n of nodes){
   const id=n.identity||n.el.querySelector('[data-id]')?.dataset.id||n.el.textContent
   const count=seen.get(id)||0
   seen.set(id,count+1)
   n.key='n'+key(id)+'_'+count
   n.title=n.el.querySelector('code')?.textContent||'Node'
  }
  for(const e of edges)e.key='e'+key(e.from.key+'|'+e.to.key+'|'+e.kind)
  // Ignore malformed stored values, including non-finite coordinates.
  for(const [id,p] of Object.entries(dataView?.places||{})){
   if(/^n[\w-]+$/.test(id)&&Array.isArray(p)&&p.length===2&&p.every(v=>Number.isFinite(v)&&v>=12&&v<50000))view.places[id]=p
  }
  for(const [id,c] of Object.entries(dataView?.colors||{})){
   if(/^[ne][\w-]+$/.test(id)&&colors.includes(c))view.colors[id]=c
  }
  past=[];future=[];paint()
 }
 function paint(){
  for(const n of nodes){
   n.el.classList.toggle('picked',n===selectedTile)
   n.el.classList.remove('blocked')
   if(view.colors[n.key])n.el.dataset.paint=view.colors[n.key]
   else delete n.el.dataset.paint
  }
  const picked=targets()
  for(const e of edges){
   if(view.colors[e.key])e.line.dataset.paint=view.colors[e.key]
   else delete e.line.dataset.paint
   e.line.classList.toggle('chosen',picked.includes(e))
  }
  for(const b of palette.children)b.setAttribute('aria-pressed',String(picked.length>0&&picked.every(t=>(view.colors[t.key]||'default')===b.value)))
  $('undoLayout').disabled=!past.length
  $('redoLayout').disabled=!future.length
  $('resetLayout').disabled=!Object.keys(view.places).length&&!Object.keys(view.colors).length
 }
 function targets(){
  if(!selectedTile)return []
  const links=[...new Set([...selectedTile.incoming,...selectedTile.out])]
  if(picker.value==='all')return [selectedTile,...links]
  if(picker.value==='lines')return links
  if(picker.value==='node')return [selectedTile]
  return links.filter(e=>e.key===picker.value)
 }
 function select(n){
  selectedTile=n
  help.textContent=n?n.title:'Drag a node or select a line'+(persistent?'':' · Session only')
  help.title=help.textContent
  picker.hidden=palette.hidden=!n
  picker.replaceChildren(new Option('Node','node'))
  if(n&&(n.out.length||n.incoming.length)){
   picker.add(new Option('Node and lines','all'))
   picker.add(new Option('Connected lines','lines'))
   for(const e of new Set([...n.incoming,...n.out])){
    picker.add(new Option((e.from===n?'To '+e.to.title:'From '+e.from.title)+' · '+e.kind,e.key))
   }
  }
  paint()
 }
 function edit(on){
  editing=on
  for(const e of edges)e.line.classList.remove('active')
  for(const n of nodes)n.el.classList.remove('active')
  scene.classList.toggle('arranging',on)
  bar.hidden=!on
  toggle.textContent=on?'Done':'Arrange'
  toggle.setAttribute('aria-pressed',String(on))
  select(null)
 }
 function clear(){
  cancelAnimationFrame(frame);frame=0
  drag=null
  if(editing)edit(false)
  for(const n of nodes)delete n.el.dataset.paint
  nodes=[];edges=[];selectedTile=null
 }
 function state(){return {mode:direction.value,view:structuredClone(view)}}
 function save(){
  write(scope,view);write(project,direction.value);paint()
 }
 function change(fn){
  if(drag)return
  past.push(state());if(past.length>32)past.shift()
  future=[];fn();save()
 }
 function undo(from,to){
  if(!from.length||drag)return
  to.push(state())
  const previous=from.pop()
  direction.value=previous.mode;view=previous.view;save();redraw(true)
 }
 $('undoLayout').onclick=()=>undo(past,future)
 $('redoLayout').onclick=()=>undo(future,past)
 $('resetLayout').onclick=()=>change(()=>{
  if(direction.value==='free')direction.value=view.base
  view.places={};view.colors={};redraw(true)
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
    write(scope,view)
   }
   write(project,direction.value)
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
  if(direction.value!=='free'&&!drag)return radial
  const placed=[],places=direction.value==='free'?view.places:{}
  // Keep moved cards first. Route new cards around them after refresh or expansion.
  const sorted=list.slice().sort((a,b)=>Number(!!places[b.key])-Number(!!places[a.key]))
  for(const n of sorted){
   if(places[n.key])[n.x,n.y]=places[n.key]
   for(let other;(other=placed.find(p=>overlaps(n,p)));)n.y=other.y+other.h+32
   placed.push(n)
  }
  if(drag){
   const n=drag.node
   n.x=drag.x;n.y=drag.y
   n.el.classList.toggle('blocked',nodes.some(p=>p!==n&&overlaps(n,p)))
  }
  return true
 }
 function overlaps(a,b){
  return a.x<b.x+b.w+22&&a.x+a.w+22>b.x&&a.y<b.y+b.h+22&&a.y+a.h+22>b.y
 }
 function move(n,x,y){
  if(nodes.some(p=>p!==n&&overlaps({...n,x,y},p))){
   help.textContent='Leave space between nodes';redraw();return
  }
  change(()=>{
   if(direction.value!=='free'){
    view.base=direction.value;view.places={}
    direction.value='free'
   }
   view.places[n.key]=[x,y]
   redraw()
  })
 }
 function nodeAt(e){return nodes.find(n=>n.el===e.target.closest('.tile'))}
 scene.addEventListener('pointerdown',e=>{
  if(!editing||e.button!==0||drag)return
  const n=nodeAt(e)
  if(!n)return
  select(n)
  drag={id:e.pointerId,node:n,startX:e.clientX,startY:e.clientY,x:n.x,y:n.y,left:n.x,top:n.y}
  scene.setPointerCapture(e.pointerId)
 })
 scene.addEventListener('pointermove',e=>{
  if(!drag||drag.id!==e.pointerId)return
  const dx=e.clientX-drag.startX,dy=e.clientY-drag.startY
  if(!drag.moved&&Math.hypot(dx,dy)<4)return
  drag.moved=true
  drag.x=Math.max(22,Math.min(49000,drag.left+dx/zoom()))
  drag.y=Math.max(22,Math.min(49000,drag.top+dy/zoom()))
  if(!frame)frame=requestAnimationFrame(()=>{frame=0;redraw(false,true)})
 })
 function finish(e,cancel){
  if(!drag||drag.id!==e.pointerId)return
  const d=drag;drag=null
  cancelAnimationFrame(frame);frame=0
  d.node.el.classList.remove('blocked')
  if(cancel||!d.moved){if(d.moved)redraw();return}
  move(d.node,d.x,d.y)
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
  if(n)select(n)
 },true)
 scene.addEventListener('keydown',e=>{
  if(!editing)return
  const n=nodeAt(e),step=e.shiftKey?40:10
  const delta={ArrowLeft:[-step,0],ArrowRight:[step,0],ArrowUp:[0,-step],ArrowDown:[0,step]}[e.key]
  if(n&&delta&&!e.target.closest('pre,textarea,input')){
   e.preventDefault();e.stopPropagation()
   select(n);move(n,Math.max(22,n.x+delta[0]),Math.max(22,n.y+delta[1]))
  }
 })
 document.addEventListener('keydown',e=>{
  if(!editing||e.key!=='Escape'||$('dialog').open)return
  if(drag)finish({pointerId:drag.id},true)
  edit(false);toggle.focus();e.stopImmediatePropagation()
 },true)
 return {mount,clear,base,apply,get editing(){return editing}}
}
