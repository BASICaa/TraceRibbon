// Private runtime observations never enter map navigation, messages or walkthrough data.
async function chooseCapture(id,data){
 sheet('Choose one function',action('Back',()=>reviewScript(id)),action('Deny',denyScript))
 const input=field('Find a Python function or method','',160)
 const list=el('div','destinations')
 body.append(list)
 let ticket=0
 async function find(offset=0){
  const n=++ticket
  const result=await call('search',{query:input.value,functions_only:true,offset})
  if(n!==ticket||!input.isConnected)return
  list.replaceChildren()
  for(const item of result.items){
   const b=action(item.name,async()=>{
    try{
     const plan=await runCall('value_review',{ticket:data.ticket,symbol_id:item.id})
     reviewValues(id,data,plan)
    }catch(err){
     if(err.message!=='invalid_scope')throw err
     $('feedback').textContent='No supported fields for this definition. Choose a simple synchronous function.'
    }
   },'entry')
   b.append(el('small','',subtitle(item)))
   list.append(b)
  }
  if(!result.total)list.append(el('small','','No matching functions.'))
  if(offset)list.append(button('Previous functions',()=>find(offset-24)))
  if(offset+24<result.total)list.append(button('More functions',()=>find(offset+24)))
 }
 input.oninput=()=>find().catch(()=>{$('feedback').textContent='Refresh and preview the script again.'})
 input.focus()
 await find()
}
function reviewValues(id,data,plan){
 const fields=[]
 const approve=action('Approve capture',async()=>{
  const selected=fields.filter(b=>b.checked).map(b=>b.value)
  const consent=await runCall('value_consent',{ticket:data.ticket,review:plan.review,fields:selected})
  scriptReview(id,data,consent)
 },'primary')
 sheet('Review value capture',action('Back',()=>chooseCapture(id,data)),action('Deny',denyScript),approve)
 body.append(el('code','',plan.target.name+' · '+plan.target.path+' · L'+plan.target.line),
  el('p','','Choose fields for this function only. The script still needs separate approval.'))
 const box=el('div','captureFields')
 for(const name of plan.fields){
  const check=el('input')
  check.type='checkbox';check.checked=true;check.value=name
  check.onchange=()=>approve.disabled=!fields.some(b=>b.checked)
  const label=el('label','row')
  const kind=name==='return'?'Return value':plan.inputs.includes(name)?'Input at entry':'Local before each line and at exit'
  label.append(check,el('code','',name),el('small','',kind))
  fields.push(check)
  box.append(label)
 }
 body.append(box)
 if(plan.excluded.length)body.append(el('small','warning','Excluded inputs · '+plan.excluded.join(', ')))
 body.append(el('small','','Only booleans, None and finite numbers from −999,999,999 to 999,999,999. Text, objects and other values are withheld. Numbers can still be sensitive.'),
  el('small','','Up to '+plan.limit+' events for this function. At most two consecutive approved runs in local session memory. Use Debug → Forget values to erase them. Excluded from chat and exports.'))
}
async function forgetValues(){
 await runCall('forget')
 if(replay){replay.has_values=false;replay.can_forget=false}
 runBar.querySelector('.valuesToggle')?.remove()
 dialog.close()
 $('notice').textContent='Captured values cleared.'
}
async function openValues(runId){
 const request=(command,args={})=>runCall(command,{run_id:runId,...args})
 const catalog=await request('visits')
 const currentVisits=catalog.visits.filter(v=>v.latest)
 const previous=catalog.visits.filter(v=>!v.latest)
 sheet('Compare values',closeWalk(),action('Forget values',forgetValues))
 body.append(el('code','valueTitle',catalog.target.name+' · '+catalog.target.path))
 if(!currentVisits.length){
  body.append(el('p','',catalog.limited?'Trace incomplete. No visit was recorded.':'The latest run did not reach this function.'))
  return
 }
 dialog.classList.add('valueView')
 const selectors=el('div','valuePair')
 const callName=v=>'Call #'+v.invocation
 const describe=v=>(previous.length?(v.latest?'Latest':'Previous')+' #'+v.invocation:callName(v))+' · '+(v.caller||v.entry)
 const picker=(name,visits)=>{
  const label=el('label','',name)
  const input=el('select')
  input.setAttribute('aria-label',name)
  for(const v of visits)input.append(new Option(describe(v)+(v.capped?' · limit':''),v.key))
  label.append(input)
  selectors.append(label)
  return input
 }
 const single=catalog.visits.length===1
 const a=picker(single?'Recorded call':'Compare',catalog.visits)
 const b=single?null:picker('With',currentVisits)
 if(b){
  b.value=currentVisits.at(-1).key
  const site=currentVisits.at(-1).caller
  a.value=(previous.findLast(v=>site&&v.caller===site)||previous.at(-1)||currentVisits[0]).key
 }
 const panel=el('div','valuePanel')
 body.append(selectors,panel)
 if(catalog.limited)body.append(el('small','warning','Partial recording. Values beyond the capture limit are missing.'))
 body.append(el('small','','Private session · First difference means the earliest comparable observed change. Missing values are unknown. Line events are recorded before execution.'))
 let generation=0,timer
 function clear(){
  generation++
  clearTimeout(timer)
  panel.replaceChildren()
 }
 dialog.addEventListener('close',()=>{
  clear()
  dialog.classList.remove('valueView')
  if(selectors.isConnected){body.replaceChildren();actions.replaceChildren()}
 },{once:true})
 function unavailable(){
  clear()
  panel.append(el('p','warning','Recording unavailable or source changed. Refresh and run again.'))
 }
 async function loadPair(){
  clear()
  const ticket=generation
  if(a.value===b?.value){
   panel.append(el('p','','Choose two different calls.'))
   return
  }
  const pair=await request('compare_values',{left:a.value,right:b?.value??null})
  if(ticket!==generation)return
  const {rows,first}=pair
  const left=catalog.visits.find(v=>v.key===a.value)
  const right=currentVisits.find(v=>v.key===b?.value)
  const crossRun=right&&!left.latest
  const leftName=crossRun?'Previous run':callName(left)
  const rightName=right&&(crossRun?'Latest run':callName(right))
  let index=0,playing=false,serial=0
  const status=el('p','valueStatus')
  status.setAttribute('role','status')
  const lane=el('div','valuePair')
  const play=button(single?'Play':'Play both',()=>playing?pause():start(),'primary')
  const prev=tool('Previous step','previous',()=>go(index-1),true)
  const next=tool('Next step','next',()=>go(index+1),true)
  holdStep(prev,live=>go(index-1,false,live),()=>index===first)
  holdStep(next,live=>go(index+1,false,live),()=>index===first)
  const slider=el('input')
  slider.type='range';slider.min=1;slider.max=rows.length
  slider.setAttribute('aria-label','Comparison step')
  slider.oninput=()=>pause()
  slider.onchange=()=>go(Number(slider.value)-1)
  const reading=el('span','reading')
  const bar=el('div','row valueBar')
  bar.append(play,prev,slider,next,reading)
  const jump=button('Go to first difference',()=>go(first),'valueJump')
  const summary=el('div','row valueSummary')
  summary.append(status,jump)
  if(pair.verified)panel.append(el('strong','verifiedCase','Verified fix · The same test now passes.'))
  panel.append(bar,summary,lane)
  const format=cell=>cell.state==='observed'?(cell.value===null?'None':String(cell.value)):
   cell.state==='withheld'?'Withheld':'Not observed'
  function pane(step,row,label,side){
   const card=el('section','valuePane')
   card.append(el('small','eyebrow',label))
   if(!step){
    card.append(el('p','warning','No matching event'))
    return card
   }
   card.append(el('strong','',step.kind+' · line '+step.line))
   if(step.kind!=='call'){
    const inputs=rows[0][side]?.fields||{}
    const summary=Object.entries(inputs).map(([name,value])=>name+' = '+format(value))
    if(summary.length)card.append(el('small','valueInputs','At entry · '+summary.join(', ')))
   }
   if(step.expression)card.append(el('code','valueExpression',step.expression))
   if(step.exception)card.append(el('code','warning',step.exception))
   for(const [name,cell] of Object.entries(step.fields)){
    const line=el('div',row.changed.includes(name)?'valueField different':'valueField')
    const word=format(cell)
    line.append(el('code','',name),el('strong','',word))
    card.append(line)
   }
   if(!Object.keys(step.fields).length)card.append(el('small','','No selected values at this step.'))
   if(step.capped)card.append(el('small','warning','Capture limit reached'))
   return card
  }
  function show(n){
   index=n
   const row=rows[n]
   slider.value=n+1
   prev.disabled=n===0;next.disabled=n===rows.length-1
   reading.textContent='Step '+(n+1)+' of '+rows.length
   if(n===first&&document.activeElement===jump)slider.focus({preventScroll:true})
   jump.hidden=first==null||n===first
   const changed=row.changed.map(name=>{
    if(name==='exception')return 'Exception changed from '+row.left.exception+' to '+row.right.exception
    const field=name==='return'?'Return value':name
    return field+' changed from '+format(row.left.fields[name])+' to '+format(row.right.fields[name])
   })
   const present=row.left?leftName:rightName
   status.textContent=single?'One recorded call':!row.left||!row.right?
    'Only '+(crossRun?'the '+present.toLowerCase():present)+' has this step':
    changed.length?(n===first?'First difference · ':'')+changed.join(' · '):
    row.unknown.length?'Incomplete values · '+row.unknown.join(', '):
    first==null?'No confirmed value difference':n<first?'First difference at step '+(first+1):'No difference observed at this step'
   slider.setAttribute('aria-valuetext',reading.textContent+'. '+status.textContent)
   status.classList.toggle('different',!!changed.length)
   lane.replaceChildren(pane(row.left,row,leftName,'left'))
   if(b)lane.append(pane(row.right,row,rightName,'right'))
  }
  function pause(){
   clearTimeout(timer)
   serial++
   playing=false
   play.textContent=single?'Play':'Play both'
  }
  async function go(n,auto=false,live=()=>true){
   if(!auto)pause()
   const seq=++serial
   try{await request('value_check')}
   catch{if(ticket===generation)unavailable();return}
   if(ticket!==generation||seq!==serial||!live())return
   show(n)
   if(playing&&n!==first&&n<rows.length-1)timer=setTimeout(()=>go(n+1,true),1050)
   else pause()
  }
  function start(){
   playing=true;play.textContent='Pause'
   go(index===rows.length-1?0:index+1,true)
  }
  show(0)
 }
 a.onchange=()=>loadPair().catch(unavailable)
 if(b)b.onchange=a.onchange
 await loadPair()
}
