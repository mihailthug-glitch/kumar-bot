const fs = require('fs');
const html = fs.readFileSync(__dirname + '/kumar_app.html', 'utf8');
const checks = [
  ['room entry follows successful server-side home visit', /worldVisitHome[\s\S]*?rtSend\(\{t:'room_enter',owner:Number\(r\.visit\.owner_uid\)\}\)/],
  ['room state populates remote occupants', /case 'room_state':[\s\S]*?RT\.roomPlayers\[p\.uid\]/],
  ['remote movement updates occupant position', /case 'room_pos':[\s\S]*?RT\.roomPlayers\[m\.uid\]/],
  ['local room movement sends WebSocket intent', /function worldRoomStep[\s\S]*?rtSend\(\{t:'room_move',x,y\}\)/],
  ['interior joystick replaces arrow-only controls', /id="kw-room-joy"[\s\S]*?id="kw-room-joy-knob"/],
  ['closing room stops joystick and sends leave intent', /worldRoomClose!==undefined\)\{rtRoomInput\(0,0\);rtSend\(\{t:'room_leave'\}\)/],
  ['reconnect restores room membership', /if\(S\.worldRoom&&S\.worldRoom\.owner_uid\)rtSend\(\{t:'room_enter'/],
];
let failed = 0;
for (const [name, re] of checks) {
  const ok = re.test(html);
  console.log(`${ok ? 'ok' : 'FAIL'} - ${name}`);
  if (!ok) failed++;
}
console.log(`${checks.length - failed}/${checks.length} passed`);
process.exitCode = failed ? 1 : 0;
