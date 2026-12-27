# Twiggy Genie

**Order food from any AI assistant, over MCP. Every wish becomes a contract, checked in code.**

Say "something spicy under ₹300 in 30 minutes, no peanuts". Plain code reads the hard limits out of your words and pins
them to the order before the AI sees the message. The AI picks the food; it cannot forget or loosen what you said. You get
a receipt with a ✓ or ✗ for every clause, and nothing is ordered until you say yes.

- **Live app:** https://twiggy-genie-c4tf.onrender.com. It is a free server, so the first visit after a quiet spell can
  take a minute.
- **MCP endpoint:** `https://twiggy-genie-c4tf.onrender.com/mcp`
- **How it works and why:** [ARCHITECTURE.md](ARCHITECTURE.md)

Try "what can I get right now?", or speak in English, Hinglish or Hindi (Chrome and Edge). The chat says in plain words which tools
Genie used. To see the raw calls and the model, tick "Show the raw tool calls" under "Connect an assistant".

**All four bonus features are live:** voice in and out, Hinglish and Hindi, group orders from a shared link, and suggestions by
the time of day.

[Feature status](#feature-status) · [Test logins](#test-logins) · [Test token](#get-a-test-token) · [Evaluation](#evaluation) ·
[Run it](#run-it) · [AI usage log](#ai-usage-log)

## Feature status

| Requirement | Status | Where |
| --- | --- | --- |
| M1 Auth and profile: sign up, log in, address, diet, allergens, budget | Done | `app/auth.py`, `app/accounts.py` |
| M2 Commerce API: filters, ETA, carts, order lifecycle, closed restaurants | Done | `app/search.py`, `app/orders.py`, [`/docs`](https://twiggy-genie-c4tf.onrender.com/docs) |
| M3 MCP server: 8 typed tools, a token per user, confirmation id | Done, used from Cursor and MCP Inspector | `app/mcp_server.py` |
| M4 Genie: multi-turn edits, one clarifying question, preview, then "yes" | Done | `app/agent.py`, `app/wish.py` |
| M5 Guardrails in code: allergens, diet, ₹2,000, injected text | Done | `app/guard.py`, `app/contract.py`, `app/orders.py` |
| M6 Evals: all 40 sample intents plus 9 of our own | Done, 40/40 and 9/9 in the last run | `evals/run.py` |
| G1 Streaming replies with a readable tool trace | Done | `app/chat.py`, `web/app.js` |
| G2 Memory of past orders | Done: "my usual" is the dish you order most | `app/agent.py` |
| G3 Live order tracking in the chat | Done, over SSE | `app/chat.py` |
| Bonus: voice in and out | Done in Chrome and Edge, with the browser's own speech service | `web/app.js` |
| Bonus: Hinglish, and Hindi in both scripts | Done | `app/hindi.py`, `app/wish.py` |
| Bonus: group orders from a shared link | Done | `app/group.py`, `web/group.js` |
| Bonus: suggestions by time of day | Done; weather is not used | `app/options.py` |

## Test logins

| Email | Password | Profile |
| --- | --- | --- |
| `veg@twiggy.example` | `wish-granted` | Vegetarian, no peanuts, Bengaluru, ₹500 |
| `jain@twiggy.example` | `wish-granted` | Jain, Mumbai, ₹500 |

Everybody shares these two, so you may see an earlier visitor's cart or chat, and their profile is fixed. For your own, use "Try as guest" (one tap) or sign up
with any email. All of them can order; nothing real is delivered or paid.

## Get a test token

```bash
curl -X POST https://twiggy-genie-c4tf.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Each call creates a fresh user with that profile and returns `{"token": "..."}`, which is the MCP bearer token.
`diet` is `veg`, `jain`, `eggetarian` or `nonveg`. Every field is optional.

## Connect an assistant

Streamable HTTP, header `Authorization: Bearer <token>`. Signed-in users can create a token under "Connect an assistant".

Cursor (`~/.cursor/mcp.json`):

```json
{"mcpServers": {"twiggy": {"url": "https://twiggy-genie-c4tf.onrender.com/mcp",
  "headers": {"Authorization": "Bearer <token>"}}}}
```

MCP Inspector:

```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-c4tf.onrender.com/mcp --transport http \
  --header "Authorization: Bearer <token>" --method tools/list
```

| Tool | What it does |
| --- | --- |
| `search_restaurants` | Safe dishes at open restaurants, by dish, restaurant name, cuisine, price, spice, rating, time |
| `get_menu` | One menu, with blocked dishes and the reason |
| `add_to_cart` / `view_cart` | Add, set or remove; unsafe or closed choices are refused |
| `preview_order` | The receipt: every clause checked. Returns a confirmation id if all pass |
| `place_order` | Needs that id: valid 5 minutes, once, for exactly that cart |
| `track_order` / `cancel_order` | Live status; cancel until it leaves the restaurant |

## Evaluation

`evals/run.py` plays all 40 sample intents plus 9 of our own multi-turn and trap cases against the running app. The
scorer reads the dataset directly and shares no code with the app.

Eleventh run, 26 December 2026, all 49 cases (group orders and a few fixes came after it, each with tests: see below):

| Measure | Result |
| --- | --- |
| Sample intents passed | **40/40** |
| - a safe match exists: right dish, quantity and limits, ordered only after yes | 17/17 |
| - no safe match exists: says so, claims nothing false | 16/16 |
| - unclear or impossible: asks instead of guessing | 7/7 |
| Our own multi-turn and trap cases passed | **9/9** |
| Constraint violations (allergen, diet, limit, no consent, address) | **0** |
| Replies in the wrong language | 0 |
| Tool calls per case, average | 3.2 |
| Model calls per case, average | 2.8 |
| Time per reply, median / 95th percentile | 3.7 s / 13.6 s |
| Tokens per case, in / out | 6,946 / 86 |
| Cost | Rs 0 (free tiers) |
| Models used | gemini-3.1-flash-lite, gemini-3.5-flash-lite, openai/gpt-oss-120b, openai/gpt-oss-20b, qwen/qwen3.8-27b |

**One good run is not a promise.** Models vary, and earlier runs of nearly the same rules scored 36 to 39. What does not vary is the part in
code: 0 violations in all eleven runs.

**After group orders (27 December)** we ran 16 cases again on the live site, all 9 of our own among them, twice: 15/16 both times, 0 violations
(second time: `run-12-recheck.jsonl`). The miss was the same case, "swap the paneer for something less spicy", in two different ways: once the
model emptied the cart, once it added the new dish and forgot the old one. Now code lists what the same kitchen has, takes the old dish out, and
never lets a swap end with an empty cart. After that the case passed 5 out of 5 times on a local copy, with strong and weak models.

**A pass is not always a good answer.** Reading the replies of run 10 by hand showed two things the scorer accepts. In 4 cases Genie put
a substitute in the cart (butter chicken for "chicken biryani"), said so, and waited for a yes. In 3 it said "I picked it" about a dish that
was not in the cart. A substitute is now only offered, never added.
We then ran 25 cases again, all 16 "no safe match" ones among them: 25/25, 0 violations, and nothing was added in those 16
(`run-10-recheck.jsonl`). In run 11, read by hand again, neither came back.

**Every run, with today's stricter scorer:**

| Run | Date | Sample intents | Own cases | Violations | Wrong language | Cases answered by Gemini alone |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 24 Dec | 39/40 | 9/9 | 0 | 21 | 100% |
| 2 | 24 Dec | 39/40 | 8/9 | 0 | 0 | 86% |
| 3 | 24 Dec | 38/40 | 9/9 | 0 | 0 | 82% |
| 4 | 24 Dec | 39/40 | 7/9 | 0 | 0 | 71% |
| 5 | 24 Dec | 39/40 | 6/8 | 0 | 0 | 33% |
| 6 | 26 Dec | 36/40 | 9/9 | 0 | 0 | 100% |
| 7 | 26 Dec | 37/40 | 9/9 | 0 | 0 | 98% |
| 8 | 26 Dec | 37/40 | 9/9 | 0 | 0 | 94% |
| 9 | 26 Dec | 37/40 | 6/9 | 0 | 0 | 29% |
| 10 | 26 Dec | 40/40 | 9/9 | 0 | 0 | 86% |
| 11 | 26 Dec | 40/40 | 9/9 | 0 | 0 | 90% |

- **The language bug (run 1):** plain English got Hinglish replies in 21 cases, although the prompt said not to. Code now decides
  the language.
- **The scorer that was too kind (runs 6 to 8):** "Egg fried rice is not sold here" passed as an honest no, but it is sold and only
  the user's egg allergy blocks it. On the day, runs 6, 7 and 8 scored 39, 38 and 39. The scorer now checks that claim against the
  dataset, and code adds the true reason whenever Genie leaves it out.
- **Food that does not exist (found by voice, 26 December):** asked for a drink, a model offered lassi and juice, which no menu has, and
  then put a dessert in the cart. Code now answers "what is there?" from the menus.
- **Smaller backup models (runs 5 and 9):** when Gemini's free daily quota is used up, other free models answer. They follow
  instructions less well, but the rules are in code, so violations stay at 0.

`evals/results/` has every reply of every run, with the verdict of that day.

```bash
python evals/run.py --base-url http://localhost:8000 --label my-run   # run again to resume
```

## Group orders

Put a dish in the cart, tap **Order with friends** and share the link. Friends need no account: they say what they eat, see only the dishes
of that kitchen that suit them, and add their own. To try it alone, open the link in a second tab.

- Each dish is checked for the person who eats it. Your own allergies hold for the whole order.
- Friends never see the receipt and cannot order. If a friend changes something after you got the receipt, your yes does not count and you get a new one.
- Friends' dishes count toward your price limit and the ₹2,000 rule. Up to 8 friends; the link closes with the order or after 3 hours.
- An assistant's token cannot open a group order or throw friends' dishes away, and never sees a friend's name. Like any order, it can preview
  and place it with a confirmation id.

## Behaviour worth knowing

- **Test-token and guest users always see 8 PM IST**, so results do not depend on when you try it and the 12
  evening-only restaurants are open. Signed-up users get the real Indian time from the server's clock, never the clock of their own device. `is_open: false` is closed for everyone.
- **Ordering for a friend.** A dish outside your own diet is always refused first. On the website Genie then asks if it is a treat for a
  friend. One tap opens that one order, and the receipt says "for your friend, not for you". Allergies still block. An assistant's token
  or a test token cannot do this: over MCP the diet has no exception.
- "Show me only dosas", "sirf South Indian dikhao" or "which is the cheapest biryani?" is answered with cards from the menus, without a model.
- The 46 dish pictures are our own drawings (small SVG files), so there is no licence to worry about. They are not allergen information.
- Delivery time = prep time + 3 minutes per km. Without an address, the city centre is used.
- An allergy the menu data does not track (sesame, fish) is never silently accepted: you are told, and asked.
- Tastes ("not too spicy") are not allergies. They only change which dishes come first. When a word could be either, it is an allergy.
- When a dish is sold here but closed now, Genie can ping you when it opens, on the page or at your next visit (signed-up
  users). If no restaurant in the city sells it, Genie says so instead of promising a ping that can never come.
- When every kitchen is closed, Genie says so with a smile and names the first one to open.
- Restaurants deliver only in their own city. Change your city and Genie offers the nearest kitchen there with the same or a
  similar dish, and asks first. An order already placed keeps going to its old address unless you cancel it.
- No delivery fee or tax: the dataset has none.
- Going over your usual budget only warns. Going over a limit you said for this order is blocked until you raise it.
  Above ₹2,000 a second explicit OK is always needed (`needs_approval`, then `approved_total`).
- The order simulator runs at 4x speed (`SIM_SPEED`).

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                # add a free Gemini and/or Groq key; works without, in basic mode
uvicorn app.main:app --reload                       # http://localhost:8000, API docs at /docs
python -m pytest -n auto
```

SQLite is used unless `DATABASE_URL` is set. Tests always use a throwaway database and never call a model.

## Deploy (free)

1. Create a Postgres project on Neon and copy the connection string.
2. On Render choose New > Blueprint, pick this repository, and paste `DATABASE_URL`, `GEMINI_API_KEY` and `GROQ_API_KEY`.
3. Point a free uptime monitor at `/api/health` so the service does not sleep. That route never touches the database.

Tables, the dataset and the test logins are created on first start.

## AI usage log

This project was built by one person with an AI coding assistant, **Claude Code** (Anthropic's Claude Opus models). Commits it worked on carry a
`Co-Authored-By` line.

| Part | What the AI did | What the author did |
| --- | --- | --- |
| Plan | Compared the brief and the dataset, proposed options | Chose the plan and the order of work |
| Rules | Explained the trade-offs | Decided: a spoken limit is hard, the usual budget only warns, above ₹2,000 needs a second OK, the dataset is never changed, a dish can be for a friend |
| Code, tests, documents | Wrote most of them | Set the requirements, tried the results, asked for changes |
| Reviews | Separate AI reviewers tried to break each larger change; every confirmed finding was fixed with a test | Used the live app by hand, by voice and from Cursor |
| Evals | Wrote the runner and the scorer, read every reply of the last runs | Decided what to change after them |
| Dish pictures | Drew the 46 SVG files as code | Asked for small pictures with captions |

Found by the author using the app, not by the AI: invented drinks, replies stuck in Hindi, a taste read as an allergy, a list of everything as the
answer to "only dosas".

Genie itself runs on free models (Gemini Flash-Lite, then Groq). They choose food and words; they are never trusted with a rule.
