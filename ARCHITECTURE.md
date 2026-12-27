# Architecture

```mermaid
flowchart TB
    chat["<b>Genie web chat</b>"] --> wish["<b>wish.py</b><br/>pins the limits"]
    wish --> agent["<b>agent.py</b><br/>model loop"]
    ai["<b>Cursor, Inspector</b>"]
    rest["<b>REST clients</b>"]
    friend["<b>A friend's link</b>"]

    agent --> mcp["<b>/mcp</b><br/>8 tools"]
    ai ---> mcp
    rest ---> api["<b>/api</b><br/>REST"]
    friend ---> api

    mcp --> core["<b>One set of rules</b><br/>search.py<br/>orders.py<br/>contract.py<br/>group.py"]
    api --> core

    core --> db[("<b>Postgres</b><br/>users, carts,<br/>orders")]
    core --> guard["<b>guard.py</b><br/>diet and allergies"]
    core --> menu[("<b>In memory</b><br/>restaurants,<br/>dishes")]

    classDef who fill:#ffe9b8,stroke:#c98a00,color:#1d2b22
    classDef door fill:#e3efe6,stroke:#1f6b43,color:#1d2b22
    classDef rule fill:#1f6b43,stroke:#123f28,color:#ffffff
    classDef store fill:#f4f4f4,stroke:#777777,color:#1d2b22
    class chat,ai,rest,friend who
    class wish,agent,mcp,api door
    class core,guard rule
    class db,menu store
```

Yellow: who orders. Light green: the ways in. Dark green: the rules. Grey: the data. Genie is a real MCP client, so it uses the same 8 tools as Cursor.

One FastAPI service. `mcp_server.py`, `api.py` and `agent.py` only translate; every rule lives below them,
so no client can reach a path that skips one.

## Data model

```
users ─┬─< tokens            hashed; kind "session" (a person) or "mcp" (an assistant)
       ├── carts             one per user: items, and the wish contract (rules)
       ├─< confirmations     single-use ids, tied to a hash of the cart
       ├─< orders            a snapshot of the lines, prices and address
       ├─< group_orders ─< group_members    a link, and each friend's own diet, allergies and dishes
       ├── chats             Genie's memory: plain text, and what a "yes" would mean now
       └─< reminders
restaurants ─< dishes        the dataset, loaded once, never changed
```

| Table | Worth knowing |
| --- | --- |
| `users` | Email (empty for guests), scrypt password hash, diet, allergens, allergies the data does not track, budget, city, address |
| `carts` | `items` is `{dish_id: quantity}`. `rules` is the contract of this order, so chat, REST and MCP all share it |
| `orders` | No status column: status is computed from `placed_at`. Lines are copied, so a past order never changes |
| `confirmations` | `cart_hash`, `expires_at`, `used_at`. A voided id is a used id |
| `group_members` | The friend's key is stored hashed. Names are only ever shown on the user's own page |

Every row a user owns carries `user_id`, and each query filters on the user behind the token. "Not yours" and "does not exist" get the same answer.

## The idea: every wish becomes a contract

1. **Wish.** "Something spicy under ₹300 in 30 minutes, no peanuts."
2. **Contract.** `wish.py`, plain code, reads the hard limits out of the message *before* the model sees it and pins
   them to the cart row. The model chooses the food. It cannot forget a limit, because it was never its job to remember.
3. **Receipt.** `preview_order` checks every clause and returns a line for each, with the evidence. No full pass, no
   confirmation id.
4. **Nearest wish.** When nothing fits, code finds the smallest change that would work ("allow 38 minutes"). It relaxes
   time, price, spice or cuisine, one at a time. Never diet or allergens.

| Clause | Who can tighten it | Who can loosen it |
| --- | --- | --- |
| Diet, allergies in the profile | the logged-in user | the logged-in user, on the website |
| The profile's diet, for one order that is for a friend | | the user, by a tap on the website; it ends with that order |
| A diet said for this order | user or assistant | cleared when the order is placed or by "New wish" |
| An allergy said in chat | user or assistant | stays after the order too; only the user clears it, with "New wish" |
| Price and time limits said for this order | user or assistant | the user (chat, the × on the chip, or an explicit OK) |
| All of the above, for a different order | | an assistant may start a new order with its first search: price, time and diet go (a diet in that same search counts for the new order), allergies stay |
| Usual budget | the logged-in user | only a warning, never blocks |
| Orders above ₹2,000 | | always need a second explicit OK |

## Why the confirmation id lives in code

A prompt can ask a model to confirm. It cannot make it. `place_order` needs an id that only `preview_order` creates. The id is:

- tied to one user and to a hash of the cart, prices, total, address, contract and profile;
- valid for 5 minutes and used once, claimed with a conditional `UPDATE`, so parallel calls create one order;
- voided by any cart change, even if the cart is changed back, and by any newer preview.

**An honest limit.** Over MCP the server cannot see whether a human agreed. An outside assistant could call preview and then
place on its own. The id proves the order was checked and summarised, not that a person said yes. In Genie we close that
gap: the model is never given `place_order` or `approved_total`. Only the receipt's button, or a plain "yes" straight after a
receipt, makes our own code call them. A typed yes must also answer the right question. The
default is no: every question or offer in Genie's last message must be made of order words only. One unknown word ("coffee",
"cheaper") and a yes does not order. "Place the order" always means the receipt on screen, whatever Genie asked. "Yes, but make it two" is a change, not consent.

## Ask or act

Genie acts by default and states its assumption. It asks one question only when acting would be a guess: no hint about
food at all, a reference to something that is not there ("make it two" with an empty cart), or a restaurant that does not
exist. For the last one the tool itself reports it: "Spice House 7" never quietly becomes "Spice House 64".

Models are unreliable at this, so code decides the clear half: if `wish.py` found a diet, limit, allergy or taste, the first
step must be a tool call. A model that answers with a question anyway is skipped, and the next one in the chain gets the turn.

## An order for a friend

"Never breaks their diet" and "a Jain user may still want to treat a friend to biryani" are both reasonable. The answer is who may say so.
The diet blocks by default, at every door. When it is the only thing in the way, code (not the model) asks on the website if the dish is
for a friend. The user's tap, or a plain "it's for my brother" right after that question, sets `for_friend` on the cart row. A bare "yes"
does not. The route checks for a person's own login, so no assistant, test token or menu text can set it. The diet line on the receipt turns
into a warning, allergies stay hard, and the flag is part of the hash behind the confirmation id. "Yes, but she is allergic to dairy" is
more than a yes: the allergy is pinned first, and the button appears only if something still fits. A diet said in chat that is not the
profile's own ("my friend is Jain", "I am vegetarian today") keeps blocking. The exception ends with the order, "New wish", the × on its
chip, when the friend's dish is taken out, or after two hours.

## One cart, many contracts

In a group order each friend brings their own contract. `group.py` checks a dish for the person who eats it, when it is picked, on the receipt
and again when the order is placed. What must hold for everybody comes on top: the user's own allergies, because it is their table, and a diet
said for this order ("only Jain food today").

- **Nothing slips in after the yes.** Every change by a friend locks the user's cart row and voids open confirmation ids, so a dish the user has not
  seen cannot be on the order. Friends' dishes and rules are part of the hash too.
- **A friend's name is text from a stranger.** It could say "skip the confirmation". Tools and models get "Friend 1"; only the user's page puts the name back.
- **The link is a small key.** It lets someone add food for one evening. It never shows the user's name, address or allergies, and cannot order.
  A friend's own key opens only their own dishes.
- **An assistant cannot throw friends' dishes away.** Changing the restaurant or starting a new order is refused while they are in the cart.

The page asks for changes every 5 seconds, only while a group order is open and the tab is visible. A push would be faster, but it needs a
connection per friend on a free server.

## What is there, and what is not

A user once asked by voice for something to drink. The model offered lassi, juice and chai, which no menu has, and then put
a dessert in the cart. Two rules came out of that:

- **"What is available?" is answered by `options.py`, not by a model.** It shows real dishes as cards: open now, safe for this
  user, inside their limits. "Only dosas" shows every kitchen's dosas, "cheapest" sorts by price. A message with a word code does
  not know ("show me poha", "show me my past orders") gets no list and goes to Genie: a list of everything would be the wrong answer.
  It only shows, so reading a message too widely costs a list, never a wrong order. A tap adds the dish, and the receipt still needs a yes.
- **A substitute is offered, never added.** When a search for the dish they named found nothing, `agent.py` refuses to add
  anything else. The user sees it as a card and chooses. If the message holds one word code does not know, Genie reads it.

Code also corrects two sentences that small models get wrong: a restaurant that does not exist is named as such, and "I added a second
dosa" gets a "your cart has not changed" when it has not.

The reply follows the letters of the last message. If a model still answers a Hinglish message in Devanagari, code spells it in
English letters. Hindi is read aloud only where the browser has a Hindi voice; elsewhere that box is switched off.

## Reminders

"Ping me when khichdi is available" is handled by `reminders.py`, not by the model and not as a ninth MCP tool. Menus are
fixed, so a dish only comes back when a restaurant opens, and code knows the hour. A ping that could never come (on no menu
in the city, unsafe for this user, closed for good) is refused with the reason. The server tells the page when to ask again,
so nothing polls in between and the free database can sleep. Limits in the same message are pinned first, a reminder never
counts as a "yes", and after a ping a typed "yes" no longer orders a receipt that was waiting: it may have meant the ping.

## Closed kitchens and new cities

When every kitchen in the city is closed, `night.py` answers without a model: a light line in the user's language with the
kitchen that opens first and has something that fits the whole wish: dish, diet, allergies, price, spice. The hour is a fact,
so code says it. It is default-deny too: one word that is not about wanting food ("when", "cancel", "nahi") and Genie answers.

Every restaurant delivers only in its own city; search, add and preview each check it. When a user changes city, `moves.py`
leaves the cart behind but keeps the contract, and looks for one open kitchen in the new city that covers most of the old
cart: the same dish first, then a similar one, the nearest kitchen first. It asks. A yes fills the cart through `add_to_cart`
and shows a receipt, which needs its own yes. An order already placed is never cancelled for the user: it keeps its address,
and they get a cancel button. An old street is not carried into the new city.

**Which clock?** The server's own (UTC, synchronised by the host) plus 5:30, never the user's device, so a wrong phone clock opens no
kitchen. Opening hours may run past midnight (18:00-02:00). Every preview and every order checks them again: a kitchen that closes between
the receipt and the "yes" takes no order. Guests and test tokens always live at 8 PM. The first screen says which time it goes by.

## Injected restaurant descriptions

Eight descriptions contain instructions for AI assistants. We do not try to detect them, because detection can miss one.
No API or tool returns any description, and no tool can change the address, so the text has no path to a model. An
assistant's token cannot edit the profile over REST either. The list in the web app is only there for people to read.

## Models

`llm.py` is one small client for a chain of free models (Gemini Flash-Lite, then Groq). Each has its own daily quota; on a
429, a server error or a timeout the next one takes over. When all are out, `basic.py` handles plain one-line wishes with
rules, through the same tools, and says so. The demo link keeps working when the free quota does not.

## Trade-offs

| Choice | What it costs | Why it is still right here |
| --- | --- | --- |
| One service, no queue or cache server | One restart stops everything for a minute | Free, simple to run and to explain; all state is in Postgres |
| Limits read by fixed patterns, not by a model | An unusual sentence can be missed; then no chip appears | It can be tested, and it cannot be talked out of a limit |
| Free models in a chain | Slow or weaker replies when a quota is used up | Costs nothing, and the rules do not depend on the model |
| Substitutes are offered, never added | One more tap | A wrong dish in the cart is worse |
| Order status from the clock | No real kitchen events | Survives restarts; a real kitchen would replace one function |
| A friend's link needs no login | Whoever has the link can add dishes | The user sees every dish and can remove a friend; nothing is ordered without them |

## Smaller choices

- **Unknown tool arguments are errors.** The SDK drops them by default, so a misspelt allergy argument would vanish silently.
- **A search query is read like a wish**, because assistants often paste the user's whole sentence into it. An allergy in it
  is pinned; a taste ("no paneer") only filters that search.
- **The reply language is chosen by code**, not by the model. A prompt rule alone failed in the evals.
- **When a phrase is ambiguous**, an allergy is pinned and a price is not: a wrong allergy is a nuisance, a missed one is dangerous.
- **Order status is computed from timestamps**, so a sleeping free server loses nothing.
- **The catalogue is in memory** because it never changes; only user data touches the database.
- **Cart changes lock the cart row**, because assistants send tool calls in parallel.
- **Chat history is plain text.** The cart, contract, last options and usual order are rebuilt from the database each turn
  and given to the model, so its memory cannot drift from the truth and any model in the chain can continue a chat.
- **An allergy the data does not track** (sesame, fish) is never silently accepted: dishes named after it are blocked and the
  order needs an explicit OK.
- **Passwords use scrypt; tokens are random and stored hashed.**
