# Trading Statistics: LangChain, CrewAI, Claude Code & Cursor starter kits

Small MIT-licensed examples for [Trading Statistics by Ocarrat](https://trading-statistic-reporting.ocarrat.com/agents): an options/futures weekly journal with OAuth-protected MCP, deterministic risk simulations and account-base-currency reporting.

Public repository: [Viliam64/trading-statistics-starter-kits](https://github.com/Viliam64/trading-statistics-starter-kits). No affiliation with LangChain, CrewAI, Anthropic or Cursor is implied.

## Pick an example

| Folder | What runs | Model costs |
| --- | --- | --- |
| `01-langchain-risk-guard` | A LangChain `RunnableLambda` calls risk-of-ruin and seeded Monte Carlo, then applies example warning thresholds | None; no LLM is used |
| `02-crewai-weekly-coach` | Numerical one-strategy review; optional two-agent CrewAI commentary | None by default; `--ai` uses your own provider key and incurs its charges |
| `03-cursor-and-claude-skills` | Remote MCP configuration and a reusable review instruction | Your assistant's existing subscription/provider charges apply |

## Prerequisites

- Python **3.10–3.13** for LangChain, **3.10–3.13** for CrewAI (use 3.12 for a common setup), a desktop browser, and an internet connection.
- A Trading Statistics account. **Pro is $5/month** and required for weekly review and risk computations; a Free strategy read is limited. Pro includes up to 32 stored strategies, Free up to 5. These examples do not change the plan, subscribe, or incur model charges inside Trading Statistics.
- At least two usable weekly reports for Monte Carlo and winning/losing trade history for journal-based risk of ruin. Choose one strategy explicitly.
- Copy the **Read-only** address from [Agents](https://trading-statistic-reporting.ocarrat.com/agents). It ends in `/mcp-readonly`. Public `/mcp-discovery` is metadata only and refuses execution.

## Windows quick start (PowerShell)

1. Install Python from python.org, including the Python launcher. Download/extract this repository. Open PowerShell in the extracted folder (the folder containing this README).
2. Create a local environment:
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r .\01-langchain-risk-guard\requirements.txt
   ```
3. Find your strategy ID without any model provider:
   ```powershell
   .\.venv\Scripts\python.exe .\shared\trading_statistics_client.py --server-url "YOUR_COPIED_READ_ONLY_URL" --remember
   ```
   Sign in and approve the browser consent. This displays **private account data**; do not post the output publicly. Copy one strategy ID from the returned data.
4. Run the LangChain risk check (replace all three example inputs):
   ```powershell
   .\.venv\Scripts\python.exe .\01-langchain-risk-guard\risk_guard.py --server-url "YOUR_COPIED_READ_ONLY_URL" --strategy-id "YOUR_STRATEGY_ID" --year 2026 --starting-equity 25000 --risk-pct 1 --remember
   ```
   `25000` is an example starting equity, in your account base currency, not USD unless your account is USD. The selected year bounds both history requests. Output is private; tokens are never printed. With `--remember`, only the refresh credential is saved locally.
5. Run the deterministic weekly coach (no CrewAI install/model key needed):
   ```powershell
   .\.venv\Scripts\python.exe .\02-crewai-weekly-coach\weekly_coach.py --server-url "YOUR_COPIED_READ_ONLY_URL" --strategy-id "YOUR_STRATEGY_ID" --year 2026 --week 48 --remember
   ```
6. **Optional paid AI commentary:** install the CrewAI requirements, set `OPENAI_API_KEY` in your local process environment using your preferred secret manager, and repeat step 5 with `--ai`. Never paste the key into code, terminal commands shared with others, or GitHub. The default model is `openai/gpt-4o-mini`. Only a numerical allowlist goes to the model: year/week, trade count, win rate, losing streak, adherence counts, target-hit status, and below-profit-peak status. Names, IDs, money, notes and free-text flags/priorities are excluded. These facts are still personal financial information: opt in only if comfortable sharing them with that provider. Its retention policies apply; review the framework/provider configuration before production use. Two bounded agents may make multiple paid model calls; this is not an application-enforced dollar budget.

macOS/Linux: `python3 -m venv .venv`, then use `.venv/bin/python` in place of the Windows Python path above. No shell activation is required.

## Optional remembered sign-in for scheduled runs

1. Add `--remember` to the helper, LangChain, CrewAI or weekly-risk command. The first run opens the browser and requests `offline_access` in addition to identity scopes. Approve only if you want this computer to renew the connection.
2. Later runs with the same options use the OAuth refresh-token grant and do not open a browser. Each renewal saves a rotated refresh token atomically before the access token is used. A per-file lock prevents two scheduled processes from rotating the same credential together. Access and ID tokens are never saved.
3. By default, credentials are stored in `%LOCALAPPDATA%\TradingStatistics` on Windows or `~/.local/share/TradingStatistics` on macOS/Linux, with a separate file for each server URL. The helper uses current-user file permissions. The file is **not encrypted**: do not use this option on a shared computer, commit it, or place it in a synced/shared folder. `--token-file` can select another private location and implies `--remember`.
4. If the grant expires or is revoked, the scheduled run stops without opening a surprise browser. Run the same command once with `--reauthorize` to approve again. `--callback-port` can change the loopback port for a new remembered sign-in; the saved callback is reused afterward.
5. To remove the local credential, run `python .\shared\trading_statistics_client.py --server-url "YOUR_COPIED_READ_ONLY_URL" --forget`. This does **not** revoke the online grant. Use the provider’s authorization controls where available; deleting your Trading Statistics account ends access and erases the journal.
6. For Windows Task Scheduler, run the first interactive approval and the scheduled task as the same Windows user. Renewal does not bypass account ownership, subscription checks, endpoint restrictions or monthly request limits.

Without `--remember`, the original behavior remains: tokens stay in memory and each run requires browser approval.

## Safety and limits

- Browser **OAuth + PKCE**, loopback-only callback, random state verification. Remembered sign-in is opt-in and uses standard rotating OAuth refresh tokens; service-key bot authentication is not enabled.
- The copied OAuth helper requests `openid email profile`, plus `offline_access` only with `--remember`. These identity/session scopes are **not** read-only permission scopes. Endpoint selection narrows the exposed catalog, not existing token grants. Both application authorization and ownership checks still apply. Use provider authorization controls where available to revoke grants; removing a local config or credential alone does not revoke them.
- An explicit four-tool allowlist permits `list_strategies`, `get_weekly_review`, `calculate_risk_of_ruin`, and `run_monte_carlo`. The first account action is a strategy read. No writes, broker orders, AI import detection, or app AI coach calls occur.
- Seed 42 is used for repeatability. Risk-of-ruin: 100 trades, 10,000 server-side paths, risk curve included, 50% **loss from initial equity** threshold. Monte Carlo: 52 weeks, 1,000 paths, 50% **peak drawdown** threshold. They use different models; probabilities are percentages and must not be equated.
- Example warnings: below 1%, 1–5% inclusive, above 5%. These are illustrative review bands, **not a promise that any risk level is safe**. Missing/failed results stop the workflow instead of passing a risk check. Nothing prevents or executes broker orders.
- Weekly review profit peaks reset per calendar year; losing streaks can span years. Agent journal entries are separate from weekly totals. Missing history, permission errors, and network failures must be resolved rather than guessed.
- CrewAI commentary is text only, with no MCP connection, token or tool capability. It is not the application’s optional weekly AI coach. LangChain's Runnable is a deterministic integration building block, not an autonomous trading agent.

## Tests

From this folder:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
```
Core tests use a fake transport (no production writes, accounts or paid model calls). Install both requirement files to run the real LangChain Runnable and CrewAI orchestration integration tests; CrewAI uses a local fake model. Tested with Python 3.13, LangChain Core 1.9.1 and CrewAI 1.15.50. Tests cover allowed calls, first strategy read, denial/malformed responses, explicit selection, warning boundaries, simulation inputs, missing facts, provider-data filtering and CrewAI orchestration. The application checkout additionally tests remembered OAuth registration, PKCE, refresh rotation, private file permissions, server binding, local deletion and the no-browser failure path. They do **not** certify a fresh hosted OAuth login or current Cursor/Claude client compatibility. Verify those with your own account before announcing a working integration.

## Publish on GitHub (Windows; no command line required)

1. Sign in to your GitHub account. Click **+ → New repository**. Suggested name: `trading-statistics-starter-kits`; choose **Public**. Description: “Read-only OAuth MCP starter kits for LangChain risk checks, CrewAI weekly reviews, Claude Code and Cursor.” Do not include account details.
2. Upload the **contents of this folder**, not the whole Trading Statistics app. Include README, LICENSE, the three examples, shared client and tests. Exclude virtual environments, private outputs and credentials. GitHub's browser uploader may omit dot-prefixed files; use **Add file → Create new file** to add the supplied `.gitignore`, Cursor config and Claude instruction at their documented paths if missing.
3. Check the published file list includes all three examples, both hidden configuration files and LICENSE. Add topics such as `mcp`, `langchain`, `crewai`, `claude-code`, `cursor`, `trading-journal`, `risk-management` and `oauth`.
4. Run one example against your account, then send the actual public GitHub URL so the website can link to it. Do not invent a repository URL or publish private results as “sample data.”

## Links

[Interactive demo](https://trading-statistic-reporting.ocarrat.com/demo) · [Agent tutorial](https://trading-statistic-reporting.ocarrat.com/agents/tutorial) · [Methodology](https://trading-statistic-reporting.ocarrat.com/methodology) · [Pricing](https://trading-statistic-reporting.ocarrat.com/pricing) · [Machine-readable guide](https://trading-statistic-reporting.ocarrat.com/llms-full.txt)

Advisory analytics only. No investment advice or guarantees. MIT licenses these example files, not the hosted service or your account data.
