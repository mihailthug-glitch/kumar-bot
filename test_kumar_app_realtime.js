// Stage 8.2: клиентская логика Kumar World в Node.
// Исполняется РЕАЛЬНЫЙ код из kumar_app.html (блок WebSocket-клиента и viewWorld).
// Не проверяет: Telegram, браузерный DOM, настоящий WebSocket. Транспорт и часы подменены.
// Запуск: node test_kumar_app_realtime.js
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const html = fs.readFileSync(path.join(__dirname, "kumar_app.html"), "utf8");
const from = html.indexOf("const RT={");
const to = html.indexOf("async function worldAct(");
assert(from > 0 && to > from, "не нашли блок Kumar World в kumar_app.html");
const code = html.slice(from, to);

// ---- поддельные часы ----
function makeClock() {
  let now = 0, id = 1; const timers = new Map();
  return {
    setTimeout(fn, ms) { const t = id++; timers.set(t, { at: now + ms, fn }); return t; },
    clearTimeout(t) { timers.delete(t); },
    setInterval(fn, ms) { const t = id++; timers.set(t, { at: now + ms, fn, ms, every: true }); return t; },
    clearInterval(t) { timers.delete(t); },
    advance(ms) {
      const end = now + ms;
      for (;;) {
        let next = null;
        for (const [k, t] of timers) if (t.at <= end && (!next || t.at < timers.get(next).at)) next = k;
        if (next === null) break;
        const t = timers.get(next); now = t.at;
        if (t.every) t.at += t.ms; else timers.delete(next);
        t.fn();
      }
      now = end;
    },
    pending: () => timers.size,
  };
}

// ---- поддельный WebSocket: тест сам решает, что пришло и когда ----
function makeSocketClass(registry) {
  return class FakeSocket {
    constructor(url) { this.url = url; this.readyState = 0; this.sent = []; this.closeCalls = 0; registry.push(this); }
    send(d) { this.sent.push(d); }
    close() { this.closeCalls++; if (this.readyState !== 3) { this.readyState = 3; this.onclose && this.onclose(); } }
    // сервер-сценарий
    open() { this.readyState = 1; this.onopen && this.onopen(); }
    recv(obj) { this.onmessage && this.onmessage({ data: typeof obj === "string" ? obj : JSON.stringify(obj) }); }
    drop() { this.readyState = 3; this.onclose && this.onclose(); }
  };
}

function world(extra = {}) {
  return Object.assign({
    me: { avatar: "🧑", place: "park", place_title: "Парк" }, avatars: ["🧑", "🧔"], cooldown: 0,
    places: [{ id: "park", title: "Парк", level: 1, present: 1, here: true, home_price: null }],
    players: [{ uid: 2, name: "Вася", avatar: "🧔", place: "park", place_title: "Парк" }],
    feed: [], inventory: [], shop: [{ id: "kw_key", title: "🔑 Ключ", price: 300 }], history: [],
    quests: [], events: [], home: null, home_detail: null,
    jobs: { tasks: [{ id: "courier-1-000001", prof: "courier", title: "🚴 Курьер", diff: 1, reward: 200,
      progress: 0, need: 2, place: "park", ready: false, expires_in: 3600, wait_left: 0 }],
      paid_today: 0, daily_cap: 5000 },
  }, extra);
}

function build() {
  const clock = makeClock();
  const sockets = [];
  const log = { renders: 0, refreshes: 0, toasts: [] };
  const elements = { "world-conn": { innerHTML: "" } };
  const sandbox = {
    S: { tab: "world", sub: {}, me: { id: 1, name: "Я", balance: 1000, is_admin: false }, data: { world: world() } },
    tg: { initData: "signed-init-data" },
    location: { protocol: "https:", host: "example.test" },
    WebSocket: makeSocketClass(sockets),
    setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout,
    setInterval: clock.setInterval, clearInterval: clock.clearInterval,
    toast: (m) => log.toasts.push(m),
    render: () => { log.renders++; },
    worldRefresh: () => { log.refreshes++; },
    document: { getElementById: (id) => elements[id] || null },
    esc: (s) => String(s), fmt: (n) => String(n), rid: () => "tx",
    window: {},
    KumarCity: { setActors: () => {} },
    console,
  };
  const names = Object.keys(sandbox).join(",");
  // eslint-disable-next-line no-new-func
  const api = new Function(...Object.keys(sandbox), code +
    "\nreturn { RT, rtConnect, rtDisconnect, rtOnMsg, viewWorld, connBannerHtml, rtScheduleRetry };")(...Object.values(sandbox));
  return { api, clock, sockets, log, elements, sandbox };
}

const tests = [];
const t = (name, fn) => tests.push({ name, fn });

t("подключение идёт на /ws с подписанным initData, статус «connecting», без «подключено»", () => {
  const { api, sockets } = build();
  api.rtConnect(false);
  assert.strictEqual(sockets.length, 1);
  assert.match(sockets[0].url, /^wss:\/\/example\.test\/ws\?init=signed-init-data$/);
  assert.strictEqual(api.RT.status, "connecting");
  sockets[0].open();                       // сокет открыт, но сервер ещё не ответил
  assert.strictEqual(api.RT.status, "connecting");
  assert.strictEqual(api.RT.online, false);
});

t("статус «online» только после hello от сервера, затем синхронизация мира", () => {
  const { api, sockets, log, elements } = build();
  api.rtConnect(false); sockets[0].open();
  sockets[0].recv({ t: "hello", uid: 1, x: 500, y: 420, nearby: [] });
  assert.strictEqual(api.RT.status, "online");
  assert.strictEqual(elements["world-conn"].innerHTML, "");   // баннер скрыт
  assert.strictEqual(log.refreshes, 1);                        // состояние мира восстановлено с сервера
});

t("параллельных сокетов не бывает: второй вызов во время подключения ничего не открывает", () => {
  const { api, sockets } = build();
  api.rtConnect(false); api.rtConnect(false); api.rtConnect(true);
  assert.strictEqual(sockets.length, 1);
  sockets[0].open(); sockets[0].recv({ t: "hello", uid: 1, x: 1, y: 1, nearby: [] });
  api.rtConnect(false);
  assert.strictEqual(sockets.length, 1);
});

t("невалидный JSON от сервера закрывает соединение и запускает повтор", () => {
  const { api, sockets } = build();
  api.rtConnect(false); sockets[0].open();
  sockets[0].recv("<html>not json");
  assert.strictEqual(sockets[0].closeCalls >= 1, true);
  assert.strictEqual(api.RT.status, "retrying");
});

t("первое сообщение не hello — соединение отвергается", () => {
  const { api, sockets } = build();
  api.rtConnect(false); sockets[0].open();
  sockets[0].recv({ t: "pos", uid: 2, x: 1, y: 1 });
  assert.strictEqual(api.RT.online, false);
  assert.strictEqual(api.RT.status, "retrying");
});

t("нет hello за 8 секунд — соединение считается неудачным и переподключается", () => {
  const { api, sockets, clock } = build();
  api.rtConnect(false); sockets[0].open();
  clock.advance(8000);
  assert.strictEqual(sockets.length, 1);     // пока только таймаут, новый сокет ещё не открыт
  clock.advance(1000);                        // сработала задержка повтора (1 с)
  assert.strictEqual(sockets.length, 2);
});

t("автоповтор с нарастающей задержкой; после 8 неудач — «потеряно» и кнопка", () => {
  const { api, sockets, clock, elements } = build();
  api.rtConnect(false);
  for (let i = 0; i < 8; i++) {
    sockets[sockets.length - 1].drop();        // каждый сокет сразу падает
    clock.advance(15000);                       // дать сработать любой задержке (макс 15 с)
  }
  assert.strictEqual(api.RT.status, "lost");
  assert.strictEqual(clock.pending(), 0, "после потери автоповтора нет");
  const html = elements["world-conn"].innerHTML;
  assert.match(html, /Соединение с Kumar World потеряно/);
  assert.match(html, /data-world-reconnect="1"/);
  assert.match(html, /Переподключить/);
});

t("ручная кнопка «Переподключить» запускает соединение и сбрасывает счётчик", () => {
  const { api, sockets, clock, elements, log } = build();
  api.rtConnect(false);
  for (let i = 0; i < 8; i++) { sockets[sockets.length - 1].drop(); clock.advance(15000); }
  const before = sockets.length;
  api.rtConnect(true);                         // то же, что диспетчер делает по data-world-reconnect
  assert.strictEqual(sockets.length, before + 1);
  assert.strictEqual(api.RT.status, "connecting");
  sockets[sockets.length - 1].open();
  sockets[sockets.length - 1].recv({ t: "hello", uid: 1, x: 500, y: 420, nearby: [] });
  assert.strictEqual(api.RT.status, "online");
  assert.strictEqual(elements["world-conn"].innerHTML, "");
  assert.strictEqual(api.RT.retry, 0);
  assert.ok(log.refreshes >= 1, "мир синхронизирован после восстановления");
});

t("после восстановления сокет используется заново: события присутствия приходят в состояние", () => {
  const { api, sockets } = build();
  api.rtConnect(false); sockets[0].open();
  sockets[0].recv({ t: "hello", uid: 1, x: 500, y: 420, nearby: [] });
  sockets[0].drop();
  api.rtConnect(true);
  sockets[1].open();
  sockets[1].recv({ t: "hello", uid: 1, x: 500, y: 420, nearby: [{ uid: 2, x: 510, y: 420, dist: 10 }] });
  assert.deepStrictEqual(Object.keys(api.RT.players), ["2"]);
});

t("старый сокет, закрытый позже нового, не трогает текущее состояние", () => {
  const { api, sockets } = build();
  api.rtConnect(false); sockets[0].open();
  sockets[0].recv({ t: "hello", uid: 1, x: 1, y: 1, nearby: [] });
  api.rtConnect(true);                        // уже online — ничего не открывает
  assert.strictEqual(sockets.length, 1);
  sockets[0].drop();                          // соединение оборвалось
  api.rtConnect(true);
  sockets[1].open();
  sockets[1].recv({ t: "hello", uid: 1, x: 1, y: 1, nearby: [] });
  sockets[0].onclose && sockets[0].onclose(); // «опоздавший» onclose старого сокета
  assert.strictEqual(api.RT.status, "online");
  assert.strictEqual(api.RT.ws, sockets[1]);
});

t("выход из Kumar World останавливает соединение и таймеры", () => {
  const { api, sockets, clock } = build();
  api.rtConnect(false); sockets[0].open();
  sockets[0].recv({ t: "hello", uid: 1, x: 1, y: 1, nearby: [] });
  api.rtDisconnect();
  assert.strictEqual(api.RT.status, "idle");
  assert.strictEqual(api.RT.ws, null);
  assert.strictEqual(clock.pending(), 0);
});

t("вкладка «Работа» отдельна: карты нет, задания с кнопкой получения есть", () => {
  const { api, sandbox } = build();
  sandbox.S.sub.world = "work";
  const h = api.viewWorld();
  assert.ok(!h.includes('id="city-map"'), "в работе карты быть не должно");
  assert.match(h, /💼 Работа/);
  assert.match(h, /data-world-claim-job="courier-1-000001"/);
  assert.match(h, /disabled/, "не выполненное задание нельзя забрать");
  assert.match(h, /Дневной лимит профессий: 0 \/ 5000/);
});

t("вкладка «Карта» содержит карту и переключатели вкладок", () => {
  const { api, sandbox } = build();
  sandbox.S.sub.world = "map";
  const h = api.viewWorld();
  assert.ok(h.includes('id="city-map"'));
  assert.match(h, /data-world-sub="map"/);
  assert.match(h, /data-world-sub="work"/);
  assert.ok(!h.includes("data-world-claim-job"), "работа живёт на своей вкладке");
});

t("готовое задание активно, таймер и статус показаны", () => {
  const { api, sandbox } = build();
  sandbox.S.sub.world = "work";
  sandbox.S.data.world.jobs.tasks[0].ready = true;
  sandbox.S.data.world.jobs.tasks[0].progress = 2;
  const h = api.viewWorld();
  assert.match(h, /выполнено, можно забрать/);
  assert.ok(!/data-world-claim-job="courier-1-000001" disabled/.test(h));
  assert.match(h, /осталось 1ч 0м/);
});

let failed = 0;
for (const { name, fn } of tests) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.log("FAIL -", name, "\n     ", e.message.split("\n")[0]); }
}
console.log(`\n${tests.length - failed}/${tests.length} passed`);
process.exit(failed ? 1 : 0);
