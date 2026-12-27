// The page behind a "Order with friends" link. A friend needs no account: the link lets them in, their key opens only their own dishes.
const code = location.pathname.split("/")[2];
const saved = "friend:" + code;
let key = null, last = "", timer = 0, saving = false, joining = false, changes = 0, offline = false;
try { key = localStorage.getItem(saved); } catch (e) { /* storage may be blocked: then the key lives as long as this page */ }
function remember(value) {
  key = value;
  try { value ? localStorage.setItem(saved, value) : localStorage.removeItem(saved); } catch (e) { /* fine */ }
}

async function call(path = "", body) {
  const response = await fetch(`/api/join/${encodeURIComponent(code)}${path}`, {
    method: body ? "POST" : "GET", body: body && JSON.stringify(body),
    headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...(key ? { "X-Friend-Key": key } : {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(errorText(data)), { status: response.status });
  return data;
}

$("join-fields").append(dietField("veg"), ...allergyFields());
$("join").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target, data = new FormData(form), error = form.querySelector(".error");
  const name = data.get("name").trim();
  error.textContent = name ? "" : "Please type your name.";
  if (!name || joining) return;
  joining = true;  // a double tap must not join twice
  try {
    remember((await call("", { name, diet: data.get("diet"), allergens: readAllergies(data) })).key);
    $("problem").textContent = "";
    await refresh();
  } catch (e) { error.textContent = e.message; }
  joining = false;
};

async function choose(dish_id, quantity) {
  if (saving) return;  // one change at a time, so no tap is lost
  saving = true; changes++;
  document.querySelectorAll(".stepper button").forEach((b) => { b.disabled = true; });
  const pressed = document.activeElement?.ariaLabel;
  $("problem").textContent = "";
  last = "";  // draw again in any case, so the buttons wake up
  try { const g = await call("/items", { dish_id, quantity }); changes++; show(g); } catch (e) {
    offline = !e.status;
    $("problem").textContent = offline ? "No connection. Please try again." : e.message;
    await refresh(true);
  }
  saving = false;
  const buttons = [...document.querySelectorAll(".stepper button")];  // the keyboard stays at the same dish
  (buttons.find((b) => b.ariaLabel === pressed) || buttons.find((b) => b.dataset.dish === dish_id))?.focus();
}
const stepper = (d, amount = 0) => el("div", { className: "stepper" },
  amount ? el("button", { type: "button", textContent: "−", ariaLabel: `One less ${d.name}`, onclick: () => choose(d.dish_id, amount - 1) }) : null,
  amount ? String(amount) : null,
  el("button", { type: "button", textContent: amount ? "+" : "Add", className: amount ? "" : "wide", ariaLabel: `One more ${d.name}`, disabled: amount >= 20, onclick: () => choose(d.dish_id, amount + 1) }));

function show(g) {
  if (JSON.stringify(g) === last) return;  // nothing new: leave the page, and the reader's place in it, alone
  last = JSON.stringify(g);
  const open = g.state === "open", waiting = g.state === "waiting", you = g.you;
  $("join").hidden = !(open || waiting) || Boolean(you);
  $("mine").hidden = !you || !you.lines.length;
  if (waiting) {
    $("title").textContent = "Your friend is choosing a restaurant";
    $("lead").textContent = you ? "The menu appears here by itself." : "Tell us what you eat in the meantime.";
  } else if (g.state === "expired") {
    $("title").textContent = "This link has closed";
    $("lead").textContent = "Your friend can open it again. This page then goes on by itself.";
  } else if (!open && !(g.state === "ordered" && you)) {
    $("title").textContent = "This group order is closed";
    $("lead").textContent = "Ask your friend to send you a new link.";
  } else if (g.state === "ordered") {
    $("title").textContent = g.order_status === "CANCELLED" ? "The order was cancelled" : g.order_status === "DELIVERED" ? "Dinner is served!" : "It is ordered!";
    $("lead").textContent = `${g.restaurant_name}: ${STAGES[g.order_status] || "Cancelled"}.`;
  } else {
    $("title").textContent = you ? `Pick your food, ${you.name}` : `You are invited to order from ${g.restaurant_name}`;
    $("lead").textContent = you ? `${g.restaurant_name}, ${g.cuisine}. Your friend sees your dishes and orders for everybody.`
      : "Tell us what you eat, and we show only dishes that are fine for you.";
  }
  $("left-out").hidden = !open || !you || !(g.left_out || you.cannot_check.length);
  $("left-out").textContent = !you ? "" : [g.left_out ? `${g.left_out} dishes are left out: they do not suit a diet or an allergy in this group.` : "",
    you.cannot_check.length ? `The menu does not say anything about ${you.cannot_check.join(", ")}, so please check with the restaurant.` : ""].filter(Boolean).join(" ");
  const amount = Object.fromEntries((you?.lines || []).map((x) => [x.dish_id, x.quantity]));
  $("menu").replaceChildren(...(open && you ? g.menu : []).map((d) => el("div", { className: "dish " + d.veg_type }, picture(d.name),
    el("strong", { textContent: d.name }), el("span", { textContent: rupees(d.price) }),
    el("small", { textContent: d.allergens.length ? `spice ${d.spice_level} of 5, has ${d.allergens.map((a) => ALLERGENS[a].toLowerCase()).join(", ")}` : `spice ${d.spice_level} of 5` }),
    stepper(d, amount[d.dish_id]))));
  document.querySelectorAll("#menu .dish").forEach((card, i) => { [...card.querySelectorAll("button")].pop().dataset.dish = g.menu[i].dish_id; });
  if (you) $("picks").replaceChildren(el("strong", { textContent: `Your dishes: ${rupees(you.total)}` }), el("ul", { className: "chips" }, ...you.lines.map((x) => {
    const li = el("li", { textContent: `${x.quantity} × ${x.name}` });
    if (open) li.append(el("button", { type: "button", textContent: "×", ariaLabel: `Remove ${x.name}`, onclick: () => choose(x.dish_id, 0) }));
    return li;
  })));
}

async function refresh(quiet = false) {
  clearTimeout(timer);
  let wait = 5000;
  try {
    const sent = key, before = changes, g = await call();
    if (sent !== key || before !== changes) return refresh(quiet);  // they joined or tapped while this answer was on its way
    if (offline && !quiet) { offline = false; $("problem").textContent = ""; }
    if (key && !g.you) { remember(null); if (!quiet) $("join").querySelector(".error").textContent = "You are not in this group order any more. You can join again."; }
    show(g);
    if (g.state === "expired") wait = 20000;
    if (g.state === "closed" || ["DELIVERED", "CANCELLED"].includes(g.order_status)) wait = 0;
  } catch (e) {
    if (e.status === 404) { $("title").textContent = "This link does not work"; $("lead").textContent = e.message; return; }
    wait = 10000;  // the free server may be waking up
  }
  if (wait) timer = setTimeout(() => (document.hidden || saving ? (timer = setTimeout(refresh, 5000)) : refresh()), wait);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && !saving) refresh(); });
refresh();
