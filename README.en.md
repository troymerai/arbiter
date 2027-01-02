# ARBITER

ARBITER is a web service that takes an investment strategy, picked step by step or written in plain Korean, has several AI agents look for its weak points, checks it with a backtest, and returns one of three verdicts: pass, hold or reject. Code does every calculation and decides every verdict. The agents find weaknesses and explain the result.

[한국어](README.md)

https://github.com/user-attachments/assets/7c712f5a-120b-4d39-82a8-8a9af3e9ec0f

<a href="docs/images/strategy.png"><img src="docs/images/strategy.png" width="49%" alt="A moving-average strategy written in plain Korean, turned into what to pick from, when to buy and when to sell, with two questions to answer before submitting"></a>
<a href="docs/images/report.png"><img src="docs/images/report.png" width="49%" alt="Report that puts the 12-1 momentum strategy on hold: it beat the average but may have been luck, followed by a growth chart and three reasons"></a>

<sub>Left: a written strategy turned into a rule to confirm. Right: the report. The strategy on the left is a demo.</sub>

This is a graduation project, not investment advice. Past results do not guarantee future returns. The interface is in Korean.

## Why it exists

A strategy that looks good in a backtest is often just lucky. Change a rule a little and test it again and again, and a few versions will look good by chance, while the failed attempts are rarely written down.

ARBITER records every attempt and raises the bar as similar strategies are tried. The first critic writes down weaknesses before it sees any results, so the record shows they were not made up afterwards. Code gives the verdict, using gates fixed in advance.

## Features

- **Strategies by answering questions.** Choose what to pick from, what to look at, over how long, how many and how often to change, then submit the strategy for testing.
- **Strategies in plain words.** Write something like "buy when the 20-day average crosses above the 60-day average, sell when it falls back". The service shows the rule it understood and starts only after you confirm it. If a condition cannot be computed, it says so and does not swap in something similar.
- **Reports anyone can read.** A report opens with its conclusion, such as "It beat the average by a lot, but it may have been luck". Reasons and figures are one tap away.
- **A ledger nobody can erase.** Rejected results stay, and renaming a strategy does not reset its count of attempts.
- **Market status.** See whether the KOSPI is rising or falling, how much it swings and how investors feel, with a sector heatmap and ETF moves. The 2026 prices used here never reach strategy tests.
- **Paper portfolio and explorer.** Strategies that pass are tracked together and reviewed every quarter. Rules proposed by the explorer agent go through the same steps.
- **Telegram alerts.** Members can sign up for personal messages when the market state changes or their strategy's verdict is ready. They choose what to receive and can stop at any time.

## How a strategy is checked

Once a strategy is a rule, it goes through a blind rebuttal, a backtest and an informed rebuttal. Code then checks eight gates, including returns after costs, the chance that the result is not luck, and whether nearby settings also win. Prices from 2026 are locked away and opened once per strategy, at the final verdict.

![Current structure: a strategy becomes a rule, goes through a blind rebuttal, a backtest and an informed rebuttal, and code decides with eight gates](docs/images/architecture-now.svg)

Everything, including the AI model, runs on one PC, and the text and rules of a strategy never leave it. The internet is used only to download prices, interest rates, financial statements and market indicators, and to send Telegram alerts. Members who sign up for alerts get the name, verdict and reason for their own strategies through Telegram. Nothing is public yet. The plan for moving to a server is in the [deployment guide](docs/deploy.md) (Korean).

## Evaluation

| What was measured | Result |
| --- | ---: |
| Finding the flaw in 60 flawed strategies | 99% |
| Leaving 120 sound strategies alone | 99% |
| Turning 40 plain-Korean strategies into rules | 100% |
| Verifying one strategy and writing the report | 1 min 16 s |

- An AI (Claude) wrote and checked the questions and answers. No person reviewed them.
- The first two rows use questions the prompt had never seen, answered three times each. The previous prompt scored 100% and 93% on the same questions.
- The plain-Korean strategies were used while tuning the prompt, so new sentences may score lower.
- Hiding the results from the critic was expected to help, but it did not. With the previous prompt and a different set of questions, run three times, it scored 92.2%, below the two setups that saw the results (95.0% and 94.2%). The gaps could be chance. ARBITER keeps the blind critic because the record can show that its objections were not made up after seeing the results.

The time is a median, measured on a PC with one 16 GB graphics card. Methods and full tables are in [quality](quality/README.md) (Korean).

## Tech stack

- **Agents and backtest**: Python 3.13, LangGraph, Polars, NumPy
- **Web**: Java 25, Spring Boot 4.2, Thymeleaf
- **Storage**: PostgreSQL 18, Parquet
- **Model**: Qwen4-35B-A3B on llama.cpp, with calls traced in Phoenix
- **Data**: prices from Korea's Financial Services Commission (data.go.kr), interest rates from the Bank of Korea, financial statements from OpenDART, investor flows from Korea Investment & Securities, the VIX from Cboe, and the Financial Stress Index from the US Office of Financial Research

## Running it

You need Windows 11 and an NVIDIA card with 16 GB of memory. The [setup guide](docs/setup.md) (Korean) covers the API keys, model, database and price data. After that, one command starts everything.

```powershell
powershell -ExecutionPolicy Bypass -File ops\start.ps1
```

## Limits

- Only Korean stocks and ETFs since 2020, one bar per day. No intraday trading and no foreign markets.
- Cash dividends are missing from the price data, so strategies that hold high-dividend stocks can look worse than they were.
- Every verdict is a draft until the 2026 prices are opened.
- The critic still doubts some sound strategies, and some reports contain awkward wording or a note that does not quite match the rule.

## License and data sources

- The code is released under the [MIT License](LICENSE).
- The bundled Pretendard font is under the [SIL Open Font License 1.1](web/src/main/resources/static/fonts/LICENSE.txt), and the Maven wrapper (`web/mvnw`, `web/mvnw.cmd`) is under the Apache License 2.0.
- Stock, ETF and index prices come from the Financial Services Commission of Korea through data.go.kr, under Korea Open Government License Type 1 (attribution). Neither the prices nor the AI model is included in this repository.
