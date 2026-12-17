// Named presentation snapshots and local diagram review.
function validViewName(name){
 return typeof name==='string'&&name.trim()&&name===name.trim()&&[...name].length<=48&&
  !/[\x00-\x1f\x7f\ud800-\udfff]/u.test(name)
}

function readNamedViews(raw,readLayout,modes){
 if(!Array.isArray(raw))return []
 function validCamera(c){
  return c===null||(Number.isFinite(c?.scale)&&c.scale>=.02&&c.scale<=2.5&&
   [c.left,c.top].every(v=>Number.isFinite(v)&&v>=0&&v<=1000000))
 }
 function copyCamera(c){return c&&{scale:c.scale,left:c.left,top:c.top}}
 const views=[]
 for(const item of raw.slice(0,12)){
  if(!validViewName(item?.name)||views.some(v=>v.name.toLowerCase()===item.name.toLowerCase()))continue
  const {name,graph,layout,focus,camera}=item
  if(typeof graph!=='string'||!/^[a-z0-9]{1,7}-[a-z0-9]{1,7}$/.test(graph)||
     !modes.includes(layout?.mode)||'views' in layout)continue
  const clean={...readLayout(layout),mode:layout.mode}
  if(focus!==null&&(typeof focus?.only!=='boolean'||!clean.groups.some(g=>g.name===focus.name)))continue
  if(!validCamera(camera)||!validCamera(focus?.camera??null))continue
  const selection=focus&&{name:focus.name,only:focus.only}
  if(selection?.only)selection.camera=copyCamera(focus.camera??null)
  views.push({name,graph,layout:clean,focus:selection,camera:copyCamera(camera)})
 }
 return views
}

function showMapViews(model){
 const dialog=$('dialog'),body=$('body'),actions=$('actions'),feedback=$('feedback')
 const close=()=>dialog.close()
 function page(title){
  $('heading').textContent=title
  body.replaceChildren()
  actions.replaceChildren()
  feedback.textContent=''
  dialog.scrollTop=0
 }
 function nameField(value=''){
  const field=el('label','viewName','View name'),input=el('input')
  input.value=value;input.maxLength=48;input.dir='auto';input.placeholder='e.g. Delivery overview'
  field.append(input)
  return {field,input}
 }
 function save(input,original,replace){
  const name=input.value.trim(),entries=model.entries()
  if(!validViewName(name)||entries.some(e=>e!==original&&e.name.toLowerCase()===name.toLowerCase())){
   feedback.textContent='Enter a unique view name.'
   input.focus();return
  }
  const record={...(replace?model.snapshot():original),name}
  model.replace(original?entries.map(e=>e===original?record:e):[...entries,record])
  library('Saved “'+name+'”. ')
 }
 function manage(item){
  page('Manage view')
  const {field,input}=nameField(item.name)
  body.append(field,button('Rename',()=>save(input,item,false)))
  const replace=button('Replace with current map',()=>save(input,item,true))
  const remove=button('Delete view',()=>{
   model.replace(model.entries().filter(e=>e!==item))
   library('View removed. ')
  })
  body.append(el('small','','Replace overwrites the saved arrangement with your current map. Undo changes in Arrange.'),replace,remove)
  actions.append(button('Back',()=>library()))
  input.focus()
 }
 function library(message=''){
  page('Map views')
  const entries=model.entries()
  if(entries.length<12){
   const {field,input}=nameField()
   const row=el('div','viewSave')
   const create=button('Save view',()=>save(input,null,true))
   input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)create.click()}
   row.append(field,create);body.append(row)
  }else body.append(el('small','','12 views saved. Delete one to make room.'))
  if(!entries.length)body.append(el('small','','Save this layout, zoom and path selection to switch back later.'))
  for(const entry of entries){
   const row=el('div','pathRow')
   const open=button('',()=>{close();model.open(entry)},'pathChoice')
   const mode=entry.layout.mode
   const details=entry.focus?(entry.focus.only?'Only ':'Highlight ')+entry.focus.name:'Full map'
   open.disabled=entry.graph!==model.graph
   open.append(el('strong','',entry.name),el('small','',open.disabled?'Map changed · review before replacing':mode+' · '+details))
   const edit=button('Manage',()=>manage(entry))
   edit.setAttribute('aria-label','Manage '+entry.name)
   row.append(open,edit);body.append(row)
  }
  feedback.textContent=message+model.storage()+($('saveLayout').hidden?'':' Arrange → Save to project stores all views, including notes, in the project layout file.')
  actions.append(button('Close',close),button('Review export',review,'primary'))
  if(!dialog.open)dialog.showModal()
  body.querySelector('input,button:enabled')?.focus()
 }
 function review(){
  page('Review SVG export')
  const preview=el('div','viewPreview'),inventory=el('details','viewInventory')
  const names=el('input'),labels=el('input')
  function option(input,caption){
   const field=el('label','viewOption')
   input.type='checkbox';input.onchange=draw
   field.append(input,document.createTextNode(caption))
   return field
  }
  let content
  function draw(){
   const {svg,text}=viewDiagram(model,names.checked,labels.checked)
   content=new XMLSerializer().serializeToString(svg)
   preview.replaceChildren(svg)
   inventory.replaceChildren(el('summary','','Review all exported text'),el('p','',text.join('\n')))
  }
  body.append(el('small','','The whole visible map is included, even beyond the viewport. Only this group limits the diagram to that path.'),
   option(names,'Include card names, which may contain file paths'),
   option(labels,'Include visible annotation labels'),preview,inventory)
  feedback.textContent='Check for sensitive text. The SVG excludes source bodies, notes, view names and recorded values.'
  actions.append(button('Back',()=>library()),button('Download SVG',()=>{
   const url=URL.createObjectURL(new Blob([content],{type:'image/svg+xml;charset=utf-8'}))
   const link=document.createElement('a')
   link.href=url;link.download='traceribbon-map.svg';link.click()
   setTimeout(()=>URL.revokeObjectURL(url),60000)
   close()
  },'primary'))
  draw();names.focus()
 }
 library()
}

// Draw a new image from geometry and explicitly selected text. Never clone
// source cards, tooltips, DOM identifiers, or layout records into the download.
function viewDiagram(model,names,labels){
 const visible=e=>!e.classList.contains('pathHidden')
 const cards=model.nodes.filter(n=>visible(n.el)),lines=model.edges.filter(e=>visible(e.line))
 const theme=getComputedStyle(document.documentElement)
 const color=name=>theme.getPropertyValue('--'+name).trim()
 const paint=(item,fallback)=>color(({blue:'file',green:'str',violet:'keyword',amber:'number',red:'danger'})[model.view.colors[item.key]]||fallback)
 const text=[]
 const make=(tag,attrs={})=>{
  const node=document.createElementNS('http://www.w3.org/2000/svg',tag)
  for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value)
  return node
 }
 const svg=make('svg',{'font-family':'monospace','font-size':13,role:'img'})
 const bounds=cards.map(n=>({x:n.x,y:n.y,width:n.w,height:n.h}))
 const tags=[]
 for(const e of lines){
  if(!e.previewPath)bounds.push(e.line.getBBox())
  const tag=e.tag,label=labels&&model.view.annotations[e.key]?.label
  if(!label||!tag||tag.hidden)continue
  const x=parseFloat(tag.style.left),y=parseFloat(tag.style.top),width=parseFloat(tag.style.maxWidth)
  const box={x:x-width/2,y:y-12,width,height:24}
  bounds.push(box);tags.push({label,box})
 }
 const start=Math.min(...bounds.map(b=>b.x))-24,top=Math.min(...bounds.map(b=>b.y))-60
 const extent=Math.max(...bounds.map(b=>b.x+b.width))-start+24
 const w=Math.max(400,extent),left=start-(w-extent)/2
 const h=Math.max(...bounds.map(b=>b.y+b.height))-top+54
 svg.setAttribute('viewBox',[left,top,w,h].join(' '))
 svg.setAttribute('width',Math.ceil(w));svg.setAttribute('height',Math.ceil(h))
 const metrics=document.createElement('canvas').getContext('2d')
 metrics.font='13px monospace'
 function caption(value,x,y,fill,width){
  const chars=[...value.replace(/[\x00-\x1f\u202a-\u202e\u2066-\u2069\ufffe\uffff\ud800-\udfff]/gu,' ')]
  const limit=Math.max(2,Math.floor(width/7))
  const label=chars.length>limit?chars.slice(0,limit-1).join('')+'…':chars.join('')
  const t=make('text',{x,y,fill,'text-anchor':'middle'})
  if(metrics.measureText(label).width>width){
   t.setAttribute('textLength',width)
   t.setAttribute('lengthAdjust','spacingAndGlyphs')
  }
  t.textContent=label;text.push(label);svg.append(t)
 }
 svg.append(make('rect',{x:left,y:top,width:w,height:h,fill:color('base')}))
 const count=(items,word)=>items.length+' '+word+(items.length===1?'':'s')
 caption('Static map · '+count(cards,'node')+' · '+count(lines,'link'),left+w/2,top+27,color('muted'),w-12)
 const defs=make('defs')
 svg.append(defs)
 lines.forEach((e,i)=>{
  const stroke=paint(e,e.kind==='calls'||e.kind==='web'?'accent':'wire')
  const marker=make('marker',{id:'tip'+i,markerWidth:13,markerHeight:14,refX:17,refY:7,orient:'auto',markerUnits:'userSpaceOnUse'})
  marker.append(make('path',{d:'M0 0L13 7 0 14Z',fill:stroke}));defs.append(marker)
  const width=({fine:1.5,medium:3,bold:5})[model.view.weights[e.key]]||2.2
  const path=make('path',{d:e.previewPath||e.line.getAttribute('d'),fill:'none',stroke,
   'stroke-width':e.line.classList.contains('onPath')?Math.max(4,width):width,
   opacity:e.line.classList.contains('offPath') ? .4 : 1})
  if(e.kind==='unresolved')path.setAttribute('stroke-dasharray','2 6')
  else if(e.kind==='defines')path.setAttribute('stroke-dasharray','6 5')
  else path.setAttribute('marker-end','url(#tip'+i+')')
  svg.append(path)
 })
 cards.forEach((n,i)=>{
  const x=n.x+n.w/2,y=n.y+n.h/2
  const label=n.previewLocked?'Locked':labels&&model.view.annotations[n.key]?.label
  const title=names&&!n.el.classList.contains('unknown')?n.title:'Node '+(i+1)
  svg.append(make('rect',{x:n.x,y:n.y,width:n.w,height:n.h,rx:8,fill:color('card'),
   stroke:paint(n,'edge'),'stroke-width':model.view.colors[n.key]?3:1}))
  if(n.el.classList.contains('onPath'))svg.append(make('rect',{x:n.x-4,y:n.y-4,width:n.w+8,height:n.h+8,rx:10,fill:'none',stroke:color('accent'),'stroke-width':2}))
  caption(title,x,y+(label?-5:5),color('ink'),n.w-16)
  if(label)caption(label,x,y+15,color('file'),n.w-16)
 })
 for(const {label,box} of tags){
  svg.append(make('rect',{...box,rx:4,fill:color('filebg'),stroke:color('edge')}))
  caption(label,box.x+box.width/2,box.y+17,color('file'),box.width-6)
 }
 const legend=[]
 if(lines.some(e=>e.kind==='calls'))legend.push('→ Calls')
 if(lines.some(e=>e.kind==='web'))legend.push('→ References')
 if(lines.some(e=>e.kind==='defines'))legend.push('– – Defines')
 if(lines.some(e=>e.kind==='unresolved'))legend.push('··· Unresolved')
 if(legend.length)caption(legend.join('    '),left+w/2,top+h-19,color('muted'),w-16)
 return {svg,text}
}
