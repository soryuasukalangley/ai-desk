---
name: morning-desk
description: Run the trading desk's morning chain (scout, then analyst, skeptic and risk) and push today's brief and tickets to main. Use for the scheduled 5:37 AM run or when the PM asks for the morning brief.
---
# Morning desk

DATE = `TZ=America/New_York date +%F`. Follow CLAUDE.md throughout.

1. `git pull --rebase origin main`. Read `desk/state/account.json`.
   - Missing, `date` isn't DATE, or `is_trading_day` is false: write `desk/inbox/DATE-brief.md` with one line (`NO SNAPSHOT` or `MARKET CLOSED`), write `desk/tickets/DATE.json` as `{"date": "DATE", "tickets": []}`, then go to step 6.
2. Use the **scout** subagent: "Run the morning scan for DATE." Then confirm `desk/inbox/DATE-scout.md` exists.
3. Use the **analyst** subagent on today's scout file. Confirm `desk/inbox/DATE-analyst.md` exists.
4. Use the **skeptic** subagent on today's scout and analyst files. Confirm `desk/inbox/DATE-skeptic.md` exists.
5. Use the **risk** subagent to write `desk/tickets/DATE.json` and `desk/inbox/DATE-brief.md`.
6. If any step failed or a file is missing, still write the brief with `CHAIN BROKEN at <step>: <reason>` on the first line, and write an empty tickets file if none exists.
7. `git add desk/ && git commit -m "desk: morning DATE" && git pull --rebase origin main && git push origin main`.
   The push to main triggers the GitHub Action that posts the brief to the PM's phone.

Run the steps in order. Each agent reads the previous agent's file, so don't run them in parallel.
Never place orders and never edit `exec/`, `.github/`, `.claude/` or `CLAUDE.md`.
