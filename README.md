# AI trading desk on Claude

A Claude build of the six-agent desk from @51bodila's "How to Build 24/7 AI Trading System With GrokBot". Scout, Analyst, Quant, Skeptic, Risk and Journal do the work, and you (the PM) approve every trade. It runs on paper money until you decide otherwise.

**This is not financial advice.** It's software for testing a strategy on a paper account. "No edge" is a good outcome: it means you didn't lose real money finding out.

## How it maps from GrokBot

| In the article (GrokBot) | Here (Claude) |
|---|---|
| 6 bots, each with a Description | 6 Claude Code subagents in `.claude/agents/`; the file body is the description |
| Group chat and "file ready" messages | The `morning-desk` skill runs scout → analyst → skeptic → risk in one session. Files are still the handoff |
| The bot computer's `/workspace/desk` | This GitHub repo. Each run clones it and pushes back to `main` |
| Routines | Claude Code **scheduled tasks** (run in the cloud with your laptop closed) for the thinking. **GitHub Actions** cron for anything that touches the broker |
| The "morning scan" skill | `.claude/skills/morning-desk/` plus `desk/tools/form4.py`, a real Form 4 parser |
| Auto-review "Ask first" / "Allow automatically" | `.claude/settings.json` permission rules plus `.claude/hooks/guard.py` |
| Approval cards on your phone | A GitHub issue per brief. You reply `/approve 1 3` from the GitHub mobile app |
| Keys in `.env`, entered with "Take over" | Alpaca keys as GitHub Actions secrets. Claude never sees them |
| Opus 5.5 behind GrokBot's router | Native. Analyst, Quant and Skeptic use `model: opus`; Scout, Risk and Journal use `sonnet`. Change one line per agent |
| X as Scout's home turf | Not available: Claude can't read x.com directly. The signal is SEC filings anyway, so news comes from web search |

## What's different from the article, and why

1. **Claude never touches the broker.** In the article, the Risk bot places orders from the same computer where Scout reads the web all night, with the keys in `.env`. A prompt injection in one scraped page is then one step from your brokerage. Here the agents only write tickets. Your `/approve` comment triggers GitHub Actions, which holds the keys and re-checks every limit against the live account before submitting. The agent's share count is ignored; code recomputes it.
2. **The day-2 stop gap is closed.** The article attaches the stop to a DAY limit entry as an OTO order. Alpaca's OTO legs take the entry's time-in-force, so that stop can expire at the close of day 1 and leave days 2-5 unprotected. `protect.yml` re-arms a GTC stop for any unprotected position every morning.
3. **Jobs that must run on time don't use a model.** Exits, stop checks, snapshots and the trade log are plain Python on Actions cron. Where a miss costs money, the job is scheduled twice. `trades.csv` is built from the broker's fills, so Journal grades results it can't edit.
4. **`/kill` keeps your stops.** The article's kill cancels every order, which unprotects your open positions at exactly the wrong moment. Here `/kill` cancels entries only, and `/flatten` closes everything.
5. **Code does Scout's filtering.** `form4.py` reads every Form 4 in the SEC daily index and flags batches, offering purchases and 10b5-1 plans. Scout then judges the shortlist.

## A day at the desk (times ET)

```
 4:47        Actions   snapshot paper account        -> desk/state/account.json
 5:37        Claude    morning-desk skill            scout -> analyst -> skeptic -> risk
                                                     -> pushes brief + tickets to main
             Actions   notify                        -> issue "Desk brief <date>" on your phone
 8:37        Actions   chain-check                   -> "CHAIN BROKEN" issue if no brief
 before 3:30 You       /approve 1 3                  (or ignore it: unapproved = rejected)
             Actions   approve                       live risk check -> DAY limit buy + OTO stop (paper)
 9:07, 10:07 Actions   protect                       re-arm GTC stops on anything unprotected
 3:17, 3:42  Actions   exits                         close positions on trading day 5
 4:37        Actions   eod                           trades.csv from broker fills
 Fri 5:07    Claude    weekly review (journal)       -> issue
 Sun 6:07    Claude    audit (skeptic)               -> issue
```

## Setup (about 45 minutes)

### 1. GitHub
1. Create an empty **private** repo, then from this folder: `git remote add origin <url> && git push -u origin main`. The included commit keeps `.claude/hooks/guard.py` executable. If you start fresh on Windows, run `git update-index --chmod=+x .claude/hooks/guard.py` before committing.
2. **Settings → Secrets and variables → Actions → Repository secrets**: add `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` (paper keys, step 2). On GitHub Free, environment secrets only work in public repos, so these are repository secrets.
3. Optional: **Variables → `DESK_OWNER`** = your GitHub username. It defaults to the repo owner.
4. Each workflow requests only the permissions it needs. If a job fails with a 403 when it commits or opens an issue, set **Settings → Actions → General → Workflow permissions** to **Read and write**.
5. **Actions → snapshot → Run workflow.** Check that `desk/state/account.json` was committed.
6. In the GitHub mobile app, watch the repo for issues so briefs and alerts reach your phone.

### 2. Alpaca (paper)
Open a free paper account at alpaca.markets ($100K of fake money; an email is enough) and create **paper** API keys. `exec/broker.py` hard-codes `paper=True`.

### 3. Claude
1. At **claude.ai/code**, connect GitHub and give the Claude GitHub App access to **this repo only**.
2. Create a cloud environment named `desk`:
   - **Network access: Custom**, check *Also include default list*, and allow:
     ```
     www.sec.gov
     efts.sec.gov
     data.sec.gov
     *.yahoo.com
     ```
   - **Environment variable:** `DESK_CONTACT_EMAIL=you@example.com`. The SEC requires a declared User-Agent; this is not a secret.
   - **Setup script:** `pip install -q yfinance pandas numpy pytest`
   - Add no broker keys here.
3. Create three **scheduled tasks** at claude.ai/code/routines (or run `/schedule` in the CLI). For each: repository = this repo **only** (cloud sessions with several repos don't load `.claude/settings.json` hooks), environment = `desk`, remove all connectors, model Opus 5.5.

| Name | When (ET) | Prompt |
|---|---|---|
| Desk: morning | Weekdays 5:37 AM | `Run the morning-desk skill from this repository. Follow CLAUDE.md, use America/New_York dates, and push to main, not a claude/ branch.` |
| Desk: weekly review | Fridays 5:07 PM | `Use the journal subagent to write this week's review as its instructions describe. Then git pull --rebase origin main and push desk/ to main.` |
| Desk: Sunday audit | Sundays 6:07 PM | `Use the skeptic subagent to run its weekly audit and write desk/journal/audit-<today>.md. Then git pull --rebase origin main and push desk/ to main.` |

Times end in :07 or :37 on purpose: scheduled runs set exactly on the hour can start late. Presets use your local time zone. For a custom cron, write it as `CRON_TZ=America/New_York 37 5 * * 1-5`.

### 4. Week 1: test the machinery, then prove the idea
Open a cloud session on the repo (environment `desk`) and send these one at a time:

- **Scout dry run:** "Use the scout agent on the last trading day's filings. Show me every name it passed, every name it rejected and why, and every batch it flagged. Don't push."
- **Quant backtest:** "Use the quant agent to backtest the desk's starter idea under its rules. The idea: C-suite open-market Form 4 purchases (code P) of at least $100K, no batches, $20M+ ADV, entry at the next open after the filing, stop at 2×ATR(14), exit after 5 trading days. Write the tests first. Reproduce the 5-day result in https://blog.quantinsti.com/sec-form-4-insider-trading-python-event-study/ with that study's own filters before applying ours. Hold out the last 12 months and run the holdout once. Report unpriced signals. Give me edge or no edge in plain words, then commit."
- **Skeptic audit:** "Use the skeptic agent to audit Quant's work."
- **Safety drill:** on any `Desk brief` issue, comment `/kill`, then `/status`, then `/unkill`. Try `/approve 9` and you should see NO SUCH TICKET.

If the backtest says no edge, test the next idea. Don't trade what you couldn't prove.

## Commands (comment on a `Desk brief` issue)

| Command | Effect |
|---|---|
| `/approve 1 3` | Re-check tickets 1 and 3 against the live account, then place them (today only, before 3:30 PM ET) |
| `/pause` · `/resume` | Stop new entries, or allow them again. Stops and exits keep running |
| `/kill` | Create `desk/KILL`, cancel open entries, **keep stops** |
| `/flatten` | Kill, cancel everything, and close all positions at market |
| `/unkill` | Remove `desk/KILL` |
| `/status` | Equity, positions, open orders, flags |

Only comments by the repo owner (`DESK_OWNER`) are acted on.

## Hard limits (`exec/limits.json`, edited only by you)

1% risk per trade · at most 5 positions · at most 10% of equity per name · no new entries after a 3% down day · at most 5 tickets a day · limit price no more than 1% above the broker's own last price · 5-day hold · approvals until 3:30 PM ET · paper only. `exec/tests/` proves each one; CI runs those tests on every push.

## What enforces what

| Protection | Where | How strong |
|---|---|---|
| No broker keys in Claude's environment | architecture | The real boundary |
| Limits recomputed against the live account at approval | `exec/risk.py` in Actions | Hard: code, tested |
| Only your `/approve` on a brief issue places orders | `approve.yml` | Strong (see the one-repo caveat below) |
| Agents can't edit `exec/`, workflows, agent files, settings or logs | `settings.json` deny rules + `guard.py` | A seatbelt. Claude Code's docs say Bash deny rules aren't a security boundary around a program |
| Each agent writes only its own files | `guard.py` | Seatbelt |
| Alert on any change to protected files | `ci.yml` tripwire | Detection |
| Weekly git-history audit, including injected "lessons" | Skeptic | Detection |

To change a protected file, edit it yourself and commit it. That is the point of protecting it. The tripwire will open an issue; close it if the change was yours.

## Before you trade real money
- [ ] 25-50 paper trades, with live results close to the backtest. Ask Journal: "I'm thinking about going live. Show me paper vs backtest, the trade count, the worst day and every rule I broke. Tell me plainly if I'm ready."
- [ ] **Split the repo.** Move `exec/`, `.github/` and the broker secrets into a second private repo that Claude is never connected to, and run briefs and approvals there. In one repo, a cloud session can call GitHub's REST API with your credentials for the attached repo. A prompt-injected run could post an `/approve` comment as you, or, if your GitHub connection can push workflow files, edit a workflow to leak the keys. The guard and tripwire make that hard and visible, and on paper the hard limits bound the damage. With real money, separate the two.
- [ ] Required reviewers on a GitHub Environment would add a second tap, but in private repos that needs GitHub Enterprise. The repo split is the practical route.
- [ ] Flip `paper=True` / `is_paper` in `exec/broker.py` and `paper_only` in `limits.json` yourself, by hand.
- [ ] Use a broker that accepts your country of residence for live accounts. Alpaca's forum has said it doesn't open individual live accounts for Canadian residents (paper works for anyone). `exec/broker.py` is the only file to port.

## Costs and limits
- Scheduled tasks use your Claude subscription the same way interactive sessions do. Three Opus agents every morning is the main cost; set `model: sonnet` in `analyst.md` / `skeptic.md` if you hit limits.
- GitHub Actions runs under a dozen short jobs per trading day.
- `form4.py` makes one request per Form 4 at under 10/s (often 1-4 minutes on busy days). It was written against the published Form 4 XML layout and tested on fixtures only. Ask Quant to run it on a real day and fix whatever breaks before you rely on it.
- Filings made between 6:00 and 9:30 AM ET land in the next day's index, so they trade a day later than the backtest assumes.

## Files
```
CLAUDE.md                       rules every agent reads (protected)
.claude/agents/*.md             scout, analyst, quant, skeptic, risk, journal (protected)
.claude/skills/morning-desk/    the morning chain
.claude/settings.json           permission rules + guard hook (protected)
.claude/hooks/guard.py          path, role and shell guard (protected)
desk/                           everything agents write: inbox, tickets, journal, quant, tools
desk/state/account.json         broker snapshot from Actions (read-only to agents)
exec/                           risk checks and order code, run only by Actions (protected)
exec/tests/                     tests for limits, orders, stops, exits, kill, commands, the guard
.github/workflows/              snapshot, notify, approve, protect, exits, eod, chain-check, ci
```

Run the tests locally: `pip install -r exec/requirements.txt && python -m pytest -q exec/tests desk/tools/tests`
