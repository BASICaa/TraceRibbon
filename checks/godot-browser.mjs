import assert from 'node:assert/strict'
import {mkdirSync,writeFileSync,appendFileSync} from 'node:fs'
import {join} from 'node:path'

export function fixture(root){
 mkdirSync(join(root,'.godot'),{recursive:true})
 writeFileSync(join(root,'.godot','private.gd'),'func nope(): pass')
 writeFileSync(join(root,'project.godot'),'[application]\nrun/main_scene="res://Main.tscn"')
 writeFileSync(join(root,'Main.tscn'),`[gd_scene format=3]
[ext_resource type="PackedScene" path="res://Light.tscn" id="1"]
[node name="Main" type="Node"]
[node name="Light" parent="." instance=ExtResource("1")]`)
 writeFileSync(join(root,'Light.tscn'),`[gd_scene format=3]
[ext_resource type="Script" path="res://switch.gd" id="7"]
[node name="Lamp" type="Node"]
script = ExtResource("7")
[node name="Button" type="Button" parent="."]
[connection signal="pressed" from="Button" to="." method="turn_on"]`)
 writeFileSync(join(root,'switch.gd'),'extends Node\nfunc turn_on():\n    illuminate()\nfunc illuminate():\n    pass')
}

export async function testGodot(app,root,messages,reopen){
 const {p,f,$}=await app(960)
 const click=name=>f.getByRole('button',{name,exact:true}).click()
 const card=name=>$('#results .node').filter({has:f.getByText(name,{exact:true})})
 const here=name=>$('#context strong').filter({hasText:name}).waitFor()
 await click('Create map')
 await $('footer[data-godot^="4 Godot files"]').waitFor()
 await click('Explore Godot')
 await here('Main.tscn')
 assert.equal(await $('.webPicker option').count(),4)
 await card('Light.tscn').click()
 await here('Light.tscn')
 await card('switch.gd').waitFor()
 await $('.webLink').filter({hasText:'connects'}).click()
 await $('.webSite').filter({hasText:'Light.tscn · L6'}).waitFor()
 await click('Follow turn_on')
 await here('turn_on')
 await card('illuminate').click()
 await here('illuminate')
 await p.setViewportSize({width:390,height:820})
 await click('Scene nodes & symbols')
 await $('#dialog input').fill('Button')
 await $('#dialog input').press('Enter')
 await $('.resourceList .entry').filter({hasText:'Button'}).click()
 await here('Button')
 assert.ok(await $('body').evaluate(e=>e.scrollWidth<=e.clientWidth))
 appendFileSync(join(root,'switch.gd'),'\nfunc again():\n    pass\n')
 await card('turn_on').click()
 await $('#notice').filter({hasText:'Godot files changed'}).waitFor()
 await click('Reload Godot')
 await here('Main.tscn')
 assert.deepEqual(messages,[])
 await p.close()
 await reopen('res://switch.gd')
 const direct=await app(760)
 await direct.$('#context strong').filter({hasText:'switch.gd'}).waitFor()
 await direct.$('#results .node').filter({hasText:'again'}).waitFor()
 await direct.p.close()
 console.log('Godot · direct file command, create, scene, signal, call, mobile catalog and stale reload passed')
}
