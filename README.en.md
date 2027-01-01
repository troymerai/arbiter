# ARBITER

ARBITER takes an investment strategy written in plain Korean and has several LLM agents try to break it. It then writes a verdict report: pass, hold or reject. It is a graduation project.

[한국어](README.md)

- Code computes every number and decides every verdict. Agents look for weaknesses and explain the result.
- The first critic writes its objections before anyone shows it the backtest, so it cannot fit its story to the outcome.
- Prices from 2026 are sealed. They are opened once per strategy version, at the final verdict.
- Rejected strategies stay in an append-only ledger.

This is not investment advice. Past results do not guarantee future returns.

## How a strategy is checked

1. **Design.** An agent picks extra checks from a fixed list.
2. **Blind rebuttal.** A critic lists weaknesses without seeing results.
3. **Backtest.** The engine runs 2022 to 2025 on Korean stocks, with costs, trading halts, daily price limits and delisted companies.
4. **Informed rebuttal.** A critic tests each objection against the results and may ask for more checks, twice at most.
5. **Verdict.** Eight gates decide the outcome, and an agent writes the report. Numbers are filled in by code from result IDs.

## First results (drafts)

Fourteen strategies, 2022 to 2025, after costs. Stocks come from the 300 largest Korean companies and the benchmark returned 5.3% a year. Only the sector ETF strategy has a different benchmark, 12.1% a year. Nothing has passed yet. The sealed 2026 data has not been opened, so these verdicts are not final.

| Strategy | Return per year | Versus benchmark | Verdict | Why |
|---|---|---|---|---|
| Growing earnings | 16.5% | +11.2 pp | Hold | 89.9% chance it is not luck; the gap shrinks to 2.7 pp without its top five stocks |
| 12-1 momentum | 12.7% | +7.3 pp | Hold | 65.1% chance it is not luck; loses to the benchmark without its top five stocks |
| Low price-to-book | 12.5% | +7.2 pp | Hold | 85.7% chance it is not luck; hits thinly traded stocks at 1 billion won |
| 20/60-day moving average | 7.1% | +1.8 pp | Reject | Only 3 of 10 nearby settings beat the benchmark |
| Sector ETF momentum | 13.6% | +1.5 pp | Hold | Only 62 trades, and the rule was tuned on past results |
| 250-day high breakout | 6.8% | +1.5 pp | Reject | Loses to the benchmark if costs double |
| Market breadth reversal | 5.9% | +0.6 pp | Reject | Loses to the benchmark if costs double |
| Low volatility | 5.9% | +0.6 pp | Hold | 71.0% chance it is not luck; one good year carries the result |
| Operating profit to assets | 2.6% | -2.7 pp | Hold | Only 94 trades; below 100 it is neither passed nor rejected |
| Oversold investor flow in strong sectors | -0.5% | -5.9 pp | Reject | Beats only 27.5% of 40 random picks |
| Reversal in fearful markets | -2.7% | -8.0 pp | Reject | Beats the benchmark only in falling months |
| Investor flow oscillator | -10.8% | -16.2 pp | Reject | Turns over 25 times a year and loses even before costs |
| One-week reversal | -14.2% | -19.5 pp | Reject | Turns over 44 times a year, and costs sink it |
| Trading value oscillator | -14.3% | -19.6 pp | Reject | Turns over 27 times a year and loses even before costs |

The agents are measured too. On 12 practice pairs they found all 12 planted flaws and raised no false alarms on the 12 clean versions. The prompts were tuned on these pairs, so this is not a skill estimate. An AI wrote and reviewed all the questions, not a person.

On 60 unseen test pairs the blind critic found 58 of 60 flaws and raised 9 false alarms on the 60 clean versions. Three setups also solved the same pairs three times each.

| Setup | Correct | False alarms out of 60 (three runs) |
|---|---|---|
| One agent sees the results and reviews twice | 95.0% | 6, 4, 6 |
| A critic sees the results, then a judge decides | 94.2% | 7, 5, 7 |
| A critic works blind, then a judge decides (ARBITER's way) | 92.2% | 10, 8, 9 |

All of these gaps could be chance. There is no evidence here that hiding the results, or splitting the work between agents, makes the answers more accurate. ARBITER still hides them so the record can show that no objection was made up after seeing the outcome.

## What it does

- **Plain-language input.** An agent turns a sentence into a rule and shows it to the member, who must confirm it. It asks one follow-up question at most. If a condition cannot be computed, it says so and does not swap in something similar.
- **Reports on the web.** Verdict, gates, yearly results and objections. Members see only their own reports.
- **Honest trial counts.** Code groups similar rules into families by the shape of the signal, so renaming a rule does not reset its count.
- **Paper portfolio.** Shows what holding the passed strategies would have looked like, with a review every quarter. For now it replays 2025.
- **Explorer.** An agent proposes its own rules and screens them on 2020 to 2021 only. Everything it looked at counts as a trial. On its first run it tried 12 rules: 10 failed on 2020 to 2021, the other 2 failed on 2022 to 2025, and none became a candidate.
- **Point-in-time fundamentals.** Values come from the original DART filings and are used only from the day after each filing. Later corrections never reach the past.
- **Foreign and institutional flows.** Daily net buying per stock becomes buying streaks and a supply oscillator. The data arrives after the close, so signals trade at the next open. Raw values are never published.

## Layout

| Folder | What it holds |
|---|---|
| `contracts` | JSON schemas and examples shared by Python and Java |
| `config` | Gates, data periods, costs and model settings |
| `worker` | Data collector, backtest engine, agents and job runner (Python 3.13, LangGraph) |
| `web` | Invite-only sign-in, strategy input, reports, ledger and paper portfolio (Java 25, Spring Boot 4.2) |
| `quality` | Question sets that measure whether the agents find planted flaws |
| `ops` | Scripts for the database, web app, tracing, daily collection, backup and the server files |
| `docs` | Decision log, problem log and deployment guide (Korean) |

Prices, models and reports live outside the repository. Setup and commands are in the [Korean README](README.md).

Data: Financial Services Commission via data.go.kr, Bank of Korea ECOS, Financial Supervisory Service OpenDART, Korea Investment & Securities Open API.
