# Site: overhangrisk.com

`worker.js` is the full source of the Cloudflare Worker that serves https://overhangrisk.com: the board, token pages, unlock calendar, alerts, the contribution form and the public API.

## What it needs

| Binding | Type | Used for |
|---|---|---|
| `WAITLIST` | Workers KV namespace | Board, alerts and unlock data written by the pipeline; email signups; contribution form submissions |
| `GH_DISPATCH_TOKEN` | Secret (optional) | Lets the Worker's cron start the pipeline workflows on time |
| `GH_REPO` | Variable (optional) | `owner/repo` of the pipeline repository the cron dispatches to |

Without `GH_DISPATCH_TOKEN` and `GH_REPO` the cron does nothing and the site still works.

## Cron

One trigger, `17 * * * *`. Every hour it dispatches `hourly.yml`; at 11:00 UTC also `daily.yml`; on Mondays at 10:00 UTC also `weekly.yml`. GitHub's own scheduler can run hours late on small repositories, so the Worker starts the runs instead.

## Routes

Pages: `/`, `/board`, `/unlocks`, `/alerts`, `/track`, `/method`, `/contribute`, `/contributors`, `/data`, and one page per token (`/pump`, `/wet`, ...).

API (CORS open): `/api/board`, `/api/unlocks`, `/api/alerts`, `/api/ratings.csv`, `/api/unlocks.csv`. Card images: `/card/{symbol}.png`.

## Deploy

Create a Worker, bind the KV namespace as `WAITLIST`, paste `worker.js`, add the cron trigger, and deploy. The pipeline fills the KV keys `board`, `alerts` and `unlocks`.
