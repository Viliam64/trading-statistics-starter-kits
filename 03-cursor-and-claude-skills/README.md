# Cursor and Claude Code: Trading Statistics MCP
Use current releases supporting remote HTTP MCP and OAuth. Your assistant subscription/provider charges are separate from Trading Statistics Pro.

1. Open https://trading-statistic-reporting.ocarrat.com/agents and select **Read-only**. Copy its connection address; do not use the public discovery address.
2. **Cursor:** merge the `trading-statistics` entry from `.cursor/mcp.json` into your project's `.cursor/mcp.json` (do not overwrite existing servers). Replace `REPLACE_WITH_READ_ONLY_CONNECTION_URL` with your copied address, then use Cursor's MCP settings to connect and approve browser OAuth. No token goes in this file.
3. **Claude Code:** run `claude mcp add --transport http trading-statistics "YOUR_COPIED_READ_ONLY_URL"`, then open Claude Code, run `/mcp` and complete authentication. Copy `.claude/skills/trading-review/SKILL.md` into your own project's same folder. This is a prompt instruction, not a security boundary; the server checks access.
4. Ask: **"List my strategies, then ask which one to review. Do not change any records."**
5. Ask: **"Review the selected strategy for year 2026, week 48. Explain adherence and losing streaks using get_weekly_review."**
6. Ask: **"For the selected strategy in 2026, calculate risk of ruin with 1% risk per trade, a 50% starting-equity loss threshold, 100 trades, seed 42, and the risk curve. Explain assumptions."**
7. Ask: **"Run a 52-week Monte Carlo for the selected strategy using starting equity 25000 in my account currency, history year 2026, 1000 simulations and seed 42. Do not confuse peak drawdown with starting-equity loss."**

The last example amount is synthetic: replace it with your explicit input. Pro is required for review and simulations. Never put tokens in configurations. Removing a server locally is not grant revocation: use your account's Agent Connections controls to revoke access. Service keys are not a replacement for interactive OAuth. If the client does not support this provider's OAuth flow, use the Python examples rather than pasting credentials. For scheduled LangChain/CrewAI scripts, the shared Python helper supports opt-in `--remember` renewal; access still expires or can be revoked, and Pro/ownership checks apply on every call.
