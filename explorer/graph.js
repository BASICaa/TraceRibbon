// Keep every coordinate in unscaled CSS pixels. The camera scales the entire
// scene once, including source cards, endpoints and direction markers.
const graphView=(()=>{
 const frame=$('viewport'),plane=$('plane'),scene=$('results')
 const ns='http://www.w3.org/2000/svg'
 let nodes=[],edges=[],layers=[],selectedNode,svg
 let width=0,height=0,scale=1,fitMode='auto',drag=null,priorCamera=null
 const arranger=createArranger(scene,(refit,preview)=>{
  if(refit)fitMode='fit'
  layout(preview)
 },()=>scale,isolated=>{
  if(isolated){
   priorCamera=capture()
   fit()
  }else if(priorCamera){
   restore(priorCamera)
   priorCamera=null
  }
 },{capture,restore})
 const svgEl=(tag,attrs)=>{
  const e=document.createElementNS(ns,tag)
  for(const [key,value] of Object.entries(attrs))e.setAttribute(key,value)
  return e
 }
 function clear(){
  observer.disconnect()
  arranger.clear()
  mini.setAttribute('hidden','');mini.replaceChildren();windowBox=null
  for(const n of nodes){
   n.el.classList.remove('tile','active')
   n.el.querySelector('.mapNote')?.remove()
   if(n.peer)n.el.classList.remove('node')
  }
  nodes=[];edges=[];layers=[];selectedNode=null
  scene.replaceChildren()
  scene.removeAttribute('style');plane.removeAttribute('style')
  frame.removeAttribute('tabindex');frame.removeAttribute('aria-label')
  frame.removeAttribute('role')
  $('surface').classList.add('empty')
 }
 function tile(element,peer=false){
  element.classList.add('tile')
  if(peer)element.classList.add('node')
  const n={el:element,peer,rank:0,out:[],incoming:[]}
  nodes.push(n)
  return n
 }
 function connect(from,to,kind,link){
  if(!from||!to)return
  const edge={from,to,kind}
  // Individual call sites and unresolved web nodes can change ordinal when
  // a neighboring reference disappears. Group those by evidence instead.
  if(link?.direction){
   edge.site=[link.direction,link.peer?.id,link.path,link.line,link.column,link.expression,link.caller_hash]
   edge.location=link.path+' · L'+link.line+' · col '+(link.column+1)
  }else if(link?.sites&&kind==='unresolved'){
   const site=link.sites[0]
   edge.site=[link.source,link.target,current?.args?.revision,site.path,site.line,site.verb,site.detail,site.code]
   edge.location=site.path+' · L'+site.line+' · '+(site.status||'unresolved')
  }
  if(link?.sites){
   const badge=button(link.label,()=>webEvidence(link),'bundle webLink')
   badge.setAttribute('aria-label','Inspect '+link.label+' · '+webName(link.source)+' → '+webName(link.target))
   edge.badge=badge;scene.append(badge)
  }else if(link?.count){
   const badge=button(String(link.count),()=>openBundle(link),'bundle')
   badge.title=from.el.querySelector('code').textContent+' → '+to.el.querySelector('code').textContent
   badge.setAttribute('aria-label','Inspect '+link.count+(link.count===1?' call · ':' calls · ')+badge.title)
   edge.badge=badge;scene.append(badge)
  }
  from.out.push(edge);to.incoming.push(edge)
  edges.push(edge)
 }
 function overview(items,links){
  const index=new Map()
  for(const s of items){
   const card=el('div','card '+s.kind)
   const b=button('',s.traceSelect||(()=>openCard(s)),'node')
   b.dataset.id=s.id;b.setAttribute('aria-expanded','false')
   const name=el('code')
   const info=el('span','symbol')
   let location=s.traceLocation||subtitle(s)
   if(s.kind==='web'&&isGodot()&&s.path&&s.path.split('/').pop()===s.name){
    const folder=s.path.slice(0,-s.name.length).replace(/\/$/,'')
    location=s.type+(folder?' · '+folder:'')
   }
   if(s.kind==='module'&&s.size==null&&!s.traceSelect){
    const count=links.filter(link=>link.kind==='defines'&&link.source===s.id).length
    location=count?count+(count===1?' symbol shown':' symbols shown'):'Python file'
   }
   if(s.kind==='module'){
    // Prefer a path or word boundary before breaking a long file name.
    for(const part of s.path.split(/(?<=[/_])/)){
     if(name.hasChildNodes())name.append(el('wbr'))
     name.append(part)
    }
   }
   else if(s.kind==='web'||s.kind==='resource'||s.kind==='folder')name.textContent=s.name
   else{
    const last=s.name.lastIndexOf('.')
    const split=s.kind==='method'?s.name.lastIndexOf('.',last-1)+1:last+1
    name.append(el('bdi','prefix',s.name.slice(0,split)),document.createTextNode(s.name.slice(split)))
   }
   if(s.unresolved)card.classList.add('unknown')
   b.title=s.kind==='web'?s.name+' · '+location:s.name+' · '+s.connections+' call sites'
   info.append(name,el('small','location',location))
   const role=annotateRole(s,b,info)
   if(role)card.dataset.shape=b.dataset.role
   caption(info,s,links)
   b.setAttribute('aria-label',(role||(s.kind==='module'?'File':s.kind))+' '+name.textContent+', '+location)
   if(s.traceSelect){
    b.title=s.name+' · '+location
    b.removeAttribute('aria-expanded')
    b.setAttribute('aria-label',s.name+' · '+location)
   }else areaNode(b,s)
   b.append(symbolIcon(s),info)
   card.append(b)
   if(s.anchor&&s.type==='signal')signalPorts(card)
   if(s.anchor)card.classList.add('anchor')
   if(map.pins.some(p=>p.id===s.id&&p.status==='current'))b.append(icon('pin'))
   if(s.branches)card.append(branchButton(s))
   scene.append(card)
   index.set(s.id,tile(card))
  }
  const wires=new Map()
  for(const e of links){
   if(!e.sites){connect(index.get(e.source),index.get(e.target),e.kind,e);continue}
   const k=JSON.stringify([e.source,e.target,e.status])
   if(!wires.has(k))wires.set(k,{...e,relations:1})
   else{
    const wire=wires.get(k)
    wire.label=String(++wire.relations)+' roles'
   }
  }
  for(const e of wires.values())connect(index.get(e.source),index.get(e.target),e.kind,e)
 }
 function neighborhood(data,graph){
  scene.append(graph)
  selectedNode=tile(graph.querySelector('.open'))
  if(map.layoutConflicts?.[data.item?.id])selectedNode.identity=data.item.id
  const branches=[...graph.querySelector('.connections').children]
  data.links.forEach((link,i)=>{
   const peer=tile(branches[i],!!link.peer)
   peer.identity=link.peer?.id
   if(link.direction==='Called by')connect(peer,selectedNode,'calls',link)
   else connect(selectedNode,peer,link.peer?'calls':'unresolved',link)
  })
  for(let i=0;i<(data.children||[]).length;i++){
   const child=tile(branches[i+data.links.length],true)
   child.identity=data.children[i].id
   connect(selectedNode,child,'defines')
  }
  for(const label of branches.slice(data.links.length+(data.children?.length||0)))label.classList.add('mapNotice')
 }
 function rank(){
  // Temporarily skip DFS back edges for ordering only. They are drawn in the
  // outside lane, along with recursive calls and links spanning several ranks.
  const order=[],seen=new Set(),pending=new Set()
  function visitNode(n){
   if(seen.has(n))return
   seen.add(n);pending.add(n)
   for(const e of n.out){
    if(pending.has(e.to))e.back=true
    else visitNode(e.to)
   }
   pending.delete(n);order.push(n)
  }
  nodes.forEach(visitNode)
  for(const n of order.reverse()){
   for(const e of n.out)if(!e.back)e.to.rank=Math.max(e.to.rank,n.rank+1)
  }
  // Place files adjacent to their first definitions where possible.
  for(const n of nodes)if(n.el.classList.contains('module')&&n.out.length){
   n.rank=Math.max(n.rank,Math.min(...n.out.map(e=>e.to.rank))-1)
  }
  const connected=new Set(edges.flatMap(e=>[e.from,e.to]))
  const loose=nodes.filter(n=>!connected.has(n)&&n!==selectedNode)
  for(const n of nodes)if(!loose.includes(n))(layers[n.rank]??=[]).push(n)
  if(loose.length){
   const count=layers.length||Math.ceil(Math.sqrt(loose.length))
   for(let i=0;i<loose.length;i++){
    const layer=i%count
    layers[layer]??=[]
    layers[layer].push(loose[i])
   }
  }
  layers=layers.filter(Boolean)
  // Group siblings by the position of their parent in the preceding column.
  for(const [i,column] of layers.entries()){
   if(i){
    const parents=new Map()
    for(const [j,n] of layers[i-1].entries())for(const e of n.out){
     if(!parents.has(e.to))parents.set(e.to,j)
    }
    // Keep a file that owns a callee beside the start of its incoming calls.
    const orderOf=n=>parents.get(n)??(n.el.classList.contains('module')?-1:Infinity)
    column.sort((a,b)=>orderOf(a)-orderOf(b))
   }
   for(const n of column)n.rank=i
  }
 }
 function wireLayer(){
  svg=svgEl('svg',{class:'wires','aria-hidden':'true'})
  const defs=svgEl('defs',{})
  for(const [id,d] of [['arrow','M0 0L10 5 0 10Z'],['dot','M5 1.65a3.35 3.35 0 1 1 0 6.7a3.35 3.35 0 1 1 0-6.7']]){
   const marker=svgEl('marker',{id,markerWidth:10,markerHeight:10,refX:id==='dot'?5:12,refY:5,
    markerUnits:'userSpaceOnUse',orient:'auto-start-reverse'})
   marker.append(svgEl('path',{d,fill:'context-stroke'}));defs.append(marker)
  }
  svg.append(defs)
  for(const e of edges){
   e.line=svgEl('path',{class:'wire '+e.kind,'marker-start':'url(#dot)',
    'marker-end':(e.kind==='calls'||e.kind==='web')?'url(#arrow)':'url(#dot)'})
   svg.append(e.line)
   // A wider invisible stroke makes thin and dashed lines selectable.
   e.hit=svgEl('path',{class:'wireHit'})
   svg.append(e.hit)
  }
  scene.prepend(svg)
 }
 // Spread dense Godot neighborhoods over both sides of the focused node.
 // Keep edge direction and reserve a separate port for each relationship.
 function sceneFan(center){
  const peers=nodes.filter(n=>n!==center)
  const split=Math.ceil(peers.length/2)
  const sides=[peers.slice(0,split),peers.slice(split)]
  const gap=22,col=Math.max(...nodes.map(n=>n.w))+148
  const heights=sides.map(side=>side.reduce((sum,n)=>sum+n.h+gap,-gap))
  const h=Math.max(center.h,...heights)
  center.x=col+24;center.y=24+(h-center.h)/2
  const ports=new Map()
  sides.forEach((side,i)=>{
   let y=24+(h-heights[i])/2
   side.forEach((n,j)=>{
    n.x=24+i*col*2;n.y=y;y+=n.h+gap
    ports.set(n,[center.x+i*center.w,center.y+center.h*(j+1)/(side.length+1),n.x+(1-i)*n.w,n.y+n.h/2])
   })
  })
  return e=>{
   const outgoing=e.from===center
   const [x,y,u,v]=ports.get(outgoing?e.to:e.from),m=(x+u)/2
   return outgoing?'M'+x+','+y+' C'+m+','+y+' '+m+','+v+' '+u+','+v:
    'M'+u+','+v+' C'+m+','+v+' '+m+','+y+' '+x+','+y
  }
 }
 function layout(preview=false){
  if(!nodes.length)return
  const inspectWithPanel=selectedNode&&layers.length===3&&!$('studio').hidden
  const narrow=frame.clientWidth<(inspectWithPanel?812:580)
  const compactColumns=inspectWithPanel&&!narrow&&frame.clientWidth<1190
  frame.classList.toggle('compact',narrow&&!selectedNode)
  const orientation=arranger.base()
  const vertical=orientation==='vertical'||(orientation==='auto'&&narrow&&!!selectedNode)
  const compact=narrow&&!selectedNode
  const gap=current?.op==='web'?116:compactColumns?54:vertical?50:compact?46:frame.clientWidth<900?78:120,space=vertical?(compact?38:26):compact?25:38
  const outside=edges.filter(e=>e.to.rank!==e.from.rank+1)
  // Even the first compact card must be inside the saved-layout bounds.
  const margin=outside.length?44:compact?12:22
  // Fit two neighbor columns and the editor in the remaining canvas, leaving arrow gutters.
  const available=frame.clientWidth-2*(margin+gap)
  const editorWidth=Math.min(468,Math.max(350,Math.round(available*.5)))
  let breadth=0,depth=margin
  for(const n of nodes){
   const file=n.el.matches('.module,.folder,.resource')
   const wideFile=file&&n.el.querySelector('code').textContent.length>16
   const w=compactColumns?(n===selectedNode?editorWidth:Math.min(218,Math.floor((available-editorWidth)/2)))
    :n===selectedNode?(narrow?Math.min(420,Math.max(276,frame.clientWidth-44)):Math.min(468,Math.max(394,frame.clientWidth-360)))
    :selectedNode?(narrow?Math.min(198,Math.max(145,(frame.clientWidth-66)/2)):218)
    :compact?128:wideFile?230:file?196:218
   n.el.style.setProperty('--w',w+'px')
  }
  for(const n of nodes){
   n.w=n.el.offsetWidth;n.h=n.el.offsetHeight
   n.along=vertical?n.h:n.w
   n.across=vertical?n.w:n.h
  }
  for(const group of layers){
   group.size=group.reduce((sum,n)=>sum+n.across+space,-space)
   breadth=Math.max(breadth,group.size)
  }
  const rail=outside.length?42+Math.min(outside.length,10)*9:22
  const annotated=edges.some(e=>e.tag)
  for(const group of layers){
   const extent=Math.max(...group.map(n=>n.along))
   let across=rail+(breadth-group.size)/2
   for(const n of group){
    n.u=depth+(extent-n.along)/2;n.v=across
    across+=n.across+space
   }
   depth+=extent+gap
   if(!compact&&!compactColumns&&group.some(n=>n.out.some(e=>e.tag)))depth+=vertical?40:64
  }
  // Center smaller columns on their neighbors while retaining the minimum gap.
  for(const group of layers){
   let end=rail+breadth
   for(const n of [...group].reverse()){
    const neighbors=n.out.map(e=>e.to).concat(n.incoming.map(e=>e.from))
    if(neighbors.length)n.v=neighbors.reduce((sum,b)=>sum+b.v+b.across/2,0)/neighbors.length-n.across/2
    n.v=Math.min(n.v,end-n.across)
    end=n.v-space
   }
   let start=rail
   for(const n of group){
    n.v=Math.max(start,n.v);start=n.v+n.across+space
    n.x=vertical?n.v:n.u;n.y=vertical?n.u:n.v
   }
  }
  depth+=margin-gap;breadth+=rail+22
  width=vertical?breadth:depth;height=vertical?depth:breadth
  const center=orientation==='auto'&&isGodot()&&!compact&&nodes.length>=6&&nodes.find(n=>n.el.classList.contains('anchor'))
  const fan=center&&edges.length===nodes.length-1&&edges.every(e=>(e.from===center)!==(e.to===center))?sceneFan(center):null
  const custom=arranger.apply(nodes,selectedNode)
  const route=custom?canvasRouter(nodes):fan
  if(route){
   width=Math.max(...nodes.map(n=>n.x+n.w))+32
   height=Math.max(...nodes.map(n=>n.y+n.h))+32
  }
  for(const n of nodes){
   n.el.style.setProperty('--x',n.x+'px')
   n.el.style.setProperty('--y',n.y+'px')
  }
  svg.setAttribute('width',width);svg.setAttribute('height',height)
  const point=(u,v)=>vertical?v+','+u:u+','+v
  // Give each connection its own port at both ends.
  for(const n of nodes){
   for(const [ports,other,key] of [[n.out,'to','exit'],[n.incoming,'from','entry']]){
    ports.sort((a,b)=>a[other].v-b[other].v)
    const pitch=Math.min(24,(n.across-28)/Math.max(1,ports.length-1))
    ports.forEach((e,i)=>e[key]=n.v+n.across/2+pitch*(i-(ports.length-1)/2))
   }
  }
  let lane=0
  for(const edge of edges){
   const {from:a,to:b,line,exit:y,entry:w}=edge
   if(route){line.setAttribute('d',route(edge));continue}
   const x=a.u+a.along,z=b.u
   let d='M'+point(x,y)
   if(a===b){
    const mid=a.v+a.across/2
    d='M'+point(x,mid-15)+' C'+point(x+46,mid-32)+' '+point(x+46,mid+32)+' '+point(x,mid+15)
   }else if(b.rank===a.rank+1){
    const bend=(z-x)*.48
    d+=' C'+point(x+bend,y)+' '+point(z-bend,w)+' '+point(z,w)
   }else{
    const top=14+(lane%10)*9
    const turn=compact?8:12
    const gutter=compact?13+(lane%4)*4:18+(lane%5)*5
    const out=x+gutter,into=z-gutter
    lane++
    const dir=into>out?1:-1
    d+=' Q'+point(out,y)+' '+point(out,y-turn)
    d+=' L'+point(out,top+turn)+' Q'+point(out,top)+' '+point(out+dir*turn,top)
    d+=' L'+point(into-dir*turn,top)+' Q'+point(into,top)+' '+point(into,top+turn)
    d+=' L'+point(into,w-turn)+' Q'+point(into,w)+' '+point(z,w)
   }
   line.setAttribute('d',d)
  }
  for(const {hit,line} of edges)hit.setAttribute('d',line.getAttribute('d'))
  const taken=[]
  for(const {badge,line} of edges){
   if(!badge)continue
   badge.hidden=false
   const span=line.getTotalLength(),pad=badge.offsetWidth/2+4,half=badge.offsetHeight/2+4
   const p=[.5,.36,.64,.22,.78].map(t=>line.getPointAtLength(span*t)).find(({x,y})=>
    nodes.every(n=>x<n.x-pad||x>n.x+n.w+pad||y<n.y-half||y>n.y+n.h+half)
    && taken.every(t=>Math.abs(t.x-x)>pad+t.pad||Math.abs(t.y-y)>half+t.half))
   badge.hidden=!p
   if(p){
    taken.push({x:p.x,y:p.y,pad,half});badge.style.left=p.x+'px';badge.style.top=p.y+'px'
   }
  }
  // Evidence badges have first choice. If a route is too tight the full
  // annotation remains available in Notes, without covering an endpoint.
  const strokes=[]
  if(annotated&&!preview)for(const {line} of edges){
   const span=line.getTotalLength(),steps=Math.min(128,Math.ceil(span/8))
   for(let i=1;i<steps;i++)strokes.push(line.getPointAtLength(span*i/steps))
  }
  for(const {tag,line} of edges){
   if(!tag)continue
   tag.hidden=true
   if(preview)continue
   const span=line.getTotalLength()
   placement:for(const pad of [52,34]){
    for(const ratio of [.5,.36,.64,.22,.78]){
     const {x:cx,y:cy}=line.getPointAtLength(span*ratio)
     for(const [x,y] of [[cx,cy-21],[cx,cy+21],[cx+pad+5,cy],[cx-pad-5,cy],[cx,cy-37],[cx,cy+37]]){
      if(x<pad||x>width-pad||y<14||y>height-14)continue
      if(nodes.some(n=>x>n.x-pad&&x<n.x+n.w+pad&&y>n.y-16&&y<n.y+n.h+16))continue
      if(taken.some(t=>Math.abs(t.x-x)<pad+t.pad&&Math.abs(t.y-y)<31))continue
      if(strokes.some(t=>Math.abs(t.x-x)<pad&&Math.abs(t.y-y)<16))continue
      taken.push({x,y,pad})
      tag.style.left=x+'px';tag.style.top=y+'px';tag.style.maxWidth=(2*pad-8)+'px'
      tag.hidden=false
      break placement
     }
    }
   }
  }
  if(preview)return
  scene.style.width=width+'px';scene.style.height=height+'px'
  drawMini()
  if(fitMode)fit(fitMode)
  else resize(scale)
 }
 const mini=$('mini'),toggle=$('toggleMini')
 let windowBox=null
 function drawMini(){
  mini.setAttribute('viewBox','0 0 '+width+' '+height)
  mini.replaceChildren()
  for(const e of edges){
   e.mini=svgEl('path',{d:e.line.getAttribute('d')})
   mini.append(e.mini)
  }
  for(const n of nodes){
   n.mini=svgEl('rect',{x:n.x,y:n.y,width:n.w,height:n.h,rx:9,
    class:n===selectedNode||n.el.classList.contains('anchor')?'marked':'place'})
   mini.append(n.mini)
  }
  arranger.refreshPaths()
  windowBox=svgEl('rect',{class:'window'})
  mini.append(windowBox)
 }
 function updateMini(){
  if(!windowBox)return
  const w=Math.min(width,frame.clientWidth/scale),h=Math.min(height,frame.clientHeight/scale)
  mini.toggleAttribute('hidden',toggle.getAttribute('aria-pressed')!=='true'||(w>=width&&h>=height))
  windowBox.setAttribute('width',w);windowBox.setAttribute('height',h)
  windowBox.setAttribute('x',Math.min(width-w,frame.scrollLeft/scale))
  windowBox.setAttribute('y',Math.min(height-h,frame.scrollTop/scale))
 }
 toggle.onclick=()=>{
  toggle.setAttribute('aria-pressed',String(toggle.getAttribute('aria-pressed')!=='true'))
  updateMini()
 }
 frame.addEventListener('scroll',updateMini)
 function panMini(e){
  const pt=new DOMPoint(e.clientX,e.clientY).matrixTransform(mini.getScreenCTM().inverse())
  fitMode=null
  frame.scrollLeft=scene.offsetLeft+pt.x*scale-frame.clientWidth/2
  frame.scrollTop=scene.offsetTop+pt.y*scale-frame.clientHeight/2
 }
 mini.addEventListener('pointerdown',e=>{
  if(e.button!==0)return
  mini.setPointerCapture(e.pointerId);panMini(e)
 })
 mini.addEventListener('pointermove',e=>{if(mini.hasPointerCapture(e.pointerId))panMini(e)})
 mini.addEventListener('keydown',e=>{
  const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key]
  if(!delta)return
  e.preventDefault();fitMode=null
  frame.scrollBy(delta[0]*frame.clientWidth/3,delta[1]*frame.clientHeight/3)
 })
 function resize(value){
  scale=Math.max(.02,Math.min(2.5,value))
  const w=Math.ceil(width*scale),h=Math.ceil(height*scale)
  plane.style.width=Math.max(w,frame.clientWidth)+'px'
  plane.style.height=Math.max(h,frame.clientHeight)+'px'
  scene.style.left=Math.max(0,(frame.clientWidth-w)/2)+'px'
  scene.style.top=Math.max(0,(frame.clientHeight-h)/2)+'px'
  scene.style.transform='scale('+scale+')'
  frame.style.setProperty('--pitch',scale*20+'px')
  frame.style.setProperty('--origin',(scene.offsetLeft-scale*10)+'px '+(scene.offsetTop-scale*10)+'px')
  $('zoom').textContent=Math.round(scale*100)+'%'
  $('minus').disabled=scale<=.2
  $('plus').disabled=scale>=2.5
  updateMini()
 }
 function fit(type='fit'){
  if(!nodes.length)return
  fitMode=type
  if(priorCamera){
   // Fit the isolated connections without changing the saved card positions.
   const boxes=nodes.filter(n=>n.el.classList.contains('onPath')).map(n=>({x:n.x,y:n.y,width:n.w,height:n.h}))
   for(const e of edges)if(e.line.classList.contains('onPath'))boxes.push(e.line.getBBox())
   const left=Math.min(...boxes.map(b=>b.x)),right=Math.max(...boxes.map(b=>b.x+b.width))
   const top=Math.min(...boxes.map(b=>b.y)),bottom=Math.max(...boxes.map(b=>b.y+b.height))
   resize(Math.min(1,frame.clientWidth/(right-left+32),frame.clientHeight/(bottom-top+32)))
   frame.scrollLeft=scene.offsetLeft+(left+right)*scale/2-frame.clientWidth/2
   frame.scrollTop=scene.offsetTop+(top+bottom)*scale/2-frame.clientHeight/2
   return
  }
  const full=Math.min(frame.clientWidth/width,frame.clientHeight/height)
  const min=type==='auto'?(traceMap ? .91 : selectedNode ? .84 : .64):0
  resize(Math.max(min,Math.min(1,full)))
  const n=selectedNode||nodes.find(n=>n.el.classList.contains('anchor'))
  frame.scrollLeft=n?(n.x+n.w/2)*scale-frame.clientWidth/2:0
  frame.scrollTop=n?Math.min(n.y*scale-14,(n.y+n.h/2)*scale-frame.clientHeight/2):0
 }
 function zoom(value,x=frame.clientWidth/2,y=frame.clientHeight/2){
  if(!nodes.length)return
  const u=(frame.scrollLeft+x-scene.offsetLeft)/scale,v=(frame.scrollTop+y-scene.offsetTop)/scale
  fitMode=null
  resize(value)
  frame.scrollLeft=scene.offsetLeft+u*scale-x
  frame.scrollTop=scene.offsetTop+v*scale-y
 }
 function step(factor,x,y){
  if(!traceMap&&semanticStep(factor,scale,x,y))return
  if(factor<1&&scale<=.2)return
  zoom(Math.max(factor<1 ? .2 : 0,scale*factor),x,y)
 }
 $('minus').onclick=()=>step(1/1.2)
 $('plus').onclick=()=>step(1.2)
 $('fit').onclick=()=>fit()
 $('zoom').onclick=()=>zoom(1)
 frame.addEventListener('keydown',e=>{
  if(e.ctrlKey||e.altKey||e.metaKey||e.target.closest('pre,textarea,input'))return
  const fn={'+':$('plus'),'=':$('plus'),'-':$('minus'),'0':$('zoom'),f:$('fit')}[e.key]
  if(fn){e.preventDefault();fn.click()}
 })
 frame.addEventListener('wheel',e=>{
  if(!e.ctrlKey&&!e.metaKey)return
  e.preventDefault()
  const r=frame.getBoundingClientRect()
  step(Math.exp(-Math.max(-120,Math.min(120,e.deltaY))*.002),e.clientX-r.left,e.clientY-r.top)
 },{passive:false})
 frame.addEventListener('pointerdown',e=>{
  if((mode!=='map'&&!traceMap)||e.pointerType==='touch'||e.button!==0||e.target.closest('.tile,button,.wireHit'))return
  const rect=frame.getBoundingClientRect()
  if(e.clientX-rect.left>=frame.clientWidth||e.clientY-rect.top>=frame.clientHeight)return
  fitMode=null
  drag={id:e.pointerId,x:e.clientX+frame.scrollLeft,y:e.clientY+frame.scrollTop}
  frame.setPointerCapture(e.pointerId);frame.classList.add('dragging')
 })
 frame.addEventListener('pointermove',e=>{
  if(drag?.id!==e.pointerId)return
  frame.scrollLeft=drag.x-e.clientX;frame.scrollTop=drag.y-e.clientY
 })
 frame.addEventListener('lostpointercapture',()=>{drag=null;frame.classList.remove('dragging')})
 function highlight(element){
  if(traceMap||arranger.editing)return
  const tile=element?.closest('.tile')
  const n=nodes.find(x=>x.el===tile)
  for(const item of nodes)item.el.classList.remove('active')
  for(const e of edges){
   const on=e.from===n||e.to===n
   e.line.classList.toggle('active',on)
   if(on){e.from.el.classList.add('active');e.to.el.classList.add('active')}
  }
 }
 scene.addEventListener('pointerover',e=>highlight(e.target))
 scene.addEventListener('pointerleave',()=>highlight(null))
 scene.addEventListener('focusin',e=>highlight(e.target))
 scene.addEventListener('focusout',()=>highlight(null))
 // A pin or inline impact expansion can change card height after the first paint.
 const observer=new ResizeObserver(()=>layout())
 function mount(items,links,data,graph){
  if(!items.length&&!data)return
  $('surface').classList.remove('empty')
  frame.tabIndex=0;frame.setAttribute('role','region')
  frame.setAttribute('aria-label','Code graph. Use plus or minus to zoom, F to fit and arrows to pan.')
  if(data)neighborhood(data,graph)
  else overview(items,links)
  rank();wireLayer()
  arranger.mount(nodes,edges,data,!!traceMap)
  const unresolved=edges.some(e=>e.kind==='unresolved')
  if(data){
   const notes=Array.from(graph.querySelectorAll('.mapNotice'),n=>n.textContent)
   if(notes.length)selectedNode.el.append(el('small','mapNote',notes.join(' ')))
  }
  $('legend').querySelector('.unresolvedKey').hidden=!unresolved
  fitMode='auto'
  layout()
  observer.observe(frame,{box:'border-box'})
  for(const n of nodes)observer.observe(n.el)
 }
 function capture(currentGroup=false){
  if(priorCamera&&!currentGroup)return priorCamera
  return nodes.length?{scale,fitMode,left:frame.scrollLeft,top:frame.scrollTop}:null
 }
 function restore(state){
  if(!nodes.length)return
  fitMode=state.fitMode
  resize(state.scale)
  frame.scrollLeft=state.left;frame.scrollTop=state.top
 }
 // Recorded links use the same measured path as the static map, including self loops.
 function traceEvent(id,caller,reverse,follow,raised){
  const key=n=>n.el.querySelector('.node').dataset.id
  const active=nodes.find(n=>key(n)===id)
  for(const n of nodes){
   n.el.classList.toggle('anchor',n===active)
   n.el.classList.toggle('raised',raised&&n===active)
   n.el.querySelector('.node').setAttribute('aria-current',String(n===active))
  }
  mini.querySelectorAll('rect:not(.window)').forEach((rect,i)=>rect.classList.toggle('marked',nodes[i]===active))
  let path
  for(const e of edges){
   const on=key(e.from)===caller&&key(e.to)===id
   e.line.classList.toggle('travel',on)
   e.line.setAttribute('marker-start',on&&reverse?'url(#arrow)':'url(#dot)')
   e.line.setAttribute('marker-end',on&&reverse?'url(#dot)':'url(#arrow)')
   if(on)path=e.line
  }
  svg?.querySelector('.traceDot')?.remove()
  if(!active)return
  if(follow){
   const start=nodes.find(n=>key(n)===caller)||active
   const center=(a,b,size)=>Math.abs(a-b)*scale<size*.7?(a+b)/2:b
   const x=center(start.x+start.w/2,active.x+active.w/2,frame.clientWidth)
   const y=center(start.y+start.h/2,active.y+active.h/2,frame.clientHeight)
   frame.scrollLeft=scene.offsetLeft+x*scale-frame.clientWidth/2
   frame.scrollTop=scene.offsetTop+y*scale-frame.clientHeight/2
  }
  if(!path)return
  const dot=svgEl('circle',{class:'traceDot',r:6})
  return progress=>{
   if(progress===null){dot.remove();return}
   if(!dot.isConnected)svg.append(dot)
   const p=path.getPointAtLength(path.getTotalLength()*(reverse?1-progress:progress))
   dot.setAttribute('cx',p.x);dot.setAttribute('cy',p.y)
  }
 }
 return {mount,clear,capture,restore,traceEvent}
})()
