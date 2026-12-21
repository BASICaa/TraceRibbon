// Static hints use only facts already in the canvas. __HOST_NAME__ captions are session-only.
const captions=new Map()
let pendingDescriptions,undoReview
const describeControl=$('describe')
function resetDescriptions(){
 undoReview=null
 captions.clear()
 pendingDescriptions=null
}
function captionKey(s){
 return (s.kind==='web'?projection?.revision:map.version.snapshot_id)+'/'+s.id+'/'+JSON.stringify([current?.op,current?.args,items.map(n=>n.id)])
}
function rememberSummary(s,text){
 captions.set(captionKey(s),text)
}
function nodeFact(s,links){
 if(s.unresolved)return 'Target could not be resolved'
 if(s.traceSelect)return s.kind==='folder'?'Recorded area':'Observed '+s.kind
 if(s.kind==='folder'){
  const formats=Object.entries(s.formats||{}).sort((a,b)=>b[1]-a[1])
  if(formats.length)return formats.slice(0,3).map(([name,n])=>n+' '+name).join(' · ')
  return s.internal?'Contains '+s.internal+' internal calls':'Groups related files'
 }
 if(s.kind==='resource')return s.godot?'Inspect Godot relationships':s.web?'Inspect web relationships':s.dotnet?'Inspect .NET relationships':'Listed by filename'
 const out=links.filter(e=>e.source===s.id),into=links.filter(e=>e.target===s.id)
 const other=e=>items.find(x=>x.id===(e.source===s.id?e.target:e.source))
 const first=out.find(e=>other(e)&&!other(e).unresolved)||into.find(e=>other(e))
 if(first){
  const peer=s.kind==='web'?other(first).name:other(first).name.split('.').pop()
  if([first,...(first.sites||[])].some(e=>e.status&&e.status!=='resolved'))
   return 'Possible '+(first.label||'link')+' '+(first.source===s.id?'to ':'from ')+peer
  const verb=first.label||({defines:'defines',calls:'calls'}[first.kind]||'links to')
  if(s.kind==='web'&&isGodot()){
   const detail=first.sites?.[0]?.detail
   if((verb==='connects'||verb==='signals')&&detail)return detail
   if(first.source!==s.id){
    const labels={contains:'Child of ',attaches:'Attached to ',instances:'Instanced by ',starts:'Main scene of ',loads:'Loaded by ',autoloads:'Autoloaded by ',emits:'Emitted by '}
    if(labels[verb])return labels[verb]+peer
   }
  }
  if(first.size>1)return first.size+' links with '+peer
  if(first.source!==s.id&&verb==='imports')return 'Imported by '+peer
  if(first.source!==s.id&&verb==='defines')return 'Defined in '+peer
  if(first.source!==s.id&&verb==='calls')return 'Called by '+peer
  if(verb==='imports'&&out.length>1){
   const count=out.filter(e=>e.label==='imports'&&other(e)?.type==='file').length
   if(count>1)return 'Imports '+count+' files on this page'
  }
  return first.source===s.id?verb[0].toUpperCase()+verb.slice(1)+' '+peer:peer+' '+verb+' this'
 }
 if(s.kind==='web'&&isGodot())return 'No indexed Godot links'
 if(s.kind==='module')return s.size?'Defines '+s.size+' symbols':'Open the Python source'
 if(s.kind==='web')return s.type==='file'?'Open imports and definitions':'Inspect '+s.type+' references'
 if(s.kind==='class')return 'Groups methods and class data'
 return s.connections?'Inspect callers and calls':'No indexed calls'
}
function caption(parent,s,links=pageEdges){
 const text=captions.get(captionKey(s))
 const hint=el('small','nodeCaption'+(text?' ai':''),text?'Unverified · '+text:nodeFact(s,links||[]))
 // Keep complete captions readable without a second, overlapping tooltip.
 hint.addEventListener('pointerenter',()=>{
  hint.title=hint.scrollHeight>hint.clientHeight+1?hint.textContent:''
 })
 parent.append(hint)
}
function descriptionButton(){
 const shortBar=!$('trail').childNodes.length&&!$('focus').childNodes.length&&innerWidth>730
 const host=shortBar?$('levels'):document.querySelector('.history')
 if(describeControl.parentNode!==host)host.append(describeControl)
 describeControl.hidden=!current||current.op==='function'||(!selected&&!items.length)
 describeControl.textContent=pendingDescriptions?'Check descriptions':'Describe nodes'
 describeControl.title='Review evidence before sending to __HOST_NAME__'
}
window.addEventListener('resize',descriptionButton)
function cardEvidence(){
 const nodes=selected?[selected.item,...selected.links.map(l=>l.peer),...selected.children,...(mode==='list'?items:[])]:items
 const unique=new Map()
 for(const s of nodes){
  if(!s||s.unresolved||unique.has(s.id))continue
  const key=captionKey(s)
  const fact=nodeFact(s,pageEdges||[])
  unique.set(s.id,{key,id:s.id,name:s.name.slice(0,320),path:(s.path||'').slice(0,320),
    kind:s.type||s.kind,fact:fact.slice(0,320)})
 }
 const rows=[...unique.values()]
 return [...rows.filter(r=>!captions.has(r.key)),...rows.filter(r=>captions.has(r.key))].slice(0,24)
}
describeControl.onclick=()=>{
 if(traceMap)return
 if(pendingDescriptions){
  const {ticket,rows}=pendingDescriptions
  sheet('Check descriptions',closeWalk(),action('Discard',async()=>{
   pendingDescriptions=null;descriptionButton();dialog.close()
   await call('descriptions',{command:'discard',ticket})
  }))
  submit(async()=>{
   const result=await call('descriptions',{command:'check',ticket})
   rows.forEach((row,i)=>captions.set(row.key,result.descriptions[i]))
   pendingDescriptions=null;dialog.close()
   const camera=graphView.capture()
   if(selected)show(selected)
   else drawResults()
   if(camera)graphView.restore(camera)
   $('notice').textContent='__HOST_NAME__ descriptions · Unverified · This session only'
  })
  return
 }
 const available=cardEvidence()
 const preview=(chosenRows,excerpts=false)=>{
 const ids=new Set(chosenRows.map(r=>r.id))
 const links=pageEdges.filter(e=>ids.has(e.source)&&ids.has(e.target))
 const rows=chosenRows.map(row=>{
  const item=items.find(s=>s.id===row.id)
  return {...row,fact:item?nodeFact(item,links).slice(0,320):'Selected '+row.kind}
 })
 if(!rows.length)return
 sheet('Describe nodes with __HOST_NAME__',closeWalk())
 submit(async()=>{
  const scope=current.op==='web'?{layer:projection.layer,revision:projection.revision}:{}
  const nodes=rows.map(({key,...row})=>row)
  let reply
  try{reply=await call('descriptions',{command:'preview',nodes,excerpts,...scope})}
  catch(e){
   if(e.message!=='scope_too_large')throw e
   choose()
   $('feedback').textContent='Preview too large. Select fewer nodes or remove excerpts.'
   return
  }
  const {message,ticket}=reply
  sheet('Describe '+rows.length+' nodes',action('Cancel',async()=>{
   dialog.close();await call('descriptions',{command:'discard',ticket})
  }))
  body.append(el('small','',canSend?'Review the names, links and any Python excerpts below. Only this message goes to __HOST_NAME__.':'Preview only. This host cannot send messages.'),el('pre','summaryPreview',message))
  actions.append(button('Review modes',()=>reviewModes(nodes,rows,scope,excerpts)))
  if(undoReview)actions.append(button('Undo review',()=>{
   for(const [key,value] of undoReview)value===undefined?captions.delete(key):captions.set(key,value)
   undoReview=null;dialog.close();redrawReview()
  }))
  actions.append(button('Choose evidence',choose))
  function choose(){
   sheet('Choose evidence',closeWalk())
   const check=(name,on)=>{
    const label=el('label','entry'),box=el('input')
    box.type='checkbox';box.checked=on
    label.append(box,document.createTextNode(name));body.append(label)
    return box
   }
   const choices=available.map(r=>check(r.name+' · '+r.path,ids.has(r.id)))
   const include=scope.layer?null:check('Include private Python excerpts',excerpts)
   actions.append(button('Update preview',()=>{
    const chosen=available.filter((_,i)=>choices[i].checked)
    if(chosen.length)preview(chosen,!!include?.checked)
    else $('feedback').textContent='Choose at least one node.'
   }))
  }
  if(canSend)actions.append(action('Send to __HOST_NAME__',async()=>{
   const request=command=>call('descriptions',{command,ticket})
   try{
    if((await request('authorize')).message!==message)throw Error('stale_snapshot')
    const response=await sendReviewed(message)
    if(!response||response.isError)throw Error('denied')
   }catch(e){await request('discard').catch(()=>{});throw e}
   pendingDescriptions={ticket,rows}
   dialog.close();descriptionButton()
   $('notice').textContent='After __HOST_NAME__ replies, choose Check descriptions.'
  },'primary'))
 })
}
 preview(available)
}

function redrawReview(){
 const camera=graphView.capture()
 if(selected)show(selected)
 else drawResults()
 if(camera)graphView.restore(camera)
}
function reviewModes(nodes,rows,scope,excerpts){
 sheet('Review with __HOST_NAME__',closeWalk())
 body.append(el('small','','Nothing is sent automatically. Review the request and paste it into your active host.'))
 for(const mode of ['Architecture','Explanation','Investigation','Creative Review']){
  body.append(action(mode,async()=>{
   const {message,ticket}=await call('descriptions',{command:'preview',nodes,review:mode,excerpts,...scope})
   const request=(command,response)=>call('descriptions',{command,ticket,response})
   const decline=()=>action('Decline',async()=>{dialog.close();await request('discard')})
   sheet(mode,decline())
   const prompt=field('Review and copy to __HOST_NAME__',message,24000,8)
   prompt.readOnly=true
   prompt.onclick=()=>prompt.select()
   const input=field('Paste the JSON response','',12000,5)
   let authorized=false
   actions.append(action('Preview proposal',async()=>{
    const response=JSON.parse(input.value)
    if(!authorized){
     if((await request('authorize')).message!==message)throw Error('stale_snapshot')
     authorized=true
    }
    const result=await request('stage',response)
    sheet(mode+' · Unverified proposal',decline())
    for(const [i,row] of rows.entries()){
     body.append(el('strong','',row.name),el('small','','Static · '+row.fact),el('p','','Suggested · '+result.captions[i]))
    }
    for(const key of ['tour','layout','hypothesis'])if(result[key])body.append(el('strong','',key),el('p','',result[key]))
    body.append(el('small','','Only captions can be applied here. Tour, layout and hypothesis are suggestions only. Undo the latest review from Describe nodes.'))
    actions.append(action('Apply session captions',async()=>{
     const reply=await request('apply')
     undoReview=rows.map(r=>[r.key,captions.get(r.key)])
     rows.forEach((r,i)=>captions.set(r.key,reply.descriptions[i]))
     dialog.close();redrawReview()
    },'primary'))
   }))
  },'entry'))
 }
}
