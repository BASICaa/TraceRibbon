// Static hints use only facts already in the canvas. __HOST_NAME__ captions are session-only.
const captions=new Map()
let pendingDescriptions
const describeControl=$('describe')
function resetDescriptions(){
 captions.clear()
 pendingDescriptions=null
}
function captionKey(s){
 return (s.kind==='web'?projection?.revision:map.version.snapshot_id)+'/'+s.id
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
 const hint=el('small','nodeCaption'+(text?' ai':''),text?'__HOST_NAME__ · '+text:nodeFact(s,links||[]))
 hint.title=(text?'Unverified __HOST_NAME__ suggestion · ':'Static map · ')+hint.textContent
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
 const rows=cardEvidence()
 if(!rows.length)return
 sheet('Describe nodes with __HOST_NAME__',closeWalk())
 submit(async()=>{
  const scope=current.op==='web'?{layer:projection.layer,revision:projection.revision}:{}
  const nodes=rows.map(({key,...row})=>row)
  const {message,ticket}=await call('descriptions',{command:'preview',nodes,...scope})
  sheet('Describe '+rows.length+' nodes',action('Cancel',async()=>{
   dialog.close();await call('descriptions',{command:'discard',ticket})
  }))
  body.append(el('small','',canSend?'Review the names, links and any Python excerpts below. Only this message goes to __HOST_NAME__.':'Preview only. This host cannot send messages.'),el('pre','summaryPreview',message))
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
