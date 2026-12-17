import assert from 'node:assert/strict'

// Sample real text colors in the packaged frame. The workspace uses opaque
// surfaces. Follow transparent descendants up to the nearest painted surface.
async function contrast($,selector){
 const minimum=await $(selector).evaluateAll(elements=>{
  function luminance(rgb){
   const [r,g,b]=rgb.match(/\d+/g).map(c=>c/255)
    .map(c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4)
   return .2126*r+.7152*g+.0722*b
  }
  return elements.filter(e=>e.getClientRects().length).reduce((min,e)=>{
   let parent=e
   while(getComputedStyle(parent).backgroundColor==='rgba(0, 0, 0, 0)')parent=parent.parentElement
   const a=luminance(getComputedStyle(e).color),b=luminance(getComputedStyle(parent).backgroundColor)
   return Math.min(min,(Math.max(a,b)+.05)/(Math.min(a,b)+.05))
  },Infinity)
 })
 assert.ok(Number.isFinite(minimum)&&minimum>=4.5,'Low or missing text contrast on '+selector+': '+minimum)
 return minimum
}

export async function testWorkspace(p,$,width){
 const box=await $('#viewport').boundingBox()
 assert.ok(box.y<=(width<580?170:125),'Map pushed down at '+width)
 assert.ok(box.height>=650,'Map too short at '+width)
 const clipped=await $('#viewport').evaluate(view=>{
  const box=view.getBoundingClientRect()
  return Array.from(view.querySelectorAll('.tile')).filter(e=>{
   const r=e.getBoundingClientRect()
   return r.left<box.left||r.right>box.right||r.top<box.top||r.bottom>box.bottom
  }).map(e=>e.innerText)
 })
 assert.deepEqual(clipped,[],'Initial delivery map should fit at '+width)
 assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth&&e.scrollHeight<=innerHeight))
 const text='h1,.level,.automatic,#stats,.sourceKey,.card .location,.card .node code'
 const dark=await contrast($,text)
 await $('#theme').click()
 const light=await contrast($,text)
 await $('#theme').click()
 await $('#viewport').focus()
 await p.keyboard.press('/')
 assert.ok(await $('#query').evaluate(e=>e===document.activeElement))
 console.log('Map',width,'top',box.y,'height',box.height,'dark/light minimum',dark.toFixed(2),light.toFixed(2))
}

export async function testSource($,width){
 assert.deepEqual(await $('.open .sourceText').allTextContents(),['def fee(amount):','    return 0 if amount >= 50 else 6'])
 const editor=await $('.open pre').boundingBox(),bar=await $('.open .tools').boundingBox()
 const view=await $('#viewport').boundingBox()
 assert.ok(editor.y>=view.y&&bar.y+bar.height<=view.y+view.height,'Source and actions stay in the map')
 assert.ok(bar.height<=50,'Sample actions must fit on one row at '+width)
 const text='.sourceRow i,.sourceText,.keyword,.literal,.callable,.askCode,.branch .relation,.branch .evidence'
 const dark=await contrast($,text)
 await $('#theme').click()
 const light=await contrast($,text)
 await $('#theme').click()
 console.log('Code',width,'top',Math.round(editor.y),'dark/light minimum',dark.toFixed(2),light.toFixed(2))
}
