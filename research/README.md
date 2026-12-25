# Five Spot strategies across 56 USDT markets

Each run starts with a shared 1,000 virtual USDT portfolio across the 56 symbols in [rules.json](rules.json). Up to five distinct positions, one new entry per five-minute bar, maximum 100 USDT per entry. No leverage. These are offline simulations.

## Results in USDT after modeled costs

| Strategy | Jun–Aug net | Sep–Nov net | Sep–Nov trades | Sep–Nov drawdown | Sep–Nov stressed net | Six monthly resets, trades | Positive months |
|---|---:|---:|---:|---:|---:|---:|---:|
| Adaptive Grid | -8.98 | -8.94 | 51 | 1.07% | -8.38 | 331 | 0/6 |
| Mean Reversion | -8.11 | -11.29 | 45 | 1.13% | -11.92 | 237 | 0/6 |
| Regime Hybrid | -9.93 | -23.83 | 65 | 3.36% | -28.24 | 283 | 0/6 |
| Scalping | -14.79 | -24.79 | 82 | 3.18% | -21.74 | 280 | 0/6 |
| Channel + Trend Pullback | +8.56 | -59.69 | 149 | 7.41% | -50.40 | 329 | 1/6 |

All five triggered performance suspension in the later window. Channel + Trend Pullback stayed active longest, until October 26. Grid halted September 13. Higher costs can reduce losses when the system stops sooner or skips trades. Even the earlier positive result fell to -42.19 under stress. None demonstrated consistent profitability.

Each three-month window starts independently. The last two columns aggregate six additional independent base runs, one per calendar month, so suspensions do not carry into the next month. These overlap the two longer windows. Do not add their results together. The later window is a historical comparison with possible prior research exposure, not a pristine holdout.

## Method and limitations

May 2026 warms up indicators. June through November 2026 use UTC Binance Vision Spot bars. The fixed market list and frozen trading filters introduce selection and survivorship bias. Signals use closed candles. Base execution models next open, 0.10% fees each side, half the modeled spread (full spread floor 0.02%, 0.04% for thin markets, minimum one tick) and 0.05% slippage per side (0.10% thin). Stress adds one bar of signal delay, 0.15% fees and doubles spread floors and slippage. Stops take priority over targets on ambiguous candles. Remaining positions close at the window end.

Grid buys an upward recross of an hourly volatility-based level with one position per pair. It does not simulate resting limit orders. Mean reversion looks for an oversold Bollinger band recovery. Scalping requires a high-volume five-minute breakout with 15-minute momentum. The combined strategy uses channel breakouts and hourly trend pullbacks. Hybrid selects rules by market regime and tracks the entry rule for exits.

Historical bars cannot reproduce exchange queueing, Testnet depth, outages or live fills. The deployed scanner uses eight pairs for the small Northflank instance. Historical frequency is not a forecast for that scanner.

## Reproduction

From the repository root with requirements.lock installed, run locally with sufficient memory and disk space.

```sh
python -m scripts.fetch_benchmark
python -m scripts.benchmark --data data --out reports/benchmark
python -m unittest discover -s tests
```

[Results](replay/results.json) contains 80 cases covering eight windows, five profiles and two cost assumptions. Each file field points to its adjacent CSV trade ledger. Times in the ledgers are Unix seconds. Raw archives are checksum verified and excluded from Git and deployment.
