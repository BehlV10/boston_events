// Cloudflare Worker "site-health": checks the event sites every few hours, from outside GitHub.
//
// For each site it checks that:
//   1. the homepage answers 200,
//   2. the page contains text only the real site has (so a host's "Site not found" page fails),
//   3. feed.xml's <lastBuildDate> is recent (catches a site that is up but no longer updating).
//
// It alerts only when a site's state changes (ok -> down/stale, or back to ok):
//   - a push notification via ntfy (subscribe to NTFY_TOPIC in the ntfy app),
//   - a row in the Notion "Site Health" database (when the NOTION_TOKEN secret is set).
// The last state per site is kept in KV (binding STATE), so a long outage alerts once, not every run.
//
// GET  /         -> the last stored state of every site, as JSON (read-only)
// POST /run      -> run the checks now (header "x-run-key" must equal the RUN_KEY secret)

const SITES = [
  {
    name: "Wicked Boston Events",
    url: "https://www.wickedbostonevents.com/",
    mustContain: "Wicked Boston Events",
    feed: "https://www.wickedbostonevents.com/feed.xml",
    maxAgeHours: 36, // scraped daily
  },
  {
    name: "NYC Fun Events",
    url: "https://nycfunevents.com/",
    mustContain: "NYC Fun Events",
    feed: "https://nycfunevents.com/feed.xml",
    maxAgeHours: 24, // scraped twice a day
  },
  // Turn on once tightpantscomedy.com's DNS points at Cloudflare Pages (it still points at GitHub).
  // {
  //   name: "Tight Pants Comedy",
  //   url: "https://www.tightpantscomedy.com/",
  //   mustContain: "Tight Pants Comedy",
  //   feed: null,          // no feed: up/content check only
  //   maxAgeHours: null,
  // },
];

const UA = "site-health-monitor/1.0 (+https://www.wickedbostonevents.com)";
const PEEK_BYTES = 128 * 1024; // the title and header are near the top; don't read multi-MB pages

async function peek(resp, limit = PEEK_BYTES) {
  const reader = resp.body.getReader();
  const chunks = [];
  let size = 0;
  while (size < limit) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    size += value.length;
  }
  reader.cancel().catch(() => {});
  const buf = new Uint8Array(size);
  let off = 0;
  for (const c of chunks) { buf.set(c, off); off += c.length; }
  return new TextDecoder().decode(buf.subarray(0, Math.min(size, limit)));
}

async function checkSite(site, now) {
  const out = { site: site.name, checkedAt: now.toISOString(), state: "ok", http: null, lastBuild: null, detail: "" };
  try {
    const r = await fetch(site.url, { headers: { "user-agent": UA }, redirect: "follow", cf: { cacheTtl: 0 } });
    out.http = r.status;
    if (r.status !== 200) {
      out.state = "down";
      out.detail = `Homepage returned HTTP ${r.status}`;
      return out;
    }
    const head = await peek(r);
    if (!head.includes(site.mustContain)) {
      out.state = "down";
      const title = (head.match(/<title>([^<]*)/i) || [])[1] || "no title";
      out.detail = `Homepage is up but missing "${site.mustContain}" (title: ${title.slice(0, 80)})`;
      return out;
    }
  } catch (e) {
    out.state = "down";
    out.detail = `Homepage fetch failed: ${String(e).slice(0, 150)}`;
    return out;
  }
  if (site.feed && site.maxAgeHours) {
    try {
      const f = await fetch(site.feed, { headers: { "user-agent": UA }, cf: { cacheTtl: 0 } });
      const xml = await peek(f, 16 * 1024);
      const m = xml.match(/<lastBuildDate>([^<]+)<\/lastBuildDate>/);
      if (!m) {
        out.state = "stale";
        out.detail = `feed.xml has no lastBuildDate (HTTP ${f.status})`;
        return out;
      }
      const built = new Date(m[1]);
      out.lastBuild = built.toISOString();
      const ageH = (now - built) / 36e5;
      if (ageH > site.maxAgeHours) {
        out.state = "stale";
        out.detail = `Site is up but last rebuilt ${ageH.toFixed(0)}h ago (limit ${site.maxAgeHours}h); scrapes may have stopped`;
      }
    } catch (e) {
      out.state = "stale";
      out.detail = `feed.xml fetch failed: ${String(e).slice(0, 150)}`;
    }
  }
  return out;
}

async function notifyPush(env, r, previous) {
  if (!env.NTFY_TOPIC) return;
  const recovered = r.state === "ok";
  const title = recovered ? `${r.site} is back` : `${r.site} is ${r.state.toUpperCase()}`;
  const body = recovered ? `Was ${previous}. Checked ${r.checkedAt}.` : r.detail;
  await fetch(`https://ntfy.sh/${env.NTFY_TOPIC}`, {
    method: "POST",
    headers: {
      Title: title,
      Priority: recovered ? "default" : r.state === "down" ? "urgent" : "high",
      Tags: recovered ? "white_check_mark" : r.state === "down" ? "rotating_light" : "hourglass",
      Click: SITES.find((s) => s.name === r.site)?.url || "",
    },
    body,
  });
}

async function logNotion(env, r, previous) {
  if (!env.NOTION_TOKEN || !env.NOTION_HEALTH_DB) return;
  const state = r.state === "ok" ? "Recovered" : r.state === "down" ? "Down" : "Stale";
  const props = {
    Event: { title: [{ text: { content: `${r.site}: ${state.toLowerCase()}${r.state === "ok" ? ` (was ${previous})` : ""}` } }] },
    Site: { select: { name: r.site } },
    State: { select: { name: state } },
    "Checked at": { date: { start: r.checkedAt } },
    Detail: { rich_text: r.detail ? [{ text: { content: r.detail.slice(0, 1900) } }] : [] },
  };
  if (r.http != null) props["HTTP status"] = { number: r.http };
  if (r.lastBuild) props["Last build"] = { date: { start: r.lastBuild } };
  const resp = await fetch("https://api.notion.com/v1/pages", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.NOTION_TOKEN}`,
      "Notion-Version": "2022-06-28",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ parent: { database_id: env.NOTION_HEALTH_DB }, properties: props }),
  });
  if (!resp.ok) console.log("Notion log failed", resp.status, (await resp.text()).slice(0, 300));
}

async function runChecks(env) {
  const now = new Date();
  const results = await Promise.all(SITES.map((s) => checkSite(s, now)));
  for (const r of results) {
    const key = `state:${r.site}`;
    const prev = JSON.parse((await env.STATE.get(key)) || "null");
    const previous = prev ? prev.state : "ok"; // first run: only alert if something is wrong
    if (r.state !== previous) {
      await Promise.allSettled([notifyPush(env, r, previous), logNotion(env, r, previous)]);
    }
    // KV writes are limited on the free plan: only write when something changed, or twice a day.
    const changed = !prev || prev.state !== r.state || prev.detail !== r.detail;
    const old = prev && now - new Date(prev.checkedAt) > 12 * 36e5;
    if (changed || old) await env.STATE.put(key, JSON.stringify(r));
  }
  return results;
}

export default {
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(runChecks(env));
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "POST" && url.pathname === "/run") {
      if (!env.RUN_KEY || request.headers.get("x-run-key") !== env.RUN_KEY) {
        return new Response("forbidden", { status: 403 });
      }
      return Response.json(await runChecks(env));
    }
    if (request.method === "GET" && url.pathname === "/") {
      const states = await Promise.all(SITES.map(async (s) => JSON.parse((await env.STATE.get(`state:${s.name}`)) || "null")));
      return Response.json({ sites: states.filter(Boolean) });
    }
    return new Response("not found", { status: 404 });
  },
};
