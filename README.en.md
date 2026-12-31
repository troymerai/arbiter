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

Five textbook strategies on the 300 largest Korean stocks, 2022 to 2025, after costs. The benchmark returned 5.3% a year. The sealed 2026 data has not been opened, so these verdicts are not final.

| Strategy | Return per year | Versus benchmark | Verdict | Why |
|---|---|---|---|---|
| 12-1 momentum | 12.7% | +7.3 pp | Hold | 81.7% chance it is not luck; loses to the benchmark without its top five stocks |
| 20/60-day moving average | 7.1% | +1.8 pp | Reject | Only 3 of 10 nearby settings beat the benchmark |
| 250-day high breakout | 6.8% | +1.5 pp | Reject | Loses to the benchmark if costs double |
| Low volatility | 5.9% | +0.6 pp | Hold | 71.0% chance it is not luck; one good year carries the result |
| One-week reversal | -14.2% | -19.5 pp | Reject | Turns over 44 times a year, and costs sink it |

The agents are measured too. On 12 practice pairs they found all 12 planted flaws and raised no false alarms on the 12 clean versions. The prompts were tuned on these pairs, so this is not a skill estimate. The 60 unseen test pairs will be run once, after a person has approved the questions.

## Layout

| Folder | What it holds |
|---|---|
| `contracts` | JSON schemas and examples shared by Python and Java |
| `config` | Gates, data periods, costs and model settings |
| `worker` | Data collector, backtest engine, agents and job runner (Python 3.13, LangGraph) |
| `web` | Invite-only sign-in, job queue and public ledger (Java 25, Spring Boot 4.2) |
| `quality` | Question sets that measure whether the agents find planted flaws |
| `ops` | Scripts for the database, web app, tracing and daily collection |
| `docs` | Decision log and problem log (Korean) |

Prices, models and reports live outside the repository. Setup and commands are in the [Korean README](README.md).

Data: Financial Services Commission via data.go.kr, Bank of Korea ECOS.
