const fs = require('fs');
const src = fs.readFileSync(__dirname + '/kumar_city_map.js', 'utf8');
const checks = [
  ['traffic contains horizontal and vertical routes', /lane:'h'[\s\S]*lane:'v'/],
  ['cars move with frame-time based speed', /c\.x\+=c\.dir\*c\.speed\*dt[\s\S]*c\.y\+=c\.dir\*c\.speed\*dt/],
  ['cars wrap around map edges', /c\.x>W\+45[\s\S]*c\.x<-45[\s\S]*c\.y>H\+45[\s\S]*c\.y<-45/],
  ['pedestrians follow sidewalk waypoint routes', /const walkerRoutes=\[[\s\S]*w\.route\[\(w\.seg\+1\)%w\.route\.length\]/],
  ['pedestrians animate their walking limbs', /Math\.sin\(now\/115\+w\.phase\)/],
  ['scheduled named NPCs walk toward their destinations', /function stepNpcs\(targets\)[\s\S]*?p\.x\+=dx\/d\*step[\s\S]*?function drawNpcs/],
  ['traffic and pedestrians are rendered in the city draw loop', /drawTraffic\(\);[\s\S]*drawWalkers\(\);/],
];
let failed = 0;
for (const [name, re] of checks) { const ok = re.test(src); console.log(`${ok ? 'ok' : 'FAIL'} - ${name}`); if (!ok) failed++; }
console.log(`${checks.length-failed}/${checks.length} passed`);
process.exitCode = failed ? 1 : 0;
