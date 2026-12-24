# Status (handoff notes)

Deadline: 26 Dec 2026, 11:59 PM IST. The live link must stay up until 31 Jan 2027.

## Done
- Commerce API, 8 MCP tools, accounts, eval tokens, guardrails, confirmation ids
- Genie: wish reader, model chain with failover, basic mode, receipts, live tracking, web app
- Voice input and output (browser built-in), English, Hinglish and Devanagari wishes
- Evals: `evals/run.py`, results in `evals/results/`
- An adversarial review: 4 reviewers, 4 skeptics, 31 confirmed findings, fixed with regression tests
- A second review, with a clean-copy deploy rehearsal: 21 confirmed findings, fixed with regression tests
- A third look at only those fixes: 16 confirmed findings (several caused by the fixes), fixed with regression tests
- Tastes in the profile, reminders for closed dishes, and a review of both: every finding fixed with regression tests
- Checked with the official MCP Inspector (against a local server) and on Neon Postgres (temporary branch, since deleted)

## Next
1. Live at https://twiggy-genie-c4tf.onrender.com (every push to `main` deploys). Try it in Cursor
2. One full eval run on the final code, once the free quotas are back
3. Point a free uptime monitor at `/api/health`
4. Try voice with a real microphone, in Chrome
5. Bonus, only if there is time: group ordering

## Rules of the repo
- Safety logic goes in `guard.py`, `contract.py` or `orders.py`, never only in a prompt.
- Run `python -m pytest -n auto` before every commit.

## Problems hit (for the walkthrough)
- **Wrong language.** Genie answered plain English in Hinglish in 21 of 49 eval cases, although the prompt said not to.
  Now `wish.language()` decides in code and the prompt only states the answer.
- **An allergy that vanished.** "मूंगफली" or "peanut allergy" in a profile did not block peanut dishes: the reader kept only
  Latin letters and exact words. Now every phrase is searched for known allergens and unknown words are kept, never dropped.
- **"Yes" to the wrong question.** "Shall I also add a coffee?" "Yes" placed the order. The first fix listed the bad questions and
  the next two reviews found more it missed. So it was turned around: every word of Genie's question must be on a short list of
  order words. One unknown word ("coffee") and a typed yes does not order. The receipt's button always counts.
- **A fix that broke safety.** "Different order, jain please": the flag that starts a new order also erased the diet just given
  for it, and chicken went in. The reset now happens in the first search, before that search's own words are pinned.
- **A receipt that stayed armed.** If a turn crashed after "no wait", a later "ok" could still order. The receipt is now
  disarmed in the database before anything else happens.
- **A model that asked instead of acting.** "Jain food, gluten free" sometimes got "which cuisine?". A prompt rule did not hold,
  and one free model even ignored the API's "must call a tool" setting. Now code decides when there is enough to act on, and a
  model that only talks is skipped for the next one.
- **A scorer that was too kind.** A Genie that did nothing would have passed 23 of 40 cases. "Honest no" now requires a real
  search and a real refusal.
- **Said, but not done.** In the fourth eval run a backup model said "I picked the khichdi, say yes" without adding it, and
  another turned "make it two" into three. Now code checks the cart when Genie says it picked something, and reads "make it
  two" as two in all.
- **A taste treated as an allergy, then the reverse.** "Not allergy but not too spicy" in the allergy box became an allergy nobody
  could verify. The first fix cut out taste phrases, and a review showed it also cut "I love fish but it gives me a rash". Now
  an entry is a taste only if every word in it is a taste word; anything else stays an allergy.
- **A list that lost its first half.** Reading "chicken allergy" broke "egg and chicken allergy": the egg was dropped. Three reviews had
  each found a few such sentences, so now a test tries every pair of foods in every sentence shape. It found two more kinds at once.
- **Lost items.** Four parallel adds on SQLite kept one dish. Changes to a cart now take turns.
