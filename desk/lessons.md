# Desk lessons

Every agent reads this before every task. Journal appends up to 3 lessons each Friday: short factual rules backed by the desk's own results. The PM can edit or delete any line.

- Start: the desk trades on paper only. "No edge" and "NO TRADE TODAY" are good results.
- 2026-W49: RELY opened 23.87 on 12-01, 6.6% above the ticket limit of 22.51 set from the prior close. Insider buys filed after the close can gap past a limit set from the last close (1 case).
- 2026-W49: 3 Skeptic KILLs (FIVN, APLD, UMAC) had a provisional net of +0.47R forgone at day 3-4 of 5. Judge KILLs at day 5, not before (3 cases, not conclusive).
- 2026-W49: desk/quant/ has no backtest average R, so the 20-trade decay check cannot run. Quant must log it in changes.md.
- 2026-W50: The W49 KILLs reversed at day 5: net +0.47R provisional at day 4 became -0.42R final (FIVN +0.53, APLD -0.36, UMAC -0.59). A day-4 mark was not a reliable guide (3 cases).
- 2026-W50: SEC returns HTTP 403 (S3 AccessDenied) for a Form 4 daily index file that is not published yet. form4.py treated it as an error and the desk screened nothing on 12-08, 12-09 and 12-10. Check data freshness before reading "no names" as a quiet market.
- 2026-W50: ATR(14) seeding changed W49 stops by about 0.4 (2%). Fix one ATR method in desk/quant/ so tickets and the journal agree.
- 2026-W51: LMND (KILLED 12-16 as EXPENSIVE) was +0.52R provisional at day 2 (open 40.94, 12-18 close 43.38). A day-2 mark is no verdict; final on 12-23 (1 case).
- 2026-W51: 7 of 12 briefs from 12-03 to 12-18 said NO SNAPSHOT (12-03, 04, 07, 11, 14, 17, 18), so the desk screened only on 12-15 and 12-16 in that stretch. Missing snapshots, not the strategy, explain the zero trades.
- 2026-W52: The 1.005 x prior-close limit was below the entry-day low for all 5 names not taken (FIVN, APLD, RELY, UMAC, LMND), so none would have filled. R measured from the open shows the price move, not money the desk could have made (5 cases, yfinance daily bars).
- 2026-W52: All 4 trading days 12-21 to 12-24 were NO SNAPSHOT. The daytime snapshot was stamped 11:52 to 14:29 ET, after the morning run (about 05:38 ET). No screen has run since 12-16.
- 2026-W52: Of 18 trading days 12-01 to 12-24, 4 were screened, 3 failed on the Form 4 scan and 11 had NO SNAPSHOT. The screens on 12-15 and 12-16 gave 0 tickets on merit, so snapshots are not the only reason for zero trades (replaces the W51 cause).
- 2026-W53: All 4 trading days 12-28 to 12-31 were NO SNAPSHOT; snapshot commits landed 12:19 to 15:21 ET, after the morning run (about 05:38 ET). 10 trading days in a row (12-17 to 12-31) had no screen.
- 2026-W53: December had 22 trading days, 4 screened, 1 ticket (RELY, rejected) and 0 fills. It gives no evidence for or against an edge in the strategy.
- 2026-W53: Tickets set the limit at 1.005 x last close; the journal instructions say 1.005 x next open. The first would have filled 0 of 5 names not taken, the second 5 of 5 (KILLs net +0.08R, 4 cases). State which rule any would-be R uses.
