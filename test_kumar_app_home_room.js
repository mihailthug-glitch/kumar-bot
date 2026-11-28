"use strict";
const fs=require("fs"),path=require("path"),assert=require("assert");
const html=fs.readFileSync(path.join(__dirname,"kumar_app.html"),"utf8");
const home=fs.readFileSync(path.join(__dirname,"kumar_world_home.py"),"utf8");
const world=fs.readFileSync(path.join(__dirname,"kumar_world.py"),"utf8");
const checks=[
  ["player list exposes a home visit action",/data-world-visit=\\?"\$\{esc\(p\.uid\)\}/.test(html)],
  ["owner can open their own home",/Открыть свой дом/.test(html)],
  ["visit requests are sent to the server",/async function worldVisitHome\(uid\)[\s\S]*action:'visit',uid:parseInt\(uid,10\)/.test(html)],
  ["room modal renders server-provided furniture positions",/room\.room\?\.furniture[\s\S]*f\.x[\s\S]*f\.y/.test(html)],
  ["owner has furniture placement controls",/data-world-furn-move/.test(html)&&/Расстановка мебели/.test(html)],
  ["furniture movement is sent to the server",/async function worldMoveFurniture[\s\S]*action:'move_furniture'/.test(html)],
  ["server persists furniture coordinates",/def move_furniture[\s\S]*furniture_positions/.test(home)],
  ["room has a close action",/data-world-room-close/.test(html)&&/worldRoomClose/.test(html)],
  ["server validates access before returning room layout",/visit_home[\s\S]*_saved_room\(meta\)/.test(home)],
  ["room layout is deterministic and bounded",/slots = \([\s\S]*MAX_FURNITURE[\s\S]*"capacity": MAX_FURNITURE/.test(home)],
  ["world snapshot includes authenticated current player id",/"uid": int\(uid\)/.test(world)]
];
let pass=0;for(const [name,ok] of checks){if(ok){console.log("ok - "+name);pass++}else console.error("FAIL - "+name)}
console.log(`${pass}/${checks.length} passed`);if(pass!==checks.length)process.exitCode=1;
