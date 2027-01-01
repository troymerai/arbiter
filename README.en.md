# ARBITER

ARBITER is a web service that takes an investment strategy, picked step by step or written in plain Korean, has several AI agents look for its weak points, checks it with a backtest, and returns one of three verdicts: pass, hold or reject. Code does every calculation and decides every verdict. The agents find weaknesses and explain the result.

[한국어](README.md)

<a href="docs/images/strategy.png"><img src="docs/images/strategy.png" width="49%" alt="A moving average strategy written in plain Korean, turned into a rule that says what to choose from and when to buy and sell, with two questions to answer before submitting"></a>
<a href="docs/images/report.png"><img src="docs/images/report.png" width="49%" alt="A verdict report that puts 12-1 momentum on hold, with the conclusion that it beat the average by a lot but may have been lucky, a chart of one million won invested, and three reasons for the hold"></a>

<sub>Left: the service shows the rule it understood and asks for confirmation. Right: a verdict report. The strategy on the left was written for this demo. The interface is in Korean.</sub>

This is a graduation project, not investment advice. Past results do not guarantee future returns.

## Features

- **Strategies by choice.** Pick five things (what to choose from, what to look at, over how long, how many, how often to change) and submit the strategy for testing.
- **Strategies in plain words.** Write something like "buy when the 20-day average crosses above the 60-day average, sell when it falls back". The service shows the rule it understood and starts only after you confirm it. If a condition cannot be computed, it says so and does not swap in something similar.
- **A critic that has not seen the results.** The first critic lists weaknesses before it sees the backtest, so the record shows that no objection was made up afterwards.
- **Eight gates.** Code checks returns after costs, the chance that the result is not luck, nearby parameter settings and more. The bar rises each time a similar strategy is tried, and renaming a strategy does not reset the count.
- **A ledger nobody can erase.** Rejected results stay. Prices from 2026 are locked away and opened once per strategy, at the final verdict.
- **Plain conclusions.** Every page opens with its conclusion, such as "It beat the average by a lot, but it may have been luck". Reasons and figures are one tap away. Code writes these sentences from the day's values.
- **Market status.** The first page after login shows the KOSPI regime (rising or falling, calm or volatile), a fear and greed score, the US VIX and Financial Stress Index, a sector heatmap, returns and investor flows by index, sector and ETF, and how each strategy did in each regime. It gives no trading signals, and the 2026 prices behind it never reach strategy tests.
- **Paper portfolio and explorer.** Strategies that pass are tracked together and reviewed every quarter. Rules proposed by the explorer agent go through the same steps.
- **Telegram alerts.** Members can sign up for personal messages when the market regime changes or their strategy's verdict is ready. They choose what to receive and can stop at any time.

## Architecture

Everything runs on one PC, and the text and rules of a strategy never leave it. The internet is used only to download prices and financial statements and to send Telegram alerts. Members who sign up for alerts get the name, verdict and reason for their own strategies through Telegram.

![Current structure: a strategy becomes a rule, goes through a blind rebuttal, a backtest and an informed rebuttal, and code decides with eight gates](docs/images/architecture-now.svg)

The next picture is the plan for letting invited people in from outside by moving the web app and database to a server. The server files are ready, but nothing is public yet. The steps are in the [deployment guide](docs/deploy.md) (Korean).

![Deployment plan: invited members sign in to the server, and the home PC takes jobs from the queue and sends results back](docs/images/architecture-plan.svg)

## Tech stack

- **Agents and backtest**: Python 3.13, LangGraph, Polars, NumPy
- **Web**: Java 25, Spring Boot 4.2, Thymeleaf
- **Storage**: PostgreSQL 18, Parquet
- **Model**: Qwen4-35B-A3B on llama.cpp, with calls traced in Phoenix
- **Data**: prices from data.go.kr, interest rates from the Bank of Korea, financial statements from OpenDART, investor flows from Korea Investment & Securities, the VIX from Cboe, and the Financial Stress Index from the US Office of Financial Research

## Accuracy

| What was measured | Questions | Accuracy |
| --- | ---: | ---: |
| Finding the flaw in a flawed strategy (first critic) | 60 | 97% |
| Leaving a sound strategy alone (first critic) | 60 | 85% |
| Turning plain Korean into a rule | 40 | 100% |
| Explanation is right: answers that named the expected flaw | 20 | 95% |
| Explanation is right: answers that named another flaw | 20 | 30% |

- An AI (Claude) wrote and checked the questions and answers. No person reviewed them. Claude also graded the explanations.
- The flaw questions were unseen until the prompts were final. The plain-Korean questions were used while tuning the prompt, so new sentences may score lower.
- Another model (Gemma 4 12B) was tried as a grader. It agreed with Claude's grades only 62.5% of the time, so its grades are not used.

Three setups also solved the same 60 pairs three times each, to see whether hiding the results or splitting the work between agents helps.

| Setup | Correct | False alarms out of 60 (three runs) |
| --- | ---: | ---: |
| One agent sees the results and reviews twice | 95.0% | 6, 4, 6 |
| A critic sees the results, then another agent decides | 94.2% | 7, 5, 7 |
| A critic works blind, then another agent decides (ARBITER's way) | 92.2% | 10, 8, 9 |

All of these gaps could be chance, so there is no evidence that hiding the results or splitting the work makes the answers more accurate. Methods and full results are in [quality](quality/README.md) and the [decision log](docs/decisions.md) (Korean).

## Speed

| Task | Time |
| --- | ---: |
| Turning one plain-language strategy into a rule | about 5 seconds |
| Verifying one strategy and writing the report | 3 min 35 s |
| One explorer rule, proposed and tested | about 1 minute |

Measured with the local model on a PC with one 16 GB graphics card. The verification time is the median of 13 strategies and leaves out loading the model.

## Running it

Setup, commands and tests are in the [Korean README](README.md#실행하기). You need Windows 11, an NVIDIA card with 16 GB of memory, PostgreSQL 18, JDK 25, llama.cpp and free API keys from data.go.kr and the Bank of Korea.

## Limits

- Only Korean stocks and ETFs since 2020, one bar per day. No intraday trading and no foreign markets.
- Cash dividends are missing from the price data, so strategies that hold high-dividend stocks can look worse than they were.
- Every verdict is a draft until the 2026 prices are opened.
- The critic still doubts some sound strategies, and some reports contain awkward wording or a note that does not quite match the rule.
