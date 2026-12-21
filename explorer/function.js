// The outline is a separate projection in the existing navigation history.
const isFunction=s=>s?.kind==='function'||s?.kind==='method'
const openFunction=s=>jump({op:'function',args:{symbol_id:s.id}})
const chooseFunction=()=>pickDefinition('Choose a function or method','',openFunction,true)
const logicType=type=>['function','method','component','signal','class','interface','record','struct'].includes(type)
function openLogic(key){
 const {revision,layer}=current.args
 return jump({op:'logic',args:{logic:true,key,revision,layer}})
}
$('functionView').onclick=()=>current?.op==='logic'?null:current?.op==='web'?
 (logicType(projection.focus.type)?openLogic(projection.focus.id):resourceCatalog()):isFunction(selected?.item)?openFunction(selected.item):chooseFunction()
async function chooseMode(next){
 if(current?.op==='logic'){
  const prior=stack.findLastIndex(s=>s.op==='web')
  if(prior>=0)await restoreAt(prior)
  else await webOpen(current.args.key,current.args.revision)
 }
 if(current?.op==='function'){
  const id=projection.item.id,prev=stack.at(-1)
  if(prev?.op==='inspect'&&prev.args.symbol_id===id)await back()
  else await visit(id)
 }
 if(current?.op!=='function'&&mode!==next)setMode(next)
}

function renderFunction(){
 const root=$('logic'),active=['function','logic'].includes(current?.op)
 root.replaceChildren()
 root.hidden=!active
 $('surface').classList.toggle('inside',active)
 $('functionView').setAttribute('aria-pressed',String(active))
 for(const key of ['map','list'])$(key).setAttribute('aria-pressed',String(!active&&mode===key))
 if(!active)return false

 const {item,steps,doc,annotation,callers,callerCount,limited,asynchronous}=projection
 const header=el('div','logicHeading'),title=el('h2','',item.name)
 title.tabIndex=-1
 header.append(symbolIcon(item),title)
 if(annotation&&annotation!=='unknown')header.append(el('code','resultType','→ '+annotation))
 const caption=el('small','logicCaption',(asynchronous?'Async · ':'')+'Static source · '+item.path+' · L'+item.line+'–'+item.end)
 root.append(header,caption)
 if(projection.foreign)root.append(el('small','logicLimit','Static possibilities · no execution observed. Quoted values and comments masked.'))
 if(doc){
  const words=el('p','logicDoc')
  words.append(el('span','','Docstring'),document.createTextNode(doc))
  root.append(words)
 }
 const summary=el('section','functionSummary')
 root.append(summary)
 const columns=el('div','logicColumns'),outline=el('div','outline'),side=el('aside','logicEvidence')
 const pre=el('pre','logicSource')
 pre.tabIndex=0;pre.setAttribute('aria-label','Source for '+item.name)
 side.append(el('h3','','Source'),pre)
 if(item.truncated)side.append(el('small','logicLimit','Partial source · select a step to see its excerpt.'))
 const origins=el('div','origins')
 if(projection.foreign){
  for(const [name,links] of [['Inbound',projection.inbound],...(projection.members?[['Members',projection.declared]]:[]),['Outbound',projection.outbound]]){
   origins.append(el('h3','',name+' · '+links.length))
   for(const link of links){
    const b=button('',()=>logicType(link.type)?openLogic(link.id):webOpen(link.id,current.args.revision),'origin')
    b.disabled=!link.id
    const c=link.connection
    const name=c?(c.sender||'Unknown node')+' · '+(c.signal||'Unknown signal'):link.name
    b.append(el('code',c?'registration':'',name),el('small','',(c?'Registered':link.verb)+' · '+link.status+' · '+webLocation(link)))
    origins.append(b)
   }
  }
  if(projection.more)origins.append(el('small','','First 96 links per direction.'))
 }else{
 origins.append(el('h3','',callerCount?'Called by · '+callerCount:'Callers'))
 for(const {caller,line,expression} of callers){
  const link=button('',()=>isFunction(caller)?openFunction(caller):visit(caller.id),'origin')
  link.append(el('code','',caller.name),icon('arrow'),el('small','',caller.path+' · L'+line),
   el('code','argument',expression))
  origins.append(link)
 }
 if(!callers.length)origins.append(el('small','','No confirmed callers in this map. Dynamic calls may be missing.'))
 if(callers.length<callerCount)origins.append(el('small','','Showing the first '+callers.length+' call sites.'))
 }
 side.append(origins)
 columns.append(outline,side)
 root.append(columns)
 const rows=[],lines=item.source.split('\n')
 function select(index,citation=null){
  current.step=index
  const step=steps[index]
  rows.forEach((b,i)=>b.setAttribute('aria-pressed',String(i===index)))
  root.querySelector('.stepSource')?.remove()
  const excerpt=step?.snippet&&!citation?{source:step.snippet,line:step.line}:item
  if(pre.dataset.start!==String(excerpt.line)||excerpt!==item||pre.dataset.partial==='true'){
   pre.replaceChildren();renderSource(pre,excerpt)
   pre.dataset.start=String(excerpt.line)
   pre.dataset.partial=String(excerpt!==item)
  }
  const start=citation??step?.line??item.line,end=citation??step?.end??start
  for(const [i,row] of [...pre.children].entries()){
   row.classList.toggle('highlight',excerpt.line+i>=start&&excerpt.line+i<=end)
  }
  const line=pre.querySelector('.highlight')
  if(line)pre.scrollTop=line.offsetTop-pre.clientHeight/3
  if(citation){
   const inline=el('pre','stepSource')
   renderSource(inline,{line:start,source:lines[start-item.line]})
   summary.append(inline)
   if(line&&line.getClientRects().length)line.scrollIntoView({block:'nearest'})
  }else if(step){
   const inline=el('pre','stepSource')
   renderSource(inline,{line:start,source:step.snippet||lines.slice(start-item.line,end-item.line+1).join('\n')})
   rows[index].after(inline)
  }
 }
 const count=steps.filter(s=>s.kind==='Input').length
 outline.append(el('h3','','Inputs · '+count))
 if(!count)outline.append(el('small','noInputs','No parameters'))
 // Nest each branch under its enclosing step so wrapped code and expanded
 // excerpts move the branch endpoints together with their cards.
 const parents=[outline]
 for(const [i,step] of steps.entries()){
  if(i===count)outline.append(el('h3','','Logic and outcomes'))
  const depth=step.branch.length
  const node=el('div','logicNode')
  parents[depth].append(node)
  parents.length=depth+1
  parents.push(node)
  const row=el('div','logicRow'),b=button('',()=>select(i),'logicStep')
  const label=el('span','stepLabel',step.role||step.kind)
  if(step.kind==='Call'&&!step.target)label.append(el('span','uncertain',' · '+step.status))
  row.dataset.kind=step.kind
  const line=el('span','stepLine','L'+step.line+(step.end!==step.line?'–'+step.end:''))
  if(step.branch.length)b.append(el('span','stepBranch',step.branch.join(' › ')))
  b.append(label,line,el('code','',step.text))
  row.append(b);rows.push(b)
  if(step.target){
   const target=step.target
   row.append(tool(target.name,'forward',()=>isFunction(target)?openFunction(target):visit(target.id)))
  }
  node.append(row)
 }
 if(limited)outline.append(el('small','logicLimit','Outline limited to 96 entries. More code may follow.'))
 select(Math.min(current.step,Math.max(steps.length-1,0)))
 if(!projection.foreign)summaryControls(header,summary,projection,n=>select(steps.findIndex(s=>s.line<=n&&s.end>=n),n))
 title.focus({preventScroll:true})
 if(title.getBoundingClientRect().top<0)root.scrollIntoView({block:'start'})
 return true
}

function summaryControls(header,box,data,cite){
 const {item,suggestion}=data
 function stale(error){
  if(error.message==='stale_snapshot'||error.message==='source_changed'){
   box.replaceChildren()
   box.append(el('small','logicLimit','Source changed. Refresh before requesting another explanation.'))
   controls.replaceChildren()
  }
 }
 const controls=el('div','summaryTools')
 header.append(controls)
 if(suggestion){
  rememberSummary(item,suggestion.text)
  box.append(el('strong','','__HOST_NAME__ suggestion · Unverified'),el('p','',suggestion.text))
  for(const n of suggestion.lines){
   const link=button('L'+n,()=>cite(n))
   link.setAttribute('aria-label','Inspect citation at line '+n)
   box.append(link)
  }
 }
 function update(){
  controls.replaceChildren()
  if(data.waiting){
   controls.append(tool('Check explanation','refresh',async()=>{
    if(loading)return
    try{
     const fresh=await call('function',{symbol_id:item.id})
     if(data!==projection)return
     if(fresh.waiting){
      $('notice').textContent='Waiting for __HOST_NAME__. Check again after the reply.'
      return
     }
     $('notice').textContent=fresh.suggestion?'':'Request expired. Review a new request to try again.'
     projection=fresh
     renderFunction()
    }catch(e){if(data===projection){stale(e);fail(e)}}
   }))
  }
  controls.append(tool(data.waiting?'New request':suggestion?'Ask again':'Explain function','ask',preview))
 }
 const request=(command,args)=>call('function_request',{command,...args})
 function preview(){
  sheet('Review function explanation',closeWalk())
  submit(async()=>{
   const {ticket,message}=await request('preview',{symbol_id:item.id}).catch(e=>{stale(e);throw e})
   data.waiting=false;update()
   const discard=async()=>{await request('discard',{ticket});dialog.close()}
   sheet('Review function explanation',action('Cancel',discard))
   body.append(el('small','',canSend?'Only this excerpt goes to the conversation. The suggestion stays in this session.':
    'Preview only. This host cannot send messages.'),el('pre','summaryPreview',message))
   if(!canSend)return
   actions.append(action('Send to __HOST_NAME__',async()=>{
    try{
     const verified=await request('authorize',{ticket})
     if(verified.message!==message)throw Error('stale_snapshot')
     const result=await sendReviewed(message)
     if(!result||result.isError)throw Error('denied')
    }catch(e){
     try{await request('discard',{ticket})}catch{}
     stale(e)
     sheet('Explanation unavailable',closeWalk())
     throw e
    }
    data.waiting=true;update()
    dialog.close()
    $('notice').textContent='After __HOST_NAME__ replies, choose Check explanation. Requests expire in 15 minutes.'
   },'primary'))
  })
 }
 update()
}
