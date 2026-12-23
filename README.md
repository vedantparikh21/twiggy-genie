# Twiggy Genie

Order food from any AI assistant, over MCP, with the safety rules enforced in code.

**Built so far:** Commerce REST API, order simulator, MCP server, guardrails, tests.
**Not built yet:** the Genie web app and the LLM evals.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
python -m pytest
```

API docs are at http://localhost:8000/docs. SQLite is used unless `DATABASE_URL` is set.

## Get a test token

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Each call creates a fresh user. The returned token is the MCP bearer token.

## Connect an assistant

Endpoint: `/mcp` (Streamable HTTP), header `Authorization: Bearer <token>`.

Cursor (`~/.cursor/mcp.json`):

```json
{"mcpServers": {"twiggy": {"url": "http://localhost:8000/mcp",
  "headers": {"Authorization": "Bearer <token>"}}}}
```

MCP Inspector: `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL and header.

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`,
`place_order`, `track_order`, `cancel_order`.

## Behaviour worth knowing

- **Test-token users always see 8 PM IST**, so results do not depend on when tests run.
  Signed-up users get the real time. `is_open: false` restaurants are closed for everyone.
- Delivery time = prep time + 3 minutes per km. Without an address, the city centre is used.
- No delivery fee or tax: the dataset has none.
- A total above the profile budget, or above Rs 2,000, needs a second `preview_order`
  call with `approved_total`.
- The order simulator runs at 4x speed (`SIM_SPEED`).

## Deploy (free)

1. Create a Postgres project on Neon and copy the connection string.
2. On Render, choose New > Blueprint and pick this repository.
3. Paste the connection string as `DATABASE_URL`.
4. Point a free uptime monitor at `/api/health` so the service does not sleep.

The dataset is loaded on first start.
