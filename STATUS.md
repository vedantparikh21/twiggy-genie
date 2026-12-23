# Status (handoff notes for Claude, Codex or Vedant)

Deadline: 26 Dec 2026, 11:59 PM IST. Live link must stay up until 31 Jan 2027.

## Done
- Dataset seeding, auth, profile, eval token endpoint
- Commerce API: search with filters and ETA, menus, cart, preview, place, track, cancel
- Guardrails and confirmation flow
- MCP server: 8 tools, bearer auth, tested with the official client (both protocol modes)
- 45 tests, run on SQLite and Postgres

## Next
1. Deploy (Neon + Render) and try the live URL in MCP Inspector
2. Genie web app: streaming chat, visible tool calls, live cart, receipt card, Confirm button.
   The model must not get `place_order`; only the Confirm action or a plain "yes" calls it,
   and only the server sets `approved_total`.
3. `evals/run.py`: all 40 intents, paced for free rate limits, resumable
4. Signup/login screens, order tracking pushed over SSE
5. Bonus: voice, Hinglish, group order

## Rules of the repo
- Safety logic goes in `guard.py` / `orders.py`, never only in a prompt.
- Run `python -m pytest` before every commit.

## Problems hit (for the walkthrough)
- A large `max_total` passed by a model used to skip the budget approval.
- Two previews of one cart could have produced two orders.
- Changing the profile budget did not invalidate an earlier preview.
