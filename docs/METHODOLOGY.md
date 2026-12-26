# Overhang methodology (v1, December 2026)

Overhang rates **issuer risk**: the risk that comes from a token's own issuer, meaning its team, treasury, insiders and related companies. A rating does not predict price. Every token follows the same four signals and the same thresholds.

The live version of this page is at https://overhangrisk.com/method. Changes are dated there and in this file.

## The four signals

| Signal | What it measures |
|---|---|
| Loans backed by the token | Debt the issuer, its treasury or a related company takes using the token as collateral. A falling price can force sales or liquidations. |
| Treasury and team wallets | Large transfers, sales or exchange deposits from wallets linked to the team, treasury or insiders, and how much of the token they can sell at will. |
| Unlocks and vesting | Scheduled releases to team and investors, measured against circulating supply. |
| Stablecoin and buybacks | For issuers with their own stablecoin: peg and supply. For tokens with a buyback: whether buybacks keep up with new supply. |

## Thresholds

A signal takes the highest level whose condition is met. "Circulating" means circulating supply on the rating date.

| Signal | HIGH | MEDIUM | LOW |
|---|---|---|---|
| Loans backed by the token | Issuer or a related company has a loan that was eligible for liquidation, or had to be rescued, in the last 30 days | A loan exists and is well collateralized | None found in public sources |
| Treasury and team wallets | Confirmed selling by the issuer or insiders in the last 30 days, such as treasury assets sold at a loss | Large exchange deposits or transfers with a stated non-sale reason, or large liquid holdings with no lock | No notable moves in 30 days |
| Unlocks and vesting | Unlock in the next 30 days of 5% of circulating or more | Unlock in the next 30 days of 1% to 5% of circulating, or recurring monthly unlocks | Under 1%, or no unlocks scheduled in the next 12 months |
| Stablecoin and buybacks | Stablecoin off peg by more than 2% now, or supply down more than 25% in 30 days | Depeg above 2% in the last 30 days that has recovered, supply down 10% to 25%, or buybacks down more than 30% month on month | Peg and supply stable; buybacks steady or growing; or not applicable |

## The overall rating

Overall is HIGH if any signal is HIGH. Otherwise all four signals must be measured, and overall takes the worst of them. If any signal can't be measured yet, the board shows **Not enough data**. A hand-checked card always measures all four.

## Rules every rating follows

- **Sources on every figure.** Each card and token page lists where its numbers come from: onchain data, protocol dashboards, filings and reporting. Claims made by a team are labelled as the team's statement.
- **Estimates are marked.** Any figure we calculate, like an unlock's dollar value, is marked as an estimate with the price used.
- **Public corrections.** If a card is wrong, the corrected version is posted publicly and the change is noted.

## Where this lives in the code

| Part | File |
|---|---|
| Signal rules and thresholds | `overhang/signals/rules.py` |
| Tunable settings (for example what counts as "large" holdings) | `config.yaml` |
| Data sources (Solana, EVM, market data, unlock schedules) | `overhang/sources/` |
| Per-token inputs, each with its source | `tokens/*.yaml` |
| Daily cards, board and alerts | `overhang/pipeline.py`, `overhang/alerts.py` |
| Hourly onchain watch (team wallets, vesting pools) | `overhang/watch.py` |
| Website and public API | `site/worker.js` |

## Open data

The same data is published for anyone to reuse, free, with no key:

- https://overhangrisk.com/api/ratings.csv
- https://overhangrisk.com/api/unlocks.csv
- JSON endpoints and field notes: https://overhangrisk.com/data

Data license: CC BY 4.0. Code license: MIT.
