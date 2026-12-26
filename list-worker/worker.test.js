import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import test from "node:test";
import worker, { idOf, listName, randomId } from "./worker.js";

// D1's prepare/bind/first/run/batch on top of Node's own SQLite, so the real SQL runs.
function fakeD1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("./schema.sql", import.meta.url), "utf8"));
  const prepare = sql => ({ bind: (...args) => {
    const st = db.prepare(sql);
    return { first: async () => st.get(...args) ?? null, run: async () => ({ meta: { changes: Number(st.run(...args).changes) } }) };
  } });
  return { db, prepare, batch: async list => { for (const s of list) await s.run(); } };
}
const NOW = 1798000000, SITE = "https://www.wickedbostonevents.com", STAGING = "https://staging.wicked-boston-events.pages.dev";
const BAR = { n: "The The Burren", ll: "40.67370,-73.99140", t: NOW }, AREA = { n: "Davis Square", t: NOW };
const STAR = "ev_0123456789ab", ROW = ["Big Show", 1798100000, "The Burren", "https://example.com/x", 0];
async function ask(env, body, { origin = SITE, headers = {}, now = NOW } = {}) {
  const r = await worker.fetch(new Request("https://www.wickedbostonevents.com/api/list", { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body),
    headers: { Origin: origin, "User-Agent": "Mozilla/5.0 (iPhone)", "CF-Connecting-IP": "203.0.113.9", ...headers } }), env, null, now);
  return { status: r.status, cookies: r.headers.getSetCookie(), cors: r.headers.get("Access-Control-Allow-Origin"), ...(await r.json()) };
}
const make = (env, set = { p: { "v:the-burren": BAR, "a:davis-square": AREA }, s: { [STAR]: ROW } }) => ask(env, { do: "create", set });

test("a list is made, opened with its key, and changed by two devices without losing either change", async () => {
  const env = { DB: fakeD1() }, a = await make(env);
  assert.match(a.key, /^[0-9A-Za-z]{16}$/);
  assert.deepEqual(Object.keys(a.list.p), ["v:the-burren", "a:davis-square"]);
  await Promise.all([ask(env, { do: "save", key: a.key, set: { p: { "a:harlem": { n: "Harlem", t: 1 } } } }),
    ask(env, { do: "save", key: a.key, set: { p: { "a:astoria": { n: "Astoria", t: 1 } } }, del: { p: ["a:davis-square"] } })]);
  const now = await ask(env, { do: "save", key: a.key });
  assert.deepEqual(Object.keys(now.list.p).sort(), ["a:astoria", "a:harlem", "v:the-burren"]);
  assert.deepEqual(now.list.s, { [STAR]: ROW });
});

test("the key and the visitor are not in the database", async () => {
  const env = { DB: fakeD1() }, a = await make(env), all = JSON.stringify(env.DB.db.prepare("SELECT * FROM lists").all());
  assert.ok(!all.includes(a.key) && !all.includes("203.0.113.9"));
  assert.ok(all.includes(await idOf(a.key)));
});

test("the view-only link shows followed places and can't change anything", async () => {
  const env = { DB: fakeD1() }, a = await make(env, { p: { "v:the-burren": BAR }, h: { "v:bad-bar": BAR }, s: { [STAR]: ROW } });
  const v = await ask(env, { do: "view", id: a.view });
  assert.deepEqual(v.places, ["v:the-burren"]);
  assert.ok(!JSON.stringify(v).includes("Show") && !JSON.stringify(v).includes("bad-bar") && !JSON.stringify(v).includes(a.key));
  for (const key of [a.view, a.view + "0000"]) assert.ok((await ask(env, { do: "save", key, del: { p: ["v:the-burren"] } })).status >= 400);
  assert.equal((await ask(env, { do: "view", id: a.key })).status, 404);
  assert.equal((await ask(env, { do: "view", id: "x".repeat(12) })).status, 404);
});

test("the cookie brings a list back, only on the live site", async () => {
  const env = { DB: fakeD1() }, a = await make(env);
  assert.match(a.cookies[0], new RegExp(`^boston_list=${a.key}; Path=/api/list; Max-Age=34560000; Secure; HttpOnly; SameSite=Strict$`));
  assert.ok(!a.cookies[1].includes(a.key));
  const back = await ask(env, { do: "mine" }, { headers: { Cookie: `x=1; boston_list=${a.key}` } });
  assert.deepEqual([back.key, Object.keys(back.list.p).length], [a.key, 2]);
  assert.equal((await ask(env, { do: "mine" })).key, undefined);
  const staging = await ask(env, { do: "save", key: a.key }, { origin: STAGING });
  assert.deepEqual([staging.status, staging.cookies, staging.cors], [200, [], STAGING]);
  assert.equal((await ask(env, { do: "mine" }, { origin: STAGING, headers: { Cookie: `boston_list=${a.key}` } })).key, undefined);
});

test("deleting empties the list, and its other devices are told", async () => {
  const env = { DB: fakeD1() }, a = await make(env), gone = await ask(env, { do: "delete", key: a.key });
  assert.match(gone.cookies[0], /^boston_list=; .*Max-Age=0/);
  assert.equal(env.DB.db.prepare("SELECT data FROM lists").get().data, "");
  assert.equal((await ask(env, { do: "save", key: a.key, set: { p: { "a:harlem": AREA } } })).status, 410);
  assert.equal((await ask(env, { do: "view", id: a.view })).status, 404);
  assert.equal((await ask(env, { do: "save", key: randomId(16) })).status, 404);
});

test("looking at a list sets no cookie, and keeping it in one browser empties ours", async () => {
  const env = { DB: fakeD1() }, a = await make(env), look = await ask(env, { do: "open", key: a.key });
  assert.deepEqual([look.view, look.cookies, Object.keys(look.list.p).length], [a.view, [], 2]);
  await ask(env, { do: "delete", key: a.key, keep: true });
  assert.ok(!JSON.stringify(env.DB.db.prepare("SELECT * FROM lists").all()).includes("Bell"));
  const other = await ask(env, { do: "save", key: a.key });
  assert.deepEqual([other.status, other.kept], [410, true]);
  assert.equal((await ask(env, { do: "open", key: a.key })).status, 410);
  assert.equal((await ask(env, { do: "open", key: "nope" })).status, 404);
});

test("only the expected fields are kept", async () => {
  const env = { DB: fakeD1() };
  const a = await make(env, { p: { "v:the-burren": { ...BAR, n: "x".repeat(500), ll: "<b>", extra: 1 }, "v:../x": BAR, "z:nope": BAR, "__proto__x": BAR },
    h: { "a:davis-square": AREA, "v:the-burren": BAR, "v:bad-bar": BAR }, s: { [STAR]: ["T", 1798100000, 5, "javascript:alert(1)", 9, "more"], "ev_ba9876543210": ["Old", 1796000000, "", "", 0], bad: ROW } });
  assert.deepEqual(a.list.p, {});   // hidden last, so it isn't followed too
  assert.deepEqual(Object.keys(a.list.h), ["v:the-burren", "v:bad-bar"]);
  assert.deepEqual(a.list.s, { [STAR]: ["T", 1798100000, "", "", 1] });
});

test("starred events go a day after they start", async () => {
  const env = { DB: fakeD1() }, a = await make(env);
  assert.deepEqual((await ask(env, { do: "save", key: a.key }, { now: 1798100000 + 86401 })).list.s, {});
});

test("opening a list keeps it, and a year without that deletes it", async () => {
  const env = { DB: fakeD1() }, real = Math.floor(Date.now() / 1000), old = await ask(env, { do: "create", set: { p: { "a:davis-square": AREA } } }, { now: real - 370 * 86400 });
  const used = await ask(env, { do: "create", set: { p: { "a:harlem": AREA } } }, { now: real - 370 * 86400 });
  await ask(env, { do: "save", key: used.key }, { now: real - 300 * 86400 });
  await worker.scheduled({}, env);
  assert.equal((await ask(env, { do: "save", key: old.key })).status, 404);
  assert.equal((await ask(env, { do: "save", key: used.key })).status, 200);
});

test("other sites, bots, bad requests, bursts and huge lists are refused", async () => {
  const env = { DB: fakeD1() }, set = { p: { "a:davis-square": AREA } };
  assert.equal((await ask(env, { do: "create", set }, { origin: "https://evil.example" })).status, 403);
  assert.equal((await ask(env, { do: "create", set }, { headers: { "User-Agent": "Googlebot" } })).status, 403);
  for (const body of ["{", "[]", "null", { do: "create" }, { do: "create", set: { p: [] } }, { do: "save" }, { do: "save", key: {} }, { do: "x" }]) assert.equal((await ask(env, body)).status, 400);
  const many = Object.fromEntries(Array.from({ length: 301 }, (_, i) => [`v:bar-${i}`, BAR]));
  assert.equal((await make(env, { p: many })).status, 413);
  assert.equal((await ask({ ...env, NEW_RATE: { limit: async () => ({ success: false }) } }, { do: "create", set })).status, 429);
  assert.equal((await ask({ DB: { prepare() { throw new Error("quota"); } } }, { do: "create", set })).status, 503);
  env.DB.db.prepare("INSERT INTO made VALUES (?, 5000)").run(Math.floor(NOW / 86400));
  assert.equal((await ask(env, { do: "create", set })).status, 429);
  assert.equal(env.DB.db.prepare("SELECT COUNT(*) AS n FROM lists").get().n, 0);
});

test("groups, and only some of what's on at a venue", async () => {
  const env = { DB: fakeD1() }, set = { p: { "g:mew-york-city": { n: "Mew York City", t: 1, o: ["games"] }, "v:the-hugh": { n: "The Hugh", t: 1, o: ["games", "=board game", "<b>", 7] }, "v:bell-house": { ...BAR, o: [] } }, h: { "g:mew-york-city": BAR } };
  const a = await make(env, set);
  assert.deepEqual(Object.keys(a.list.p), ["g:mew-york-city", "v:the-hugh", "v:bell-house"]);
  assert.deepEqual(Object.values(a.list.p).map(r => r.o), [undefined, ["games", "=board game"], undefined]);
  assert.deepEqual((await ask(env, { do: "view", id: a.view })).only, { "v:the-hugh": ["games", "=board game"] });
  const b = await ask(env, { do: "save", key: a.key, set: { p: { "v:the-hugh": { n: "The Hugh", t: 1 } } } });
  assert.equal(b.list.p["v:the-hugh"].o, undefined);
});

test("a list's name shows on the view-only link, and lists without one are as they were", async () => {
  const env = { DB: fakeD1() }, a = await make(env), row = () => env.DB.db.prepare("SELECT data FROM lists").get().data, before = row();
  assert.deepEqual([a.name, a.list.n, (await ask(env, { do: "view", id: a.view })).name], ["", undefined, undefined]);
  assert.deepEqual(Object.keys(JSON.parse(before)), ["p", "h", "s"]);
  const b = await ask(env, { do: "save", key: a.key, name: "  Weekend\n comedy " });
  assert.deepEqual([b.name, b.list.n], ["Weekend comedy", undefined]);
  const v = await ask(env, { do: "view", id: a.view });
  assert.deepEqual([v.name, v.places], ["Weekend comedy", ["v:the-burren", "a:davis-square"]]);
  // A page from before names, on another device, changes the list and doesn't mention the name
  await ask(env, { do: "save", key: a.key, set: { p: { "a:harlem": { n: "Harlem", t: 1 } } } });
  assert.equal((await ask(env, { do: "view", id: a.view })).name, "Weekend comedy");
  assert.equal((await ask(env, { do: "open", key: a.key })).name, "Weekend comedy");
  assert.equal((await ask(env, { do: "mine" }, { headers: { Cookie: `boston_list=${a.key}` } })).name, "Weekend comedy");
  for (const name of [5, null, {}, "Free tickets at evil.com"]) assert.equal((await ask(env, { do: "save", key: a.key, name })).name, "Weekend comedy");
  await ask(env, { do: "save", key: a.key, name: "", del: { p: ["a:harlem"] } });
  assert.equal(row(), before);
  assert.equal((await ask(env, { do: "create", set: { p: { "a:davis-square": AREA } }, name: "Mine" })).name, "Mine");
  assert.equal((await ask(env, { do: "create", name: "Only a name" })).status, 400);
});

test("a name is one short line of plain characters with no web address", () => {
  assert.equal(listName("x".repeat(500)).length, 60);
  assert.equal([...listName("\u{1f389}".repeat(80))].length, 60);
  assert.equal(listName("a\u202egnp.exe\u200b\u0000 \u2066b"), "agnp.exe b");
  assert.equal(listName("Z\u0301\u0302\u0303\u0304\u0305\u0306\u0307!"), "Z\u0301\u0302\u0303\u0304!");
  assert.equal(listName(" \u200b\u2800\u3164 \u200d "), "");
  for (const ok of ["Sam\u2019s picks <b>& more</b>", "J.Cole, B.B. King, St.Patrick", "Dr. Dog 8 p.m.", "Caf\u00e9 \u65e5\u672c\u8a9e \u0648\u0633\u0637", "\u{1f468}\u200d\u{1f469}\u200d\u{1f467} days", "24/7 and/or"]) assert.equal(listName(ok), ok);
  for (const bad of ["evil.com", "see https://x", "WWW.Evil.example", "go to bit.ly/abc", "a.b.zip/x", "me@mail.org", "evil\uff0ecom", "e\u200bvil.c\u200bom"]) assert.equal(listName(bad), null, bad);
});

test("a genre is kept like a place, shows on the view-only link, and can't be hidden", async () => {
  const env = { DB: fakeD1() }, JAZZ = { n: "Jazz & blues", t: NOW }, a = await make(env, { p: { "v:the-burren": BAR, "m:jazz": JAZZ, "m:../x": JAZZ }, h: { "m:edm": JAZZ } });
  assert.deepEqual(Object.keys(a.list.p).sort(), ["m:jazz", "v:the-burren"]);
  assert.deepEqual(a.list.h, {});
  const every = await ask(env, { do: "save", key: a.key, set: { p: { "m:jazz": { ...JAZZ, o: ["all", "comedy"] }, "m:edm": { ...JAZZ, o: ["comedy"] } } } });
  assert.deepEqual([every.list.p["m:jazz"].o, every.list.p["m:edm"].o], [["all"], undefined]);
  await ask(env, { do: "save", key: a.key, del: { p: ["m:edm"] } });
  assert.deepEqual((await ask(env, { do: "view", id: a.view })).places.sort(), ["m:jazz", "v:the-burren"]);
});
