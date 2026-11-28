const fs = require('fs');
const html = fs.readFileSync(__dirname + '/kumar_app.html', 'utf8');
const checks = [
  ['six RP actions are available in room UI', /data-world-room-emote="wave"[\s\S]*?data-world-room-emote="dance"[\s\S]*?data-world-room-emote="clap"[\s\S]*?data-world-room-emote="laugh"[\s\S]*?data-world-room-emote="heart"[\s\S]*?data-world-room-emote="sit"/],
  ['room emote button sends realtime action', /worldRoomEmote!==undefined\)return rtSend\(\{t:'room_emote',emote:String\(d\.worldRoomEmote\)\}\)/],
  ['client receives emote and sets short display lifetime', /case 'room_emote':RT\.roomEmotes\[m\.uid\]=\{emoji:m\.emoji,until:Date\.now\(\)\+3200\}/],
  ['own player displays received emote bubble', /RT\.roomEmotes\[me\.uid\][\s\S]*?kw-room-emote/],
  ['other players display received emote bubble', /RT\.roomEmotes\[id\][\s\S]*?kw-room-emote/],
];
let failed = 0;
for (const [name, re] of checks) { const ok = re.test(html); console.log(`${ok ? 'ok' : 'FAIL'} - ${name}`); if (!ok) failed++; }
console.log(`${checks.length-failed}/${checks.length} passed`); process.exitCode = failed ? 1 : 0;
