"use strict";
const fs=require('fs'),assert=require('assert');
const html=fs.readFileSync(__dirname+'/kumar_app.html','utf8');
const checks=[
 ['interior scene uses a themed floor per building',/kw-room-\$\{esc\(room\.place_id\|\|'home'\)\}/],
 ['interior has its own virtual joystick',/id="kw-room-joy"[\s\S]*?id="kw-room-joy-knob"/],
 ['interior movement sends server-validated room_move updates',/function rtRoomInput\([\s\S]*?rtSend\(\{t:'room_move',x,y\}\)/],
 ['joystick pointer events support touch and release',/function bindRoomJoystick\([\s\S]*?pointerdown[\s\S]*?pointermove[\s\S]*?pointerup[\s\S]*?pointercancel/],
 ['room actor layer is updated on every realtime packet',/function rtOnMsg\(m\)[\s\S]*?rtPushActors\(\);\s*rtRenderRoomActors\(\);/],
 ['other room players display their live names and avatars',/function rtRenderRoomActors\([\s\S]*?RT\.roomPlayers[\s\S]*?n\.name[\s\S]*?n\.avatar/],
 ['arrow-only movement row removed',html=>!html.includes('data-world-room-step="0,-5"')],
 ['room movement timer is stopped when leaving or disconnecting',/function rtDisconnect\(\)\{\s*rtRoomInput\(0,0\)/],
];
let fail=0;for(const [n,re] of checks){const ok=typeof re==='function'?re(html):re.test(html);console.log((ok?'ok':'FAIL')+' - '+n);if(!ok)fail++}console.log(`${checks.length-fail}/${checks.length} passed`);process.exitCode=fail?1:0;
