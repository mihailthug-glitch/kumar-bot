const fs = require('fs');
const html = fs.readFileSync(__dirname + '/kumar_app.html', 'utf8');
const checks = [
  ['public buildings show enter action when player is there', /p\.here&&\['bank','hospital','police','supermarket','restaurant'\]\.includes\(p\.id\)[\s\S]*?data-world-public-enter/],
  ['public entry calls server API before joining realtime room', /async function worldEnterPublic[\s\S]*?action:'enter_public'[\s\S]*?rtSend\(\{t:'room_enter',kind:'public',place\}\)/],
  ['public interior displays its own title and description', /room\.kind==='public'[\s\S]*?room\.title[\s\S]*?room\.description/],
  ['reconnect restores public room by place id', /S\.worldRoom&&S\.worldRoom\.kind==='public'[\s\S]*?place:S\.worldRoom\.place_id/],
  ['public entry is wired to delegated action handler', /worldPublicEnter!==undefined\)return worldEnterPublic/],
];
let failed = 0;
for (const [name, re] of checks) { const ok = re.test(html); console.log(`${ok ? 'ok' : 'FAIL'} - ${name}`); if (!ok) failed++; }
console.log(`${checks.length-failed}/${checks.length} passed`); process.exitCode = failed ? 1 : 0;
