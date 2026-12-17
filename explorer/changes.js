// Private comparison, always recomputed by the server for the current snapshot.
const compareCall=(command,args={})=>call('changes',{command,...args})
const canCompare=run=>run.state==='failed'&&!run.incomplete&&!run.stale
const verdicts={
 unchanged:'Waiting for an edit. Refresh after changing the selected code.',
 needs_run:'The selected code changed. Review the same test to check it.',
 different_case:'A different script ran. Repeat the original test.',
 case_changed:'The test file changed or was removed. Restore it or start again.',
 outside:'Changes outside scope. Review them before relying on this test.',
 stale:'The last result belongs to older source. Run the test again.',
 incomplete:'The recording is incomplete. This result cannot verify a fix.',
 unobserved:'The test did not reach every edited target in both runs.',
 failed:'The same test still fails.',
 passed:'The same test passed on this snapshot.'
}

function chooseScope(run){
 sheet('Check a fix',closeWalk())
 body.append(el('small','eyebrow','Failing case'),el('code','',run.entry),
  el('p','','Choose what you plan to change. Keep the test file unchanged. This comparison lasts for this session.'))
 const pins=map.pins.filter(p=>p.status==='current')
 function option(label,items){
  const b=action(label,async()=>{
   const report=await compareCall('begin',{run_id:run.id,ids:items.map(i=>i.id)})
   map.comparing=true
   endReplay()
   displayComparison(report)
  },'entry')
  b.append(el('small','',items.map(i=>i.name).join(' · ')))
  body.append(b)
 }
 const item=selected?.item
 if(item&&item.path!==run.entry)option('Track selected definition',[item])
 if(pins.length)option('Track bookmarks',pins)
 if(!pins.length&&(!item||item.path===run.entry)){
  body.append(el('p','','Open the function you want to fix on the map, then choose Check a fix again. You can also bookmark several functions.'))
  actions.append(button('Choose on map',()=>dialog.close(),'primary'))
 }
}

async function refreshComparison(){
 load({token,map:await call('refresh')})
 await openComparison()
}

async function openComparison(){
 try{displayComparison(await compareCall('report'))}
 catch(error){
  if(!['source_changed','stale_snapshot'].includes(error.message))throw error
  sheet('Source changed',closeWalk(),action('Refresh changes',refreshComparison,'primary'))
  body.append(el('p','','Refresh to compare the current files with the original failing run.'))
 }
}

function displayComparison(report){
 if(!report.before)throw Error('expired_request')
 const {before,after,targets,files,verdict}=report
 sheet('Compare changes',closeWalk())
 const panel=el('div','comparison')
 body.append(panel)
 const section=(title,value)=>{
  const area=el('section')
  const heading=el('div','row')
  heading.append(el('h3','',title),el('small','',value))
  area.append(heading);panel.append(area)
  return area
 }
 const scope=section('Requested scope',targets.length+' selected')
 const ids=targets.map(t=>t.id)
 for(const t of targets){
  const row=el('div','diffRow')
  const name=t.before.name||t.before.path
  if(t.after){
   const open=button('',()=>{dialog.close();visit(t.id)},'openTarget')
   open.setAttribute('aria-label','Open '+name+' on map')
   open.title='Open on map'
   open.append(el('code','',name),icon('forward'))
   row.append(open)
  }else row.append(el('code','',name))
  row.append(el('small','',t.status))
  scope.append(row)
  if(t.status==='modified'){
   const details=el('details')
   details.append(el('summary','','Compare source'))
   for(const [label,item] of [['Before',t.before],['After',t.after]]){
    const pre=el('pre')
    renderSource(pre,item)
    details.append(el('small','',label+' · '+item.path+' · L'+item.line+(item.truncated?' · excerpt':'')),pre)
   }
   scope.append(details)
  }
 }
 if(verdict==='unchanged'&&(ids.length===1||ids.join()===map.pins.map(p=>p.id).join())){
  scope.append(button('Ask __HOST_NAME__ about this scope',()=>{
   dialog.close()
   question(ids,null,'Suggest a targeted fix within these definitions. Keep the test and other code unchanged. Explain how to check the result.')
  }))
 }
 const observed=section('Observed edits',files.length+' Python '+(files.length===1?'file':'files'))
 if(!files.length)observed.append(el('small','','No indexed Python changes yet.'))
 for(const file of files){
  const row=el('div','diffRow')
  row.append(el('code','',file.path),el('small',file.outside?'outside':'',file.kind+(file.outside?' · Outside scope':'')))
  observed.append(row)
 }
 if(report.coverage_changed)observed.append(el('small','outside','Skipped paths changed. Coverage differs.'))
 const tested=section('Test result',report.snapshot.slice(0,10))
 for(const [label,result] of [['Before',before],['Latest',after]]){
  const row=el('div','diffRow')
  const failure=result?.failure
  row.append(el('span','',label),el('code','',result?result.entry:'No rerun'),
   el('strong',result?.state==='failed'?'outside':'',result?.state==='passed'?'Passed':result?runLabels[result.state]:''))
  tested.append(row)
  if(result)tested.append(el('small','',result.snapshot.slice(0,10)+(label==='Latest'&&result.snapshot!==report.snapshot?' · Older source':'')+(failure?' · '+failure.path+' · L'+failure.line:'')))
 }
 tested.append(el('p',verdict==='passed'?'confirmed':'',verdicts[verdict]||'Run status · '+runLabels[verdict]))
 if(verdict==='passed')tested.append(el('small','','Applies to this case only. Review the result on a related walkthrough stop to share it.'))
 if(after&&replay?.has_values&&replay.id===after.id&&!replay.stale)
  tested.append(action('Compare values',()=>openValues(after.id)))
 panel.append(action('End comparison',async()=>{
  await compareCall('clear')
  map.comparing=false
  endReplay()
  dialog.close()
 }))
 actions.append(action('Refresh changes',refreshComparison,verdict==='unchanged'?'primary':''))
 if(report.entry_id&&files.length)actions.append(action('Review rerun',()=>reviewScript(report.entry_id),'primary'))
}
