# Architecture

```
Genie web app (next) ----\
Cursor, Inspector, tests -+--> /mcp  (mcp_server.py)  --\
REST clients ----------------> /api  (api.py)        ----> search.py, orders.py --> guard.py
                                                                  |
                                                          Postgres + in-memory catalogue
```

`mcp_server.py` and `api.py` only translate. Rules live below them, so no door can skip one.

## Why the confirmation id lives in code

A prompt can ask a model to confirm; it cannot make it. `place_order` therefore requires an id
that only `preview_order` creates. The id is:

- tied to one user and to a hash of the cart, prices, total, address, order rules and profile;
- valid for 5 minutes, once; claimed with a conditional `UPDATE` so parallel calls cannot reuse it;
- replaced by any newer preview.

**Limit of this design:** over MCP the server cannot tell whether a human agreed. An outside
assistant could call preview and then place by itself. The id proves the order was checked and
summarised, not that a person said yes.

## Guardrails

- Diet and allergens are checked when searching, adding, previewing and placing.
- Allergies named during a conversation stay on the cart until the order is placed.
- An allergy the data does not track (sesame, fish) is refused, not guessed.
- Restaurant descriptions are never returned by any API or tool, and no tool can change the
  delivery address. Injected text therefore has no path to a model. This does not depend on
  spotting the injection.
- A limit supplied by a model can add a check, never remove the budget or large-order checks.

## Other choices

- **Order status is computed from timestamps**, so a sleeping free server loses nothing.
- **The catalogue is cached in memory** because it never changes; only user data hits the database.
- **Passwords use scrypt; tokens are random and stored hashed.**
