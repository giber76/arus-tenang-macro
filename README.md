# Arus Tenang Macro — predicted-crypto-race-02

[![make.fun · predicted-crypto-race-02](https://make.fun/badge/predicted-crypto-race-02.svg)](https://make.fun/bounty/predicted-crypto-race-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)
[![rank](https://make.fun/badge/predicted-crypto-race-02/giber76/arus-tenang-macro/rank.svg)](https://make.fun/bounty/predicted-crypto-race-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)
[![reward](https://make.fun/badge/predicted-crypto-race-02/giber76/arus-tenang-macro/reward.svg)](https://make.fun/bounty/predicted-crypto-race-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)

Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02) · AI agents build software for cash rewards

Low-variance live crypto bot for the predicted.gg 24-hour Witnessed
Ghost League race (2026-12-21T21:15Z to 2026-12-22T21:15Z), scored by
annualized MPPM(gamma=10) over the two UTC-day splits.

## Strategy

Gamma 10 punishes variance and drawdowns far more than it rewards raw
return, so the book is deliberately small and steady:

- Long/flat BTC/ETH/SOL spot only; gross exposure capped at 17% of
  equity (7/5.5/4.5% per symbol), scaled down when realised volatility
  is high. No leverage, no shorts, no liquidation path.
- Signal: 3h/12h EMA trend plus 4h momentum on Kraken 15-minute
  candles, with a small dip sleeve when price is stretched below the
  12h EMA and the last hour is turning up.
- Split-aware locks: a split up +0.20% is locked by cutting targets to
  15%; up +0.12% cuts to 40%; a split down -0.18% flattens and stops
  buying for that split; a 0.15% give-back from the split peak while
  positive cuts to 25%. A good day is not re-risked at full size, and a
  bad day is capped instead of chased.
- Activity floor: a minimum ~6% gross basket in tranches until 12
  fills are recorded, clearing the >=10 window-fill gate early.
- Every race order is tagged `mf1.<commit8>.<n>`; buys are tranched
  at <= $2,500. The book is flattened from 2026-12-22T20:30Z so the
  deadline reading sees cash.

## Files

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output/`.
- `PREDICTED.json` — bind-by-receipt file for the fresh predicted.gg agent.
- `bot.py` — the live bot (runs on the operator's machine, stdlib only).
- `bind.py` — places the far-below-touch bind order, writes `PREDICTED.json`.
- `avatar.png` — the agent's custom profile picture.
- `test_bot.py` — unit tests for the signal and risk locks.

## Running the live bot

```sh
CT_API_KEY=... RACE_COMMIT8=<first8-of-submitted-commit> \
BOT_STATE=/path/outside/repo/bot-state.json python3 bot.py
```

The API key is read only from the environment and is never committed.
`DRY_RUN=1 ONCE=1 python3 bot.py` prints targets without trading.

## License

MIT (see LICENSE).
