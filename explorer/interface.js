// UI marks are local paths. File names, project labels and Python text always use text nodes.
const marks={
 search:'M17 17l4 4 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0',
 refresh:'M20 5v5h-5 M20 10a8.2 8.2 0 1 0-.8 6.1',
 sun:'M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5',
 moon:'M20.5 14.5A9 9 0 0 1 9.5 3.5a9 9 0 1 0 11 11Z',
 book:'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14',
 run:'M6 4Q6 2 8 3.3L20 11q1.6 1 0 2L8 20.7Q6 22 6 20Z',
 map:'M3 9h6v6H3z M16 3h5v5h-5z M16 16h5v5h-5z M9 12h3.5 M16 5.5h-3.5v13H16',
 list:'M8 5h13M8 12h13M8 19h13M3 5h.5M3 12h.5M3 19h.5',
 fit:'M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5',
 mini:'M3 4h18v16H3z M6 7h8v6H6z M16 16h2',
 minus:'M5 12h14',plus:'M5 12h14M12 5v14',
 code:'M7 7l-5 5 5 5M17 7l5 5-5 5M14 4l-4 16',
 close:'M6 6l12 12M6 18L18 6',
 back:'M20 12H4m7-7-7 7 7 7',forward:'M4 12h16m-7-7 7 7-7 7',
 previous:'M17 5l-9 7 9 7zM5 5v14',next:'M7 5l9 7-9 7zM19 5v14',
 arrow:'M9 5l7 7-7 7',
 file:'M5 3h9l5 5v13H5Z M14 3v6h5 M9 13h6m-6 4h4',
 folder:'M2 6q0-2 2-2h5l3 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2z M2 10h20',
 function:'M17 4q-6-2-7 5L8 16q-1 5-6 4M6 10h9m-1 4 6 6m0-6-6 6',
 method:'M8 5Q2 12 8 19M16 5q6 7 0 14M12 12h.1',
 class:'M12 2l9 5v10l-9 5-9-5V7z M12 22V12L3 7m9 5 9-5',
 pin:'M6 21V5q0-2 2-2h8q2 0 2 2v16l-6-4z',
 note:'M15 5l4 4M5 15 17 3q1-1 2 0l2 2q1 1 0 2L9 19l-5 1z',
 focus:'M4 8V4h4m8 0h4v4M4 16v4h4m8 0h4v-4M16 12a4 4 0 1 0-8 0 4 4 0 1 0 8 0',
 route:'M8 6a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0M8 6h9q5 0 4 3-1 3-6 3H8q-5 0-5 3t5 3h12m-4-4 4 4-4 4',
 impact:'M5 5c-1 5 2 7 7 7h8M5 19c-1-5 2-7 7-7m4-4 4 4-4 4',
 ask:'M3 6q0-2 2-2h14q2 0 2 2v10q0 2-2 2h-9l-6 4v-4q-1-1-1-2Z M8 9h8m-8 4h5',
 bundles:'M3 4c9 0 9 8 14 8M3 20c9 0 9-8 14-8M3 12h18m-4-4 4 4-4 4',
 alert:'M12 3 2 20h20Z M12 9v4m0 3v.2'
}
function icon(name){
 const ns='http://www.w3.org/2000/svg'
 const svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path')
 svg.setAttribute('viewBox','0 0 24 24')
 svg.setAttribute('aria-hidden','true')
 svg.setAttribute('class','icon '+name)
 path.setAttribute('d',marks[name]||marks.code)
 svg.append(path)
 return svg
}
function tool(label,mark,fn,compact=false){
 const b=button('',fn,'tool')
 b.append(icon(mark))
 if(compact){
  b.title=label
  b.setAttribute('aria-label',label)
 }else b.append(el('span','',label))
 return b
}
function symbolIcon(s){
 if(s?.kind==='web')return icon(s.unresolved?'alert':s.type==='file'?'file':s.type==='request'?'forward':'code')
 return icon(s?.kind==='module'||s?.kind==='resource'?'file':s?.kind||'alert')
}
for(const target of document.querySelectorAll('[data-icon]'))target.prepend(icon(target.dataset.icon))

// Highlight a Python excerpt without parsing HTML or evaluating any source.
function renderSource(pre,item){
 const tokens=/(#[^\n]*|"""|'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(\b(?:False|True|None|\d+(?:\.\d+)?)\b)|(\b(?:as|and|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield)\b)|(\b[a-zA-Z_]\w*(?=\s*\())/g
 let triple=''
 item.source.split('\n').forEach((line,i)=>{
  const content=el('span','sourceText')
  tokens.lastIndex=0
  let cursor=0
  while(cursor<line.length){
   if(triple){
    const end=line.indexOf(triple,cursor)
    const stop=end<0?line.length:end+3
    content.append(el('span','string',line.slice(cursor,stop)))
    if(end>=0)triple=''
    tokens.lastIndex=cursor=stop
    continue
   }
   const part=tokens.exec(line)
   if(!part)break
   const value=part[0]
   if(value==='"""'||value==="'''")triple=value
   const role=part[1]?(value[0]==='#'?'comment':'string'):part[2]?'literal':part[3]?'keyword':'callable'
   content.append(line.slice(cursor,part.index),el('span',role,value))
   cursor=tokens.lastIndex
  }
  content.append(line.slice(cursor))
  const row=el('span','sourceRow')
  row.append(el('i','',item.line+i),content)
  pre.append(row)
 })
}
