# Hosting & Failover Runbook (Cloudflare Pages ↔ GitHub Pages)

## Current Setup
- **Primary host:** **Cloudflare Pages** (project `wicked-boston-events`), deployed automatically by `.github/workflows/scrape.yml` on every scheduled scrape and `main` push.
- **Warm standby:** **GitHub Pages** (`BehlV10/boston_events`, `CNAME` = `www.wickedbostonevents.com`) is also updated on every `scrape.yml` run via `actions/deploy-pages@v4`.
- **What fails a run:** only the Cloudflare publish (retried once). The GitHub Pages copy updates even when Cloudflare fails, but a slow or failed Pages deploy doesn't fail the run. Before failing over, check that the latest run's `deploy` job succeeded.
- **Why Cloudflare Pages is primary:** It serves the 301 SEO redirects in `_redirects` (e.g., `/boston-edm/` → `/edm/`, `/kids-family-events-boston/` → `/kids-family/`) and insulates the site if GitHub ever restricts or privatizes the repo/account.

---

## Failing Over to GitHub Pages (if Cloudflare Pages has an outage)

Because `scrape.yml` already keeps GitHub Pages updated, failing over is just a DNS switch:

1. **In your DNS provider (Cloudflare DNS):**
   - Point `www` (`CNAME`) to `behlv10.github.io` (set proxy status to **DNS only** first so GitHub can provision/verify TLS; you can re-enable orange-cloud proxy after HTTPS is active).
   - Point apex `wickedbostonevents.com` (`A` records) to GitHub Pages IPs:
     - `185.199.108.153`
     - `185.199.109.153`
     - `185.199.110.153`
     - `185.199.111.153`
2. **In GitHub repo Settings → Pages:**
   - Confirm Custom domain is `www.wickedbostonevents.com` (matches `CNAME` file).
   - Once DNS resolves, check **Enforce HTTPS**.
3. **Redirects note (`_redirects`):**
   - GitHub Pages **does not execute `_redirects`**.
   - For a short outage, this is fine. If staying on GitHub Pages long-term, mirror the rules in `_redirects` as Cloudflare **Redirect Rules** (Bulk/Single Redirects on the DNS zone) so old `/boston-*` URLs keep 301-redirecting instead of 404ing.

---

## Returning to Cloudflare Pages
1. In Cloudflare Pages → `wicked-boston-events` → Custom domains, ensure `www.wickedbostonevents.com` (and apex if configured) is active and DNS points back to `wicked-boston-events.pages.dev`.
2. Trigger a deploy if needed:
   ```bash
   gh workflow run scrape.yml
   ```
