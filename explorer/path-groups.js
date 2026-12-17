// A group is a set of displayed connections, never a claim about execution.
// Only the membership list is saved. A new scene always opens unfiltered.
function readPathGroups(raw){
 const groups=[],names=new Set()
 if(!Array.isArray(raw))return groups
 for(const entry of raw.slice(0,32)){
  const name=entry?.name,edges=entry?.edges
  if(typeof name!=='string'||!name.trim()||name.trim()!==name||[...name].length>48||
     /[\x00-\x1f\x7f\ud800-\udfff]/u.test(name)||names.has(name.toLowerCase()))continue
  if(!Array.isArray(edges)||!edges.length||edges.length>768||new Set(edges).size!==edges.length||
     !edges.every(id=>typeof id==='string'&&/^e[a-z0-9]{1,7}-[a-z0-9]{1,7}$/.test(id)))continue
  groups.push({name,edges})
  names.add(name.toLowerCase())
 }
 return groups
}

function createPathGroups(scene,change,selectedEdges,finishEditing,frameGroup){
 const menu=$('pathGroups'),bar=$('pathFocus'),only=$('pathOnly'),dialog=$('dialog')
 const body=$('body'),actions=$('actions'),feedback=$('feedback')
 let active=null,isolated=false,nodes=[],edges=[],links=new Map(),groups=[],inReplay=false
 function mount(cards,lines,trace){
  nodes=cards;edges=lines
  links=new Map(edges.map(e=>[e.groupKey,e]))
  inReplay=trace
 }
 function clear(){
  active=null;isolated=false
  render([])
  nodes=[];edges=[];links.clear()
  menu.hidden=true
 }
 function available(group){return group.edges.filter(key=>links.has(key))}
 function summary(group){
  const count=available(group).length,missing=group.edges.length-count
  return count+(count===1?' connection':' connections')+(missing?' · '+missing+' unavailable':'')
 }
 function render(saved){
  groups=saved
  menu.hidden=inReplay||(!links.size&&!groups.length)
  const caption=groups.length?'Paths ('+groups.length+')':'Paths'
  if(menu.textContent!==caption)menu.textContent=caption
  if(!active&&!scene.classList.contains('pathActive'))return
  const wasIsolated=only.getAttribute('aria-pressed')==='true'
  const group=groups.find(g=>g.name===active)
  const members=new Set(group?available(group):[])
  if(!members.size){active=null;isolated=false}
  bar.hidden=!active
  $('pathName').textContent=active||''
  $('pathSummary').textContent=active?summary(group):''
  only.setAttribute('aria-pressed',String(isolated))
  const cards=new Set()
  function mark(element,inGroup){
   if(!element)return
   element.classList.toggle('onPath',!!active&&inGroup)
   element.classList.toggle('offPath',!!active&&!inGroup)
   element.classList.toggle('pathHidden',isolated&&!inGroup)
  }
  for(const edge of edges){
   const included=members.has(edge.groupKey)
   if(included){cards.add(edge.from);cards.add(edge.to)}
   for(const part of [edge.line,edge.hit,edge.badge,edge.tag,edge.mini])mark(part,included)
  }
  for(const node of nodes){
   mark(node.el,cards.has(node));mark(node.mini,cards.has(node))
  }
  scene.classList.toggle('pathActive',!!active)
  if(wasIsolated!==isolated)frameGroup(isolated)
 }
 function focus(name){
  active=name;isolated=false
  render(groups)
 }
 only.onclick=()=>{
  if(!isolated)finishEditing()
  isolated=!isolated
  render(groups)
 }
 $('clearPath').onclick=()=>{focus(null);menu.focus()}
 function show(title){
  $('heading').textContent=title
  feedback.textContent=''
  body.replaceChildren()
  actions.replaceChildren(button('Cancel',()=>dialog.close()))
  if(!dialog.open)dialog.showModal()
  dialog.scrollTop=0
 }
 function list(){
  show('Path groups')
  for(const group of groups){
   const row=el('div','pathRow')
   const choose=button('',()=>{dialog.close();focus(group.name)},'pathChoice')
   choose.append(el('strong','',group.name),el('small','',summary(group)))
   choose.disabled=!available(group).length
   choose.setAttribute('aria-pressed',String(active===group.name))
   const edit=button('Edit',()=>editor(group))
   edit.setAttribute('aria-label','Edit '+group.name)
   row.append(choose,edit)
   body.append(row)
  }
  feedback.textContent=groups.length>=32?'32 groups in this view. Remove one to add another.':
   'Choose a group to highlight its connections. Use Only this group to hide the rest.'
  const create=button('New group',()=>editor(null),'primary')
  create.disabled=!links.size||groups.length>=32
  actions.append(create)
  body.querySelector('button:enabled')?.focus()
 }
 function editor(group){
  show(group?'Edit path group':'New path group')
  const field=el('label','','Group name'),name=el('input')
  name.maxLength=48;name.dir='auto';name.value=group?.name||''
  name.placeholder='e.g. Checkout and delivery'
  field.append(name)
  const selected=new Set(group?.edges||selectedEdges().map(e=>e.groupKey))
  const filter=el('input'),options=el('div','pathOptions'),count=el('small')
  filter.type='search';filter.placeholder='Find a connection'
  filter.setAttribute('aria-label',filter.placeholder)
  options.setAttribute('role','group');options.setAttribute('aria-label','Connections on this map')
  count.setAttribute('role','status')
  const rows=[]
  for(const [id,e] of links){
   const row=el('label','pathOption'),box=el('input'),title=el('span')
   box.type='checkbox';box.checked=selected.has(id)
   const kind=e.kind==='web'&&e.badge?e.badge.textContent:e.kind
   title.append(el('small','',kind+(e.location?' · '+e.location:'')),document.createTextNode(e.from.title+' → '+e.to.title))
   row.append(box,title);options.append(row)
   rows.push({row,text:title.textContent.toLowerCase()})
   box.onchange=()=>{
    if(box.checked)selected.add(id)
    else selected.delete(id)
    update()
   }
  }
  const missing=[...selected].filter(key=>!links.has(key))
  function update(){
   const query=filter.value.trim().toLowerCase()
   for(const item of rows)item.row.hidden=!item.text.includes(query)
   count.textContent=(selected.size-missing.length)+' selected'+(rows.every(item=>item.row.hidden)?' · No matches':'')
  }
  filter.oninput=update;update()
  body.append(field,filter,count,options)
  if(missing.length)body.append(el('small','warning',missing.length+' unavailable. Applying removes these references.'))
  feedback.textContent='Groups use browser storage when available.'+
   ($('saveLayout').hidden?'':' Arrange → Save to project also writes them to the layout file.')
  if(group)actions.append(button('Remove',()=>{
   dialog.close()
   change(()=>{
    groups.splice(groups.indexOf(group),1)
    if(active===group.name)active=null
   })
  }))
  actions.append(button('Apply',()=>{
   const value=name.value.trim(),ids=[...selected].filter(id=>links.has(id))
   if(!value||/[\x00-\x1f\x7f\ud800-\udfff]/u.test(value)){
    feedback.textContent='Enter a group name.';name.focus();return
   }
   if(groups.some(g=>g!==group&&g.name.toLowerCase()===value.toLowerCase())){
    feedback.textContent='That name is in use. Choose another.';name.focus();return
   }
   if(!ids.length||ids.length>768){
    feedback.textContent='Select between 1 and 768 connections.';return
   }
   dialog.close()
   change(()=>{
    const next={name:value,edges:ids}
    if(group)groups[groups.indexOf(group)]=next
    else groups.push(next)
    active=value;isolated=false
   })
  },'primary'))
  name.focus()
 }
 menu.onclick=()=>groups.length?list():editor(null)
 function capture(){return active?{name:active,only:isolated}:null}
 function restore(saved){
  active=saved?.name||null
  isolated=!!saved?.only
  render(groups)
 }
 return {mount,clear,render,capture,restore,unfilter(){if(isolated){isolated=false;render(groups)}}}
}
