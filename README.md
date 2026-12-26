# Overhang

Open issuer risk ratings for crypto tokens. Overhang tracks what the people behind a token can do to its holders in the next 30 days: upcoming unlocks, team and treasury wallet activity, loans backed by the token, and stablecoin or buyback health.

Live site: [overhangrisk.com](https://overhangrisk.com) · Method: [overhangrisk.com/method](https://overhangrisk.com/method)

The pipeline only produces files for review. It does not post anything by itself.

## What runs and when

| When (UTC) | What |
| --- | --- |
| Daily, 11:00 | Token cards for every file in `tokens/` |
| Hourly | Watcher for exchange deposits, large team wallet moves and loans nearing liquidation |
| Mondays, 10:00 | Weekly Unlock Watch |

Each run writes, per token: `TOKEN.png` (1080x1350 card), `TOKEN_post.txt` (draft post), `TOKEN.json` (every number with its source) and a `review.md` listing what needs a human look.

Example GitHub Actions workflows are in `examples/workflows`.

## Data sources (all free)

| Data | Source | Key |
| --- | --- | --- |
| Price | DefiLlama (open API) | none |
| Circulating supply | CoinGecko (Demo) | optional, `COINGECKO_DEMO_KEY` |
| Stablecoin price and supply | DefiLlama stablecoins (open API) | none |
| Solana wallets | Helius (Free plan) | `HELIUS_API_KEY` |
| EVM wallets | Etherscan API V2 (Free plan) | `ETHERSCAN_API_KEY` |
| Loans (Aave v3) | Direct contract reads via Etherscan | same as Etherscan |
| Unlock schedules | Entered by hand in each `tokens/*.yaml`, with a source | none |

Keys live in repository secrets, never in the code.

## Rules

- No invented data. If something is missing, the signal is UNKNOWN and goes to `review.md`.
- Estimates are always marked with "~" and "(est.)".
- Every number keeps its source.
- A wallet only counts as a team wallet if it is listed in the token YAML with an attribution source.

## The four signals

A token's rating is the worst of the four.

- **Loans backed by the token:** HIGH if a loan by the issuer or a related company became eligible for liquidation or was redeemed in the last 30 days; MEDIUM if one exists and is healthy; LOW if none found.
- **Treasury and team wallets:** HIGH only with a confirmed sale in 30 days; MEDIUM with a large exchange deposit, a large transfer, a large outflow from team wallets, or a large unlocked balance; LOW with no relevant movement. An exchange deposit alone is never HIGH.
- **Unlocks and vesting:** HIGH with 5% or more of circulating supply unlocking in 30 days; MEDIUM between 1% and 5%, or recurring monthly vesting; LOW below 1% or nothing in 12 months.
- **Stablecoin and buybacks:** HIGH if the stablecoin is more than 2% off peg or supply falls more than 25% in 30 days; MEDIUM with a recent, recovered depeg, supply down 10% to 25%, or buybacks down more than 30% month on month; LOW if stable or not applicable.

What counts as "large" is set in `config.yaml`.

## Adding a token (`tokens/xxx.yaml`)

- `token_address`, `decimals`, `coingecko_id`: copy from an official source and note it in a comment.
- `team_wallets` / `treasury_wallets`: addresses attributed to the team by the project, Arkham or reporting, always with `attribution_source`.
- `exchange_addresses`: known exchange deposit addresses, used to detect deposits.
- `unlock_events` (cliffs) and `linear_vesting`: copied from the official schedule, with `source`.
- `manual_events`: facts the pipeline cannot detect on its own, always with a source.
- `lead`: the card's opening sentence, written by hand.

Corrections and new wallet labels are welcome by pull request, with an onchain link as evidence.

## History

`data/overhang.db` stores a daily snapshot (price, circulating supply, team balances, stablecoin supply). Signals that compare 30 days stay UNKNOWN until there is enough history.

## Run locally

```
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env   # fill in the keys
set -a; source .env; set +a
python -m overhang run --tokens TRUMP,PUMP
python -m overhang unlock-watch --week 2026-12-07
python -m pytest -q
```

## License

Code: MIT (see `LICENSE`). Ratings, unlock calendars and wallet labels: CC BY 4.0.

Not financial advice.
