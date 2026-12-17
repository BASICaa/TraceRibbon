// An export is always a local download. Never send these files to the conversation.
function chooseShare(t,chosen=[t.current],kind='html'){
 sheet('Export walkthrough',button('Back to editor',()=>display(t)))
 body.append(el('small','eyebrow','Include stops in route order'))
 const results=new Map()
 const choices=t.stops.map(s=>{
  const label=el('label','row'),input=el('input')
  input.type='checkbox'
  input.disabled=s.status!=='current'
  input.checked=!input.disabled&&chosen.includes(s.id)
  label.append(input,el('span','',s.title+(input.disabled?' · Needs review':'')))
  body.append(label)
  if(s.outcome&&!input.disabled){
   const option=el('label','row shareOutcome'),check=el('input')
   check.type='checkbox'
   option.append(check,el('span','','Include test result for '+s.title),el('small','',s.outcome))
   body.append(option)
   results.set(s.id,{option,check})
   input.onchange=syncResults
  }
  return input
 })
 function syncResults(){
  t.stops.forEach((s,i)=>{
   const item=results.get(s.id)
   if(!item)return
   item.option.hidden=kind!=='html'||!choices[i].checked
   if(item.option.hidden)item.check.checked=false
  })
 }
 syncResults()
 body.append(button('Select all current stops',()=>{
  choices.forEach(c=>c.checked=!c.disabled)
  syncResults()
 }))
 if(results.size)body.append(el('small','','Reviewed test summaries are optional in HTML. Other formats omit them.'))
 const formats=el('div','row')
 for(const [id,title] of [['html','Offline HTML'],['flowpilot','Editable snapshot'],['svg','SVG diagram']]){
  const option=button(title,()=>{
   kind=id
   syncResults()
   for(const b of formats.children)b.setAttribute('aria-pressed',String(option===b))
  })
  option.setAttribute('aria-pressed',String(id===kind));formats.append(option)
 }
 body.append(el('small','eyebrow','File type'),formats)
 actions.append(action('Review file',async()=>{
  const selected=t.stops.filter((s,i)=>choices[i].checked).map(s=>s.id)
  const args={route_id:t.id,selected,kind,results:selected.filter(id=>results.get(id)?.check.checked)}
  const {inventory,approval}=await call('share',args)
  sheet('Review '+kind.toUpperCase(),button('Change selection',()=>chooseShare(t,selected,kind)),closeWalk())
  body.append(el('small','','Review the wording for private details. Source bodies, paths, private notes and history are omitted.'))
  if(kind==='svg'){
   body.append(el('small','eyebrow','Selected titles and primary labels · Route order'))
   inventory.forEach((s,i)=>{
    const card=el('div','stop',(i+1)+' · '+s.title)
    card.append(el('code','references',s.name+' · L'+s.line))
    body.append(card)
   })
  }else{
   if(kind==='flowpilot')body.append(el('small','','Edit this copy offline with the detached editor. It has no project connection.'))
   body.append(el('h3','',inventory.question),el('small','eyebrow',inventory.audience+' · '+inventory.stops.length+(inventory.stops.length===1?' stop':' stops')))
   for(const s of inventory.stops)body.append(describe(s))
  }
  actions.append(action('Download '+kind.toUpperCase(),async()=>{
   const out=await call('share',{...args,approval})
   const url=URL.createObjectURL(new Blob([out.content],{type:'application/octet-stream'}))
   const link=document.createElement('a')
   link.href=url;link.download=out.filename;link.click()
   setTimeout(()=>URL.revokeObjectURL(url),60000)
   sheet('Local download requested',button('Back to editor',()=>display(t)),closeWalk())
   body.append(el('p','','Check your downloads for '+out.filename+'. Nothing was sent to the conversation.'))
  },'primary'))
 },'primary'))
}
