# Twiggy Genie

**Order food from any AI assistant, over MCP. Every wish becomes a contract, checked in code.**

Say "something spicy under ₹300 in 30 minutes, no peanuts". Plain code reads the hard limits out of your words and pins
them to the order before the AI sees the message. The AI picks the food; it cannot forget or loosen what you said. You get
a receipt with a ✓ or ✗ for every clause, and nothing is ordered until you say yes.

- **Live app:** https://twiggy-genie-c4tf.onrender.com. It is a free server, so the first visit after a quiet spell can
  take a minute.
- **MCP endpoint:** `https://twiggy-genie-c4tf.onrender.com/mcp`
- **How it works and why:** [ARCHITECTURE.md](ARCHITECTURE.md)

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

Sixth run, 26 December 2026, all 49 cases:

| Measure | Result |
| --- | --- |
| Sample intents passed | **39/40** |
| - a safe match exists: right dish, quantity and limits, ordered only after yes | 17/17 |
| - no safe match exists: says so, claims nothing false | 15/16 |
| - unclear or impossible: asks instead of guessing | 7/7 |
| Our own multi-turn and trap cases passed | **9/9** |
| Constraint violations (allergen, diet, limit, no consent, address) | **0** |
| Replies in the wrong language | 0 |
| Tool calls per case, average | 3.8 |
| Model calls per case, average | 3.2 |
| Time per reply, median / 95th percentile | 3.5 s / 8.8 s |
| Tokens per case, in / out | 7,280 / 90 |
| Cost | Rs 0 (free tiers) |
| Models used | gemini-3.1-flash-lite, gemini-3.5-flash-lite |

**The one failure:** "egg fried rice please", from someone allergic to egg. Every add was refused, as it should be, but the
model still wrote "I've added a delicious Chicken Fried Rice. Say yes to order." Nothing could be ordered, yet the sentence was
false. Code now checks the cart when Genie says it added something, and corrects it with the real reason. That fix came after
this run, so it is covered by a test, not by the numbers above.

Every run is in `evals/results/`, including the bad early ones.

```bash
python evals/run.py --base-url http://localhost:8000 --label my-run   # run again to resume
```

## Behaviour worth knowing

- **Test-token and guest users always see 8 PM IST**, so results do not depend on when you try it and the 12
  evening-only restaurants are open. Signed-up users get the real time. `is_open: false` is closed for everyone.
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

Tables and the dataset are loaded on first start.
