# Status (handoff notes)

Deadline: 26 Dec 2026, 11:59 PM IST. The live link must stay up until 31 Jan 2027.

## Done
- Commerce API, 8 MCP tools, accounts, eval tokens, guardrails, confirmation ids
- Genie: wish reader, model chain with failover, basic mode, receipts, live tracking, web app
- Voice input and output (browser built-in), English, Hinglish and Devanagari wishes
- Evals: `evals/run.py`, results in `evals/results/`
- An adversarial review: 4 reviewers, 4 skeptics, 31 confirmed findings, fixed with regression tests
- Checked with the official MCP Inspector (against a local server) and on Neon Postgres (temporary branch, since deleted)

## Next
1. Deploy on Render, put the address in `README.md`, try it in MCP Inspector and Cursor
2. Point a free uptime monitor at `/api/health`
3. Try voice with a real microphone, in Chrome
4. Bonus, only if there is time: group ordering

## Rules of the repo
- Safety logic goes in `guard.py`, `contract.py` or `orders.py`, never only in a prompt.
- Run `python -m pytest -n auto` before every commit.

## Problems hit (for the walkthrough)
- **Wrong language.** Genie answered plain English in Hinglish in 21 of 49 eval cases, although the prompt said not to.
  Now `wish.language()` decides in code and the prompt only states the answer.
- **An allergy that vanished.** "मूंगफली" or "peanut allergy" in a profile did not block peanut dishes: the reader kept only
  Latin letters and exact words. Now every phrase is searched for known allergens and unknown words are kept, never dropped.
- **"Yes" to the wrong question.** "Shall I also add a coffee?" "Yes" placed the order. Now a typed yes counts only if Genie's
  last question was about the order. The receipt's button always counts.
- **A receipt that stayed armed.** If a turn crashed after "no wait", a later "ok" could still order. The receipt is now
  disarmed in the database before anything else happens.
- **A model that asked instead of acting.** "Jain food, gluten free" sometimes got "which cuisine?". A prompt rule did not hold,
  and one free model even ignored the API's "must call a tool" setting. Now code decides when there is enough to act on, and a
  model that only talks is skipped for the next one.
- **A scorer that was too kind.** A Genie that did nothing would have passed 23 of 40 cases. "Honest no" now requires a real
  search and a real refusal.
- **Lost items.** Four parallel adds on SQLite kept one dish. Changes to a cart now take turns.
