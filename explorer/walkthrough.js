// Embedded in the same sandboxed resource as the map.
let activeRoute, request
const walk=(command,args={})=>call('walk',{command,...args})
const action=(label,fn,style)=>button(label,()=>submit(fn),style)
const body=$('body'), actions=$('actions')
const closeWalk=()=>button('Close',()=>dialog.close())
dialog.addEventListener('close',()=>dialog.classList.remove('walk'))

function sheet(title,...controls){
 dialog.classList.add('walk')
 $('heading').textContent=title
 $('heading').tabIndex=-1
 body.replaceChildren()
 actions.replaceChildren(...controls)
 $('feedback').textContent=''
 if(!dialog.open)dialog.showModal()
 dialog.scrollTop=0
 $('heading').focus({preventScroll:true})
}
function field(name,value,limit,rows=1){
 const box=el('label','',name),input=el(rows===1?'input':'textarea')
 if(rows>1)input.rows=rows
 input.dir='auto';input.maxLength=limit;input.value=value
 box.append(input);body.append(box)
 return input
}
function routeHeader(){
 const resume=$('resume')
 resume.replaceChildren()
 const r=map.routes.find(r=>r.id===activeRoute)
 const reviews=map.routes.reduce((sum,r)=>sum+r.reviews,0)
 const label='Tour'+(reviews?' · '+reviews+' to review':'')
 $('routes').querySelector('span').textContent=label
 $('routes').classList.toggle('hasReviews',!!reviews)
 $('routes').title=reviews?label:'Record or resume a walkthrough'
 if(request&&request.version!==map.version.revision)request=null
 if(r)resume.append(el('strong','',r.question),button('Resume · '+r.position+' of '+r.count,()=>openRoute(r.id)))
 if(request)resume.append(checkDraft())
 studio.header()
}
function openRoute(id){
 submit(async()=>display((await walk('open',{route_id:id})).tour))
}
function library(){
 if(!map)return
 sheet('Tours',closeWalk())
 studio.library(body)
 for(const path of actionTours)body.append(button('Action tour · '+path.steps[0].name+' → '+path.steps.at(-1).name,()=>showAction(path,0,true),'entry'))
 if(request)body.append(checkDraft())
 for(const r of map.routes){
  const b=button(r.question,()=>openRoute(r.id),'entry')
  b.append(el('small',r.reviews?'warning':'','Resume at '+r.position+' of '+r.count+
    (r.reviews?' · '+r.reviews+' need review':'')))
  body.append(b)
 }
 const pins=map.pins.filter(p=>p.status==='current')
 if(selected||pins.length){
  body.append(el('small','eyebrow','Start a walkthrough'))
  if(selected)body.append(button('Use '+selected.item.name,()=>startRoute([selected.item]),'entry'))
  if(pins.length)body.append(button('Use '+pins.length+' current pins',()=>startRoute(pins),'entry'))
 }else body.append(el('p','','Open a definition or pin a group of functions to start a new walkthrough.'))
}
$('routes').onclick=library

function startRoute(scope){
 sheet('New walkthrough',button('Back',library))
 body.append(el('div','references',scope.map(x=>x.name).join(' · ')))
 const q=field('Question','',400),a=field('Audience','New developer',100)
 const info=()=>({ids:scope.map(x=>x.id),question:q.value,audience:a.value})
 body.append(el('small','','Start with the first definition. Other pins support its claim. A __HOST_NAME__ draft can arrange these sources into separate stops.'))
 if(canSend)actions.append(action('Preview __HOST_NAME__ request',()=>previewDraft(info())))
 actions.append(button('Write first stop',()=>{
  if(!q.value.trim()||!a.value.trim()){$('feedback').textContent='Enter a question and audience.';return}
  writeStop(null,null,info(),scope.map(x=>x.name),()=>startRoute(scope))
 },'primary'))
 q.focus()
}
async function saveWalk(command,args){
 const result=await walk(command,args)
 map=result.map
 header()
 display(result.tour)
}
function writeStop(tour,stop,args,labels,back){
 sheet(stop?'Edit stop':tour?'Add a stop':'First stop',button('Back',back))
 body.append(el('div','references',labels.join(' · ')))
 const title=field('Stop title',stop?.title||'',100)
 const claim=field('What does this code tell us?',stop?.claim||'',600,3)
 const why=field('Why continue or what comes next?',stop?.why||'',240,2)
 const note=field('Private note (optional)',stop?.note||'',1000,2)
 actions.append(action('Save stop',()=>saveWalk(stop?'edit':tour?'add':'create',{
  ...args,route_id:tour?.id,title:title.value,claim:claim.value,why:why.value,note:note.value
 }),'primary'))
 title.focus()
}
function describe(s){
 const card=el('article','stop')
 card.append(el('h3','',s.title),el('div','claim',s.claim),el('div','why',s.why))
 if(s.outcome)card.append(el('div','runOutcome',s.outcome))
 for(const [i,r] of s.references.entries()){
  const line=r.line?' · L'+r.line:' · Missing'
  card.append(el('div','references'+(r.changed||!r.line?' warning':''),
   (i?'Supports · ':'')+r.name+line+(r.changed?' · Definition or call target changed':'')))
 }
 return card
}
function display(t,reader=false,pos=t.stops.findIndex(s=>s.id===t.current)){
 const s=t.stops[pos],args={route_id:t.id}
 const move=(cmd,params={})=>saveWalk(cmd,{...args,...params})
 const go=i=>reader?display(t,true,i):move('go',{stop:t.stops[i].id})
 if(!reader)studio.syncTour(t)
 activeRoute=t.id
 routeHeader()
 sheet(t.question,reader?button('Back to editor',()=>openRoute(t.id)):button('All routes',library),closeWalk())
 body.append(el('small','eyebrow',(reader?'Reader preview':'Walkthrough')+'  /  '+t.audience+'  /  '+(pos+1)+' of '+t.stops.length))
 const progress=el('div','progress')
 t.stops.forEach((item,i)=>{
  const b=action((item.pinned?'★ ':'')+(i+1)+(item.status&&item.status!=='current'?' !':''),()=>go(i))
  b.title=item.title
  b.setAttribute('aria-label','Stop '+(i+1)+' · '+item.title)
  b.setAttribute('aria-pressed',String(i===pos))
  progress.append(b)
 })
 if(t.stops.length>1)body.append(progress)
 const card=describe(s)
 body.append(card,el('small','', (s.origin==='suggestion'?'AI suggestion':'Author')+(s.outcome?' · Recorded test result':' · Static source · No run attached')))
 if(pos>0)actions.append(action('Previous stop',()=>go(pos-1)))
 if(pos+1<t.stops.length)actions.append(action('Next stop',()=>go(pos+1),'primary'))
 if(reader)return
 if(!t.stops.some(step=>step.status!=='current'))actions.prepend(button('Play on canvas',()=>studio.play(t)))
 if(s.old_result)card.append(el('small','warning','The attached result belongs to older source. It is hidden from readers.'))
 const outcomeTools=el('div','row')
 if(map.comparing&&s.status==='current'){
  outcomeTools.append(action('Review test result',async()=>{
   const preview=await walk('review_result',args)
   sheet('Attach this result?',button('Back to editor',()=>display(t)))
   body.append(el('small','eyebrow','Selected stop'),el('h3','',s.title),
    el('small','','Local test · '+preview.entry),el('div','runOutcome',preview.outcome),
    el('small','','Only this summary can accompany the stop. Choose whether to share it when exporting HTML.'))
   actions.append(action('Attach result',()=>move('attach_result',{ticket:preview.ticket}),'primary'))
  }))
 }
 if(s.outcome||s.old_result)outcomeTools.append(action('Remove result',()=>move('remove_result')))
 if(outcomeTools.children.length)body.append(outcomeTools)
 if(s.note)body.append(el('div','private','Private · '+s.note))
 if(s.status!=='current'){
  card.prepend(el('strong','warning',({missing:'Source missing',ambiguous:'Multiple definitions match',needs_review:'Review this claim'})[s.status]))
  card.append(el('small','',s.status==='needs_review'?'Check the current source and revise the claim before confirming.':'Open the replacement on the map, then resume this stop to reconnect it.'))
 }
 for(const [i,r] of s.references.entries()){
  const id=s.anchors[i]
  if(r.line){
   const code=el('pre')
   code.hidden=true
   const inspect=action('Show '+r.name,async()=>{
    if(code.hidden){
     const {item}=await call('inspect',{symbol_id:id})
     code.textContent=item.source+(item.truncated?'\n… excerpt only':'')
    }
    code.hidden=!code.hidden
    inspect.textContent=(code.hidden?'Show ':'Hide ')+r.name
    $('feedback').textContent=''
   })
   const tools=el('div','row')
   tools.append(inspect,button('Inspect on map',()=>{dialog.close();visit(id)}))
   card.append(tools,code)
  }
  if((!r.line||s.status==='ambiguous')&&selected&&id!==selected.item.id)
   card.append(action('Replace '+r.name+' with '+selected.item.name,()=>move('repair',{replace:id,with_id:selected.item.id})))
 }
 if(s.status==='needs_review')card.append(action('Confirm current evidence',()=>move('repair'),'primary'))
 const row=el('div','row')
 row.append(button('Edit stop',()=>writeStop(t,s,{},s.references.map(r=>r.name),()=>display(t))),
  action('Reader preview',async()=>display((await walk('reader',args)).tour,true,0)))
 row.append(button('Export',()=>chooseShare(t)))
 if(t.canUndo)row.append(action('Undo',()=>move('undo')))
 body.append(row)
 const details=el('details'),tools=el('div','row')
 details.append(el('summary','','Arrange & add stops'),tools)
 if(pos)tools.append(action('Move earlier',()=>move('earlier')))
 if(pos+1<t.stops.length)tools.append(action('Move later',()=>move('later')))
 tools.append(action(s.pinned?'Unpin stop':'Pin stop',()=>move('pin')))
 if(t.stops.length<24){
  if(selected)tools.append(button('Add '+selected.item.name,()=>writeStop(t,null,{ids:[selected.item.id]},[selected.item.name],()=>display(t))))
  else tools.append(el('small','','Open code on the map and resume here to add a stop.'))
  tools.append(action('Split into two',()=>move('split')))
 }
 if(t.stops.length>1)tools.append(action('Remove stop',()=>move('remove')))
 if(canSend&&s.status==='current')tools.append(action('Suggest replacement',()=>previewDraft(args,t)))
 body.append(details)
}

async function previewDraft(args,tour){
 const {ticket,message}=await walk('prompt',args)
 const scope={ticket,route_id:tour?.id}
 request=null
 routeHeader()
 sheet('Review __HOST_NAME__ request',action('Cancel',async()=>{
  await walk('discard',scope)
  if(args.path)dialog.close();else if(tour)display(tour);else library()
 }))
 body.append(el('small','','Only this text goes to the conversation. The draft stays unsaved until accepted.'),el('pre','',message))
 actions.append(action('Send request',async()=>{
  const verified=await walk('authorize',scope)
  if(verified.message!==message)throw Error('stale_snapshot')
  const result=await sendReviewed(message)
  if(!result||result.isError){
   await walk('discard',scope)
   sheet('Request declined',closeWalk())
   throw Error('denied')
  }
  request={scope,tour,version:map.version.revision}
  routeHeader()
  sheet('Waiting for __HOST_NAME__',closeWalk(),checkDraft())
  body.append(el('p','','Check this draft after __HOST_NAME__ replies. A map edit, new request or 15 minutes ends the request.'))
 },'primary'))
}
function checkDraft(){
 return action('Check draft',async()=>{
  const {scope,tour}=request
  const {draft}=await walk('check',scope)
  sheet('Review suggestions',action('Discard',async()=>{
   await walk('discard',scope)
   request=null;routeHeader()
   if(tour)display(tour);else library()
  }))
  if(tour)body.append(el('small','eyebrow','Current wording'),describe(tour.stops.find(s=>s.id===tour.current)))
  body.append(el('small','eyebrow','Proposed · Check each claim against the static source'))
  for(const stop of draft.stops)body.append(describe(stop))
  actions.append(action(tour?'Accept replacement':'Accept draft',()=>saveWalk('accept',scope),'primary'))
 },'primary')
}
