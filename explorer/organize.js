// AI supplies an ordering only. Geometry, collision checks and writes stay local.
function proposedMap(model,reply){
 const {nodes,edges,view,fixed}=model
 const vertical=reply.direction==='vertical'
 const lanes=reply.lanes.map(ids=>ids.map(id=>nodes[id-1]).filter(n=>!fixed(n))).filter(row=>row.length)
 const along=vertical?'y':'x',across=vertical?'x':'y',size=vertical?'h':'w',span=vertical?'w':'h'
 const round=x=>view.snap?Math.ceil(x/20)*20:Math.ceil(x)
 const cards=nodes.map(n=>({...n,previewLocked:fixed(n)}))
 const copy=new Map(nodes.map((n,i)=>[n,cards[i]]))
 const occupied=nodes.filter(fixed).map(n=>copy.get(n))
 const breadth=lane=>lane.reduce((sum,n)=>sum+n[span]+48,0)
 const max=Math.max(...lanes.map(breadth))
 let depth=40
 for(const row of lanes){
  let cursor=40+(max-breadth(row))/2
  for(const node of row){
   const card=copy.get(node)
   card[along]=round(depth)
   card[across]=round(cursor)
   for(let other;(other=occupied.find(n=>model.overlaps(card,n)));){
    card[across]=round(other[across]+other[span]+48)
   }
   occupied.push(card)
   cursor=card[across]+card[span]+48
  }
  depth+=Math.max(...row.map(n=>n[size]))+112
 }
 const positions=new Map(nodes.map(n=>[n,[copy.get(n).x,copy.get(n).y]]))
 if(!model.valid(positions))throw Error('layout_space')
 // The router assigns each port by its index in the canvas's sorted lists.
 const clones=new Map(edges.map(e=>[e,{...e,from:copy.get(e.from),to:copy.get(e.to)}]))
 const links=[...clones.values()]
 for(const n of nodes){
  copy.get(n).out=n.out.map(e=>clones.get(e))
  copy.get(n).incoming=n.incoming.map(e=>clones.get(e))
 }
 const route=canvasRouter(cards)
 for(const edge of links)edge.previewPath=route(edge)
 return {positions,svg:viewDiagram({nodes:cards,edges:links,view},true,false).svg}
}

function createOrganizer(model){
 const control=$('suggestLayout')
 let pending=null
 function reset(){
  pending=null
  control.textContent='Suggest layout'
 }
 function request(command,ticket,args={}){
  return call('arrangement',{command,ticket,...args})
 }
 function currentRequest(job){
  if(pending!==job||!model.current(job.signature))throw Error('layout_changed')
 }
 function discard(job){
  if(pending===job)reset()
  dialog.close()
  request('discard',job.ticket).catch(()=>{})
 }
 function showPreview(job,reply){
  currentRequest(job)
  const {positions,svg}=proposedMap(model.read(),reply)
  const preview=el('div','viewPreview layoutPreview')
  preview.tabIndex=0
  preview.setAttribute('aria-label','Proposed card positions')
  const zoom=button('Actual size',()=>{
   const detail=preview.classList.toggle('detail')
   zoom.textContent=detail?'Fit preview':'Actual size'
   if(detail)preview.focus()
  })
  preview.append(svg)
  const apply=action('Apply layout',async()=>{
   currentRequest(job)
   await request('apply',job.ticket)
   currentRequest(job)
   reset()
   dialog.close()
   model.apply(positions)
   $('notice').textContent='Layout applied locally. Use Undo in Arrange to restore your previous layout.'
  },'primary')
  sheet('Preview layout',button('Discard',()=>discard(job)),apply)
  const info=el('div','layoutInfo')
  info.append(el('small','',job.host+' suggestion · Unverified'),zoom)
  body.append(info,el('p','',reply.reason),preview,
   el('small','','Locked cards stay in place. Notes and styles are preserved.'))
  $('feedback').textContent='Changes stay local until you choose Save to project.'
 }
 function check(job){
  sheet('Check layout',button('Discard',()=>discard(job)))
  submit(async()=>{
   currentRequest(job)
   const result=await request('check',job.ticket)
   showPreview(job,result)
  })
 }
 function paste(job){
  sheet(job.host+' reply',button('Discard',()=>discard(job)))
  const prompt=el('textarea','layoutCommand')
  prompt.readOnly=true;prompt.rows=4;prompt.value=job.message
  prompt.setAttribute('aria-label','Reviewed '+job.host+' command')
  const copy=button('Copy command',async()=>{
   prompt.select()
   try{
    await navigator.clipboard.writeText(job.message)
    copy.textContent='Copied'
   }catch{prompt.focus();prompt.select();copy.textContent='Selected · press Ctrl+C'}
  })
  const field=el('label','','Paste the JSON reply'),input=el('textarea')
  input.rows=4;input.maxLength=4096
  field.append(input)
  body.append(el('p','','Run this command in '+job.host+'. Return here with the JSON it gives you.'),prompt,copy,field)
  actions.append(action('Preview layout',async()=>{
   currentRequest(job)
   let reply
   try{reply=JSON.parse(input.value)}catch{throw Error('invalid_arrangement')}
   const result=await request('paste',job.ticket,{reply})
   job.received=true
   showPreview(job,result)
  },'primary'))
 }
 function start(){
  const {nodes,edges,fixed}=model.read()
  const host=canSend?'__HOST_NAME__':canvasHost.arrangementHost
  if(!host){
   sheet('Suggest layout',closeWalk())
   body.append(el('p','','This host cannot send messages. Enable conversation messages to request a layout.'))
   return
  }
  sheet('Organize with '+host,closeWalk())
  if(nodes.length<2||nodes.length>48||edges.length>256||nodes.every(fixed)){
   body.append(el('p','','Choose a map with 2–48 cards and up to 256 connections. At least one card must be unlocked.'))
   return
  }
  const goal=el('select','layoutGoal')
  goal.setAttribute('aria-label','Arrangement goal')
  for(const text of ['Follow dependencies','Group related work','Explain the entry points'])goal.add(new Option(text,text))
  const names=el('input'),label=el('label','viewOption')
  names.type='checkbox'
  label.append(names,document.createTextNode('Include card names, which may contain file paths'))
  body.append(el('strong','',nodes.length+' cards · '+edges.length+' connections'),goal,label,
   el('small','','Start with anonymous card numbers, lock status and links. Source bodies, notes, saved views and replay values stay out of the request.'))
  if(!canSend)body.append(el('small','','This canvas uses a manual command for '+host+'. Nothing is sent automatically.'))
  actions.append(action('Review request',async()=>{
   const signature=model.signature()
   const number=new Map(nodes.map((n,i)=>[n,i+1]))
   const cards=nodes.map(n=>{
    const row={number:number.get(n),locked:fixed(n)}
    if(names.checked&&!n.el.classList.contains('unknown'))row.name=[...n.title].slice(0,100).join('')
    return row
   })
   const links=edges.map(e=>[number.get(e.from),number.get(e.to),e.kind])
   const scope=current.op==='web'?{layer:projection.layer,revision:projection.revision}:{}
   const channel=canSend?'codex':'claude'
   const {ticket,message}=await call('arrangement',{command:'preview',channel,goal:goal.value,cards,links,...scope})
   const job={ticket,message,signature,host,channel}
   sheet('Review request',button('Cancel',()=>discard(job)))
   body.append(el('small','',canSend?'Only the following text will be sent to '+host+'.':'Review the command before copying it into '+host+'.'),
    el('pre','summaryPreview',message))
   actions.append(action(canSend?'Send to '+host:'Continue to reply',async()=>{
    if(!model.current(signature))throw Error('layout_changed')
    if((await request('authorize',ticket)).message!==message)throw Error('expired_request')
    if(channel==='codex'){
     try{
      const answer=await sendReviewed(message)
      if(!answer||answer.isError)throw Error('denied')
     }catch(e){
      await request('discard',ticket).catch(()=>{})
      actions.replaceChildren(closeWalk())
      throw e
     }
    }
    if(!model.current(signature))throw Error('layout_changed')
    pending=job
    control.textContent='Check layout'
    if(channel==='claude')paste(job)
    else{
     dialog.close()
     $('notice').textContent='After '+host+' replies, choose Check layout in Arrange.'
    }
   },'primary'))
  },'primary'))
 }
 control.onclick=()=>{
  if(!pending)start()
  else if(pending.channel==='claude'&&!pending.received)paste(pending)
  else check(pending)
 }
 return {reset}
}
