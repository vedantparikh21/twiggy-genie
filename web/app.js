// Genie's web app. No framework, no build step. Small helpers are in common.js.
const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const STEPS = {
  search_restaurants: "looked for dishes", get_menu: "read a menu", add_to_cart: "changed the cart", view_cart: "checked the cart",
  preview_order: "checked the contract", place_order: "placed the order", track_order: "tracked the order", cancel_order: "cancelled the order",
};
const IDEAS = ["What can I get right now?", "Something spicy under ₹300 in 30 minutes", "Biryani for two", "Kuch meetha, under 200", "Order from Dosa Junction 7"];

async function api(path, method = "GET", body) {
  const response = await fetch("/api" + path, {
    method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/login") sessionEnded();
  if (!response.ok) {
    throw Object.assign(new Error(errorText(data)), { status: response.status });
  }
  return data;
}

function sessionEnded() {
  closeStreams(); clearTimeout(bell); closeGroup();
  if ($("app").hidden) return;
  $("app").hidden = $("nav").hidden = true;
  $("welcome").hidden = false;
  document.querySelectorAll("dialog[open]").forEach((d) => d.close());
  $("start").querySelector(".error").textContent = "Your session ended. Please log in again.";
}
window.addEventListener("unhandledrejection", (e) => { if (!$("app").hidden) note(e.reason?.message || "That did not work. Please try again."); });

// ---------- profile form (used on the welcome page and in the dialog)
function profileFields(p = {}) {
  const typed = [...(p.allergens || []).filter((a) => !COMMON.includes(a)).map((a) => ALLERGENS[a].toLowerCase()), ...(p.untracked_allergens || [])];
  const city = el("select", { name: "city" }, ...CITIES.map((c) => el("option", { textContent: c, selected: c === p.city })));
  const address = el("input", { name: "address", maxLength: 300, placeholder: "City centre if left empty", value: p.address || "" });
  city.onchange = () => { if (address.value === p.address) address.value = ""; address.placeholder = `Your address in ${city.value}, or empty for the city centre`; };
  return el("div", {},
    dietField(p.diet || "veg"), ...allergyFields(p.allergens, typed.join(", ")),
    el("label", {}, "Taste", el("input", { name: "taste", maxLength: 200, placeholder: "e.g. not too spicy, less oil", value: p.taste || "" })),
    el("div", { className: "two" }, el("label", {}, "City", city),
      el("label", {}, "Usual budget (₹)", el("input", { name: "budget", type: "number", min: 1, max: 100000, value: p.budget || 500 }))),
    el("label", {}, "Address", address));
}
function readProfile(form) {
  const data = new FormData(form);
  return {
    diet: data.get("diet"), city: data.get("city"), address: data.get("address"), taste: data.get("taste"), budget: Number(data.get("budget")) || 500,
    allergens: readAllergies(data),
  };
}

// ---------- welcome
let mode = "guest";
$("start-profile").append(profileFields());
function choose(chosen) {
  mode = chosen;
  document.querySelectorAll(".tabs button").forEach((t) => t.setAttribute("aria-pressed", t.dataset.mode === mode));
  $("credentials").hidden = mode === "guest";
  $("start-profile").hidden = mode === "login";
  $("guest-hint").hidden = mode !== "guest";
  // A hidden field that is invalid would block the form without a word, so hidden fields are off.
  document.querySelectorAll("#credentials input").forEach((i) => { i.required = mode !== "guest"; i.disabled = mode === "guest"; });
  document.querySelectorAll("#start-profile input, #start-profile select").forEach((i) => { i.disabled = mode === "login"; });
  $("start").querySelector(".primary").textContent = mode === "login" ? "Log in" : mode === "signup" ? "Create account" : "Start ordering";
}
document.querySelectorAll(".tabs button").forEach((tab) => { tab.onclick = () => choose(tab.dataset.mode); });
choose("guest");
$("start").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target, error = form.querySelector(".error");
  const who = { email: form.email.value, password: form.password.value };
  error.textContent = "";
  try {
    if (mode === "guest") await api("/guest", "POST", readProfile(form));
    if (mode === "signup") await api("/signup", "POST", { ...who, profile: readProfile(form) });
    if (mode === "login") await api("/login", "POST", who);
    await open();
  } catch (e) { error.textContent = e.message; }
};

// ---------- contract and cart panel
function showContract(rules) {
  const chip = (text, limit) => {
    const li = el("li", { textContent: text, className: limit ? "limit" : "" });
    if (limit) li.append(el("button", { textContent: "×", ariaLabel: `Remove: ${text}`, onclick: async () => {
      showCart(await api("/contract/" + limit, "DELETE")); staleReceipts();
    } }));
    return li;
  };
  $("contract").replaceChildren(rules.for_friend ? chip(`For a friend: ${rules.diet === "nonveg" ? "any diet" : DIETS[rules.diet]}`, "for_friend") : chip(DIETS[rules.diet]),
    ...rules.excluded_allergens.map((a) => chip("No " + ALLERGENS[a].toLowerCase())),
    ...rules.unverifiable_allergens.map((a) => chip(`No ${a} (cannot verify)`)),
    ...(rules.max_total ? [chip("Up to " + rupees(rules.max_total), "max_total")] : []),
    ...(rules.max_eta_minutes ? [chip(`Within ${rules.max_eta_minutes} min`, "max_eta_minutes")] : []));
}
function showCart(cart) {
  showContract(cart.applied_rules);
  friendsSeen = JSON.stringify(cart.friends);
  if (!cart.restaurant_name) return $("cart").replaceChildren(el("p", { className: "hint", textContent: "Nothing here yet. Tell Genie what you want." }), ...(group ? [groupBox()] : []));
  const set = async (dish_id, quantity) => {
    const pressed = document.activeElement?.ariaLabel, steppers = () => [...$("cart").querySelectorAll(".stepper button")];
    steppers().forEach((b) => { b.disabled = true; });  // one change at a time, so no tap is lost
    try {
      showCart(await api("/cart/items", "POST", { dish_id, quantity, mode: "set" })); staleReceipts(); if (group) checkGroup();
      (steppers().find((b) => b.ariaLabel === pressed) || $("text")).focus();  // the keyboard stays where it was
    } catch (e) { note(e.message); steppers().forEach((b) => { b.disabled = false; }); }
  };
  $("cart").replaceChildren(el("strong", { textContent: cart.restaurant_name }),
    ...cart.lines.map((x) => el("div", { className: "item" }, picture(x.name),
      el("span", {}, x.name, el("br"), el("small", { textContent: `${rupees(x.unit_price)} each, spice ${x.spice_level} of 5` })),
      el("div", { className: "stepper" },
        el("button", { textContent: "−", ariaLabel: `One less ${x.name}`, onclick: () => set(x.dish_id, x.quantity - 1) }), String(x.quantity),
        el("button", { textContent: "+", ariaLabel: `One more ${x.name}`, onclick: () => set(x.dish_id, x.quantity + 1) })))),
    ...friendsDishes(cart.friends),
    el("div", { className: "total" }, el("span", { textContent: `Total, about ${cart.eta_minutes} min` }), el("span", { textContent: rupees(cart.total) })),
    el("button", { className: "primary", textContent: "Review order", onclick: () => send("Review my order") }), groupBox());
}

// ---------- group order: friends add their own dishes from a link. The server calls them "Friend 1"; their names stay on this page
let group = null, groupTimer = 0, groupTurn = 0;  // group: { code, expired, names }
let friendsSeen = "[]";  // the friends' dishes this page shows now
const byName = (text) => text.replace(/\bFriend \d+\b/g, (x) => group?.names[x] || x);
const friendsDishes = (lines) => [...new Set(lines.map((x) => x.friend))].map((who) => el("div", { className: "friend" },
  el("strong", { textContent: byName(who) }),
  ...lines.filter((x) => x.friend === who).map((x) => el("div", { className: "sum" }, el("span", { textContent: `${x.quantity} × ${x.name}` }), el("span", { textContent: rupees(x.line_total) })))));
function groupBox() {
  const openLink = async (e) => { e.target.disabled = true; try { await api("/group", "POST"); await checkGroup(); } finally { e.target.disabled = false; } };
  const end = el("button", { className: "link", textContent: "End the group order", onclick: async () => { const cart = await api("/group", "DELETE"); closeGroup(); showCart(cart); staleReceipts(); } });
  if (!group) return el("button", { className: "quiet", textContent: "Order with friends", onclick: openLink });
  if (group.expired) return el("div", { className: "group-box" }, el("strong", { textContent: "The link for your friends has closed" }),
    el("button", { textContent: "Open it again", onclick: openLink }), end);
  const link = `${location.origin}/g/${group.code}`, joined = Object.entries(group.names);
  const copy = el("button", { textContent: "Copy link", onclick: async () => {
    try { await navigator.clipboard.writeText(link); copy.textContent = "Copied"; } catch (e) { address.select(); }
  } });
  const address = el("input", { readOnly: true, value: link, ariaLabel: "Link for your friends", onfocus: (e) => e.target.select() });
  return el("div", { className: "group-box" }, el("strong", { textContent: "Friends can add dishes with this link" }), address,
    el("div", { className: "row" }, copy, el("a", { className: "button", target: "_blank", rel: "noopener", textContent: "WhatsApp",
      href: "https://wa.me/?text=" + encodeURIComponent(`Add your food to our order: ${link}`) })),
    el("p", { className: "hint", textContent: joined.length ? "You review and order for everybody. Joined:" : "Nobody has joined yet. This list updates by itself." }),
    el("ul", { className: "chips" }, ...joined.map(([who, name]) => el("li", { textContent: name }, el("button", { textContent: "×", ariaLabel: `Remove ${name} and their dishes`, onclick: async () => {
      const cart = await api("/group/friends/" + who.split(" ")[1], "DELETE");
      if (group) delete group.names[who];
      showCart(cart); staleReceipts(); checkGroup();  // a check that is on its way knows less than this
    } })))), end);
}
function closeGroup() { clearTimeout(groupTimer); groupTurn++; group = null; }
async function checkGroup() {
  clearTimeout(groupTimer);
  const turn = ++groupTurn;
  if ($("app").hidden) return;
  let fresh = !busy && !document.hidden ? await api("/group").catch(() => null) : null;
  if (turn !== groupTurn) return;  // a newer check, or the group order ended meanwhile
  if (busy) fresh = null;          // Genie is answering, and that answer is newer
  if (fresh) {
    const { cart, ...now } = fresh, changed = JSON.stringify(cart.friends) !== friendsSeen, before = JSON.stringify(group);
    group = now.code ? now : null;
    if (changed) staleReceipts();
    if (changed && group && !log.lastElementChild?.dataset.friends) note("Your friends changed the group order. Tap “Review order” when everybody is done.").dataset.friends = "yes";
    if (changed || before !== JSON.stringify(group)) showCart(cart);
  }
  if (group || !fresh) groupTimer = setTimeout(checkGroup, 5000);  // no group order, no polling
}

document.addEventListener("visibilitychange", () => { if (group && !document.hidden) checkGroup(); });

// ---------- chat
const log = $("log");
const scroll = () => { log.scrollTop = log.scrollHeight; };
const say = (who, text) => { const node = el("div", { className: "msg " + who, textContent: text }); log.append(node); scroll(); return node; };
const note = (text) => say("genie", text);
const staleReceipts = () => {
  log.querySelectorAll(".receipt:not(.stale)").forEach((r) => { r.classList.add("stale"); r.querySelectorAll("button").forEach((b) => b.remove()); });
  log.querySelectorAll(".offer").forEach((b) => b.remove());  // a yes belongs to the latest question only
};

function receipt(p) {
  const limitOnly = p.status === "blocked" && p.checks.every((c) => c.passed || c.severity !== "hard" || ["price_limit", "delivery_time"].includes(c.rule));
  const stamp = { ready: "Contract kept", needs_approval: "Needs your OK", blocked: limitOnly ? "Over your limit" : "Not allowed" }[p.status];
  const action = { ready: `Yes, order for ${rupees(p.cart.total)}`, needs_approval: `Yes, ${rupees(p.cart.total)} is OK` }[p.status]
    || (limitOnly ? "Raise my limit for this order" : null);
  return el("div", { className: "receipt" },
    el("h3", { textContent: p.cart.restaurant_name }),
    el("div", { textContent: "To: " + p.delivery_address }), el("hr"),
    ...[...p.cart.lines, ...p.cart.friends].map((x) => el("div", { className: "sum" }, el("span", { textContent: `${x.quantity} × ${x.name}${x.friend ? `, ${byName(x.friend)}` : ""}` }), el("span", { textContent: rupees(x.line_total) }))),
    el("hr"), el("div", { className: "sum" }, el("strong", { textContent: `Total, ${p.cart.eta_minutes} min` }), el("strong", { textContent: rupees(p.cart.total) })), el("hr"),
    el("ul", {}, ...p.checks.map((c) => el("li", { className: c.passed ? "pass" : c.severity, textContent: byName(c.detail.replaceAll("Rs ", "₹")) }))),
    el("div", { className: "stamp " + p.status, textContent: stamp }),
    action && el("button", { className: "primary", textContent: action, onclick: () => send("confirm this receipt", action) }));
}

// ---------- dishes to tap: always built from the menus, never from the model's words
function dishCards(groups, quantity) {
  const pick = (d) => { if (!busy) send(`pick ${d.dish_id} x ${quantity}`, `${quantity > 1 ? quantity + " × " : ""}${d.name}`); };
  return el("div", { className: "options" }, ...groups.map((g) => el("section", {}, el("h3", { textContent: g.name }, g.see ? el("button", { className: "link", textContent: "See all", ariaLabel: `See all ${g.name}`, onclick: () => send(g.see) }) : null),
    el("div", { className: "dishes" }, ...g.dishes.map((d) => el("button", { className: "dish " + d.veg_type, ariaLabel: `Add ${d.name}, ${rupees(d.price)}, from ${d.restaurant_name}`, onclick: () => pick(d) }, picture(d.name),
      el("strong", { textContent: d.name }), el("span", { textContent: `${rupees(d.price)}, ${d.eta_minutes} min` }),
      el("small", { textContent: d.restaurant_name + (d.spice_level >= 3 ? ", spicy" : "") })))))));
}

// ---------- what Genie did, in plain words. The raw calls are for developers: see "Connect an assistant"
const details = $("details-on");
try { details.checked = localStorage.getItem("details") === "on"; } catch (e) { /* storage may be blocked */ }
const showDetails = () => document.body.classList.toggle("details", details.checked);
details.onchange = () => { showDetails(); try { localStorage.setItem("details", details.checked ? "on" : "off"); } catch (e) { /* fine */ } };
showDetails();
function inPlainWords({ name, args, ok, summary }) {
  if (!ok) return `A rule said no: ${(summary.match(/: [A-Z_]+: (.*?\.)(\s|$)/) || [, "that is not possible."])[1]}`;  // the rest is a hint for the model
  if (name === "search_restaurants") {
    const about = [args.query && `“${args.query}”`, args.cuisine, args.max_price && `up to ${rupees(args.max_price)}`, args.max_eta_minutes && `within ${args.max_eta_minutes} min`].filter(Boolean).join(", ");
    return `Searched the menus${about ? " for " + about : ""}: ${/^D\d{4} /m.test(summary) ? "found some" : "no match"}`;
  }
  if (name === "preview_order") return "Checked the order against your contract";
  return (STEPS[name] || name).replace(/^./, (c) => c.toUpperCase());
}

const streams = new Map();  // order id -> its one live stream; a browser allows only six per site
function closeStreams() { streams.forEach((s) => s.close()); streams.clear(); }
async function showActiveOrder() {
  const [latest] = await api("/orders");
  if (latest && !["DELIVERED", "CANCELLED"].includes(latest.status)) log.append(tracker(latest));
}

function tracker(order) {
  const names = Object.keys(STAGES), list = el("ol", {}, ...names.map((s) => el("li", { textContent: STAGES[s] })));
  const cancel = el("button", { textContent: "Cancel order", onclick: async () => {
    try { await api(`/orders/${order.order_id}/cancel`, "POST"); show("CANCELLED"); } catch (e) { note(e.message); }
  } });
  const title = el("strong", {}), box = el("div", { className: "track" }, el("div", { className: "sum" }, title), list, cancel);
  const show = (status) => {
    const at = names.indexOf(status);
    title.textContent = `${order.restaurant_name}, ${rupees(order.total)}: ${STAGES[status] || "Cancelled"}`;
    [...list.children].forEach((li, i) => { li.className = i < at || status === "DELIVERED" ? "done" : i === at ? "now" : ""; });
    cancel.hidden = at < 0 || at > 2;
    if (at < 0 || status === "DELIVERED") { streams.get(order.order_id)?.close(); streams.delete(order.order_id); }
  };
  const listen = () => {
    streams.get(order.order_id)?.close();
    const source = new EventSource(`/api/orders/${order.order_id}/events`);
    streams.set(order.order_id, source);
    source.onmessage = (e) => show(JSON.parse(e.data).status);
    source.onerror = () => {  // browsers retry a dropped line, but give up after an error page (a restarting server)
      if (source.readyState === EventSource.CLOSED) setTimeout(() => { if (streams.get(order.order_id) === source && box.isConnected) listen(); }, 5000);
    };
  };
  listen();
  log.querySelector(`[data-order="${order.order_id}"]`)?.remove();
  box.dataset.order = order.order_id;
  show(order.status);
  return box;
}

let busy = false;
async function send(text, shown = text) {
  text = text.trim();
  if (!text || busy) return;
  busy = true; $("send").disabled = $("new-wish").disabled = true; $("text").value = ""; $("ideas").replaceChildren();
  staleReceipts();
  say("me", shown);
  if (group) await api("/group").then(({ code, names }) => { if (code === group?.code) group.names = names; }).catch(() => {});  // the receipt needs the newest names
  const done = new Set(), steps = el("ol"), summary = el("summary"), trace = el("details", { className: "trace", hidden: true }, summary, steps);
  log.append(trace);
  const answer = say("genie", "");
  let paper = null, order = null, offer = null, choices = null, yes = null;
  const handle = (e) => {
    if (e.type === "text") answer.textContent += e.delta;
    if (e.type === "contract") showContract(e.contract);
    if (e.type === "cart") showCart(e.cart);
    if (e.type === "receipt") {  // shown at once; its button wakes up when Genie has finished
      const fresh = receipt(e.preview);
      fresh.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      paper ? paper.replaceWith(fresh) : log.append(fresh);
      paper = fresh;
    }
    if (e.type === "order") order = e.order;
    if (e.type === "reminders") { checkReminders(); if (/ping|remind|notify/i.test(text) && !/stop|cancel/i.test(text)) askToNotify(); }
    if (e.type === "offer_reminder") offer = e.dish;
    if (e.type === "options") choices = e;
    if (e.type === "offer") yes = e;
    if (e.type === "error") answer.textContent = e.message;
    if (e.type === "tool") {
      trace.hidden = false;
      done.add(e.ok ? STEPS[e.name] : "was stopped by a rule");
      steps.append(el("li", {}, inPlainWords(e), el("div", { className: "raw" }, el("code", { textContent: `${e.name}(${JSON.stringify(e.args)})` }), ` ${e.ms} ms `,
        e.ok ? null : el("span", { className: "no", textContent: "refused" }), el("pre", { textContent: e.summary }))));
      summary.textContent = "Genie " + [...done].join(", ");
    }
    if (e.type === "done") summary.append(` (${(e.ms / 1000).toFixed(1)} s)`, el("span", { className: "raw", textContent: ` ${e.model}` }));
  };
  try {
    const response = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    if (response.status === 401) sessionEnded();
    if (!response.ok) throw new Error(response.status === 429 ? "That was a lot of wishes at once. Give me a minute." : "I could not hear that. Please try again.");
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    for (let buffer = "";;) {
      const { done: over, value } = await reader.read();
      if (over) break;
      const parts = (buffer + value).split("\n\n");
      buffer = parts.pop();
      parts.forEach((p) => handle(JSON.parse(p.slice(6))));
      scroll();
    }
  } catch (e) { answer.textContent ||= e.message; }
  if (order) log.append(tracker(order));
  const heard = answer.textContent;
  if (offer) answer.append(el("br"), el("button", { className: "link", textContent: `🔔 Ping me when ${offer} is available`, onclick: (ev) => { ev.target.remove(); askToNotify(); send(`Remind me when ${offer} is available`); } }));
  if (choices) log.append(dishCards(choices.groups, choices.quantity));
  if (yes) answer.append(el("div", { className: "choices" }, el("button", { className: "primary offer", textContent: yes.label, onclick: () => { if (!busy) send(yes.send || "bring my cart here", yes.label); } })));
  choices ? answer.scrollIntoView({ block: "start" }) : scroll();
  speak(heard + (choices ? " " + choices.groups.flatMap((g) => g.dishes.map((d) => d.name.split(" (")[0])).slice(0, 4).join(", ") : ""));
  paper?.querySelectorAll("button").forEach((b) => { b.disabled = false; });
  busy = false; $("send").disabled = $("new-wish").disabled = false; $("text").focus();
  if (group) checkGroup();
}
$("composer").onsubmit = (event) => { event.preventDefault(); send($("text").value); };

// ---------- reminders: the server knows opening hours, so it also says when to ask again
let bell = 0;
const askToNotify = () => { if (window.Notification?.permission === "default") Notification.requestPermission().catch(() => {}); };
async function checkReminders() {
  clearTimeout(bell);
  if ($("app").hidden) return;
  try { showReminders(await api("/reminders/check", "POST")); } catch (e) { bell = setTimeout(checkReminders, 60000); }
}
function showReminders({ ready, waiting, check_again_in }) {
  ready.forEach((r) => {
    const text = "🔔 " + r.text.replaceAll("Rs ", "₹");
    note(text).append(el("br"), el("button", { className: "link", textContent: "Order it", onclick: () => send(r.order) }));
    if (window.Notification?.permission === "granted") try { new Notification("Twiggy Genie", { body: text }); } catch (e) { /* some phones refuse */ }
  });
  $("reminders").hidden = !waiting.length;
  $("reminder-list").replaceChildren(...waiting.map((w) => el("li", { textContent: w.dish + (w.opens ? `, opens ${w.opens}` : "") },
    el("button", { textContent: "×", ariaLabel: `Stop watching ${w.dish}`, onclick: async () => showReminders(await api("/reminders/" + w.id, "DELETE")) }))));
  clearTimeout(bell);
  if (waiting.length) bell = setTimeout(checkReminders, check_again_in * 1000);  // no reminders, no polling
}

// ---------- voice (browser built-in, free)
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (Recognition) {
  const ear = new Recognition();
  let listening = false;
  $("mic").hidden = $("voice-options").hidden = false;
  ear.interimResults = true;
  ear.onresult = (e) => {
    $("text").value = [...e.results].map((r) => r[0].transcript).join("");
    if (e.results[e.results.length - 1].isFinal) send($("text").value);
  };
  ear.onend = () => { listening = false; $("mic").classList.remove("on"); };
  ear.onerror = (e) => { if (e.error === "not-allowed") note("I need microphone permission to hear you."); };
  $("mic").onclick = () => {
    if (listening) return ear.stop();
    window.speechSynthesis?.cancel();
    ear.lang = $("lang").value; ear.start(); listening = true; $("mic").classList.add("on"); if (!$("speak").disabled) $("speak").checked = true;
  };
}
// An English voice skips Devanagari in silence, so the voice follows the letters of the reply, not the menu.
const mute = new Set();  // languages whose voice did not make a sound when we tried
const voiceFor = (lang) => !mute.has(lang) && window.speechSynthesis?.getVoices().find((v) => v.lang.replace("_", "-").toLowerCase().startsWith(lang));
let wanted = false;  // was "read aloud" on before Hindi switched it off?
function checkVoice() {
  if (!window.speechSynthesis) return;
  const box = $("speak"), silent = $("lang").value === "hi-IN" && !voiceFor("hi");
  if (silent && !box.disabled) { wanted = box.checked; box.checked = false; }
  if (!silent && box.disabled) box.checked = wanted;
  box.disabled = silent; $("no-voice").hidden = !silent;
}
function speak(text) {
  const lang = /[\u0900-\u097F]/.test(text) ? "hi" : "en", voice = voiceFor(lang);
  if (!$("speak").checked || !window.speechSynthesis || lang === "hi" && !voice) { $("no-voice").hidden = !($("speak").checked && lang === "hi") && !$("speak").disabled; return; }
  const words = new SpeechSynthesisUtterance(text.replaceAll("Rs ", lang === "hi" ? "रुपये " : "rupees ").replace(/\p{Extended_Pictographic}/gu, ""));
  words.lang = lang === "hi" ? "hi-IN" : "en-IN";
  if (lang === "hi") {
    words.voice = voice;
    const broken = () => { mute.add("hi"); checkVoice(); };
    const wait = setTimeout(broken, 6000);  // some browsers list an online Hindi voice that never answers
    words.onstart = () => clearTimeout(wait);
    words.onerror = (e) => { clearTimeout(wait); if (!["interrupted", "canceled", "not-allowed"].includes(e.error)) broken(); };
  }
  window.speechSynthesis.cancel(); window.speechSynthesis.speak(words);
}
$("lang").onchange = () => { window.speechSynthesis?.cancel(); checkVoice(); };
window.speechSynthesis?.addEventListener?.("voiceschanged", checkVoice);  // Chrome loads its voices late
checkVoice();

// ---------- header and dialogs
document.querySelectorAll("[data-close]").forEach((b) => b.onclick = () => b.closest("dialog").close());
$("new-wish").onclick = async () => {
  if (busy) return;
  busy = $("new-wish").disabled = true;
  try {
    const cart = await api("/chat/reset", "POST");
    closeGroup(); showCart(cart); shelf = (await api("/chat")).shelf;
    closeStreams(); log.replaceChildren(); greet(); await showActiveOrder();
  } finally { busy = $("new-wish").disabled = false; }
};
$("logout").onclick = async () => { await api("/logout", "POST"); location.reload(); };
$("open-profile").onclick = async () => { $("edit-profile").replaceChildren(profileFields(await api("/profile"))); $("profile-dialog").showModal(); };
$("profile-form").onsubmit = async (event) => {
  event.preventDefault();
  const error = event.target.querySelector(".error");
  error.textContent = "";
  try {
    const { moved } = await api("/profile", "PUT", readProfile(event.target));
    if (moved) closeGroup();
    $("profile-dialog").close(); staleReceipts(); showCart(await api("/cart")); checkReminders();
    shelf = (await api("/chat")).shelf;
    if (moved) welcomeTo(moved);
    if (moved || log.querySelector(".shelf")) showShelf();  // other tiles for another city or diet
  } catch (e) { error.textContent = e.message; }
};
$("open-connect").onclick = () => { $("connect-config").hidden = true; $("connect-dialog").showModal(); };
$("make-token").onclick = async () => {
  const { token } = await api("/mcp-token", "POST");
  $("connect-config").textContent = JSON.stringify({ mcpServers: { twiggy: { url: location.origin + "/mcp", headers: { Authorization: "Bearer " + token } } } }, null, 2);
  $("connect-config").hidden = false;
};
$("open-quarantine").onclick = async () => {
  $("quarantine-list").replaceChildren(...(await api("/quarantine")).map((q) => el("li", { textContent: `${q.restaurant}, ${q.city}: tried to ${q.tried_to}` })));
  $("quarantine-dialog").showModal();
};

function welcomeTo({ text, offer, can_cancel }) {  // a new city: the old cart stays behind, Genie offers the same thing here
  const box = note(text.replaceAll("Rs ", "₹")), row = el("div", { className: "choices" });
  if (offer) row.append(el("button", { className: "primary", textContent: "Yes, put it in my cart", onclick: () => { if (!busy) { row.remove(); send("bring my cart here", "Yes, put it in my cart"); } } }));
  can_cancel.forEach((o) => row.append(el("button", { textContent: `Cancel the ${o.restaurant_name} order`, onclick: async (e) => {
    e.target.remove();
    try { await api(`/orders/${o.order_id}/cancel`, "POST"); note(`Your order from ${o.restaurant_name} is cancelled.`); } catch (x) { note(x.message); }
  } })));
  if (row.children.length) { box.append(row); scroll(); }
}

let shelf = { tiles: [] };  // what is open now, one dish per cuisine
function greet() {
  note("Namaste! What are you hungry for? You can mention a price, a time limit or an allergy, in English, Hindi or Hinglish.");
  $("ideas").replaceChildren(...IDEAS.map((idea) => el("button", { textContent: idea, onclick: () => send(idea) })));
  showShelf();
}
function showShelf() {
  log.querySelectorAll(":scope > .hint, .shelf").forEach((n) => n.remove());
  if (shelf.title) log.append(el("p", { className: "hint", textContent: shelf.title }));
  if (shelf.tiles.length) log.append(el("div", { className: "dishes shelf" }, ...shelf.tiles.map((s) => el("button", { className: "dish", ariaLabel: `Show ${s.cuisine}`, onclick: () => send(`Show me only ${s.cuisine} options`) },
    picture(s.dish), el("strong", { textContent: s.cuisine })))));
}
async function open() {
  let past;
  try { past = await api("/chat"); } catch (e) { $("welcome").hidden = false; return; }
  closeStreams();
  $("welcome").hidden = true; $("app").hidden = $("nav").hidden = false;
  log.replaceChildren(); showCart(past.cart); shelf = past.shelf;
  past.messages.forEach((m) => say(m.role === "user" ? "me" : "genie", ["confirm this receipt", "bring my cart here"].includes(m.content) ? "Yes" : m.content.replace(/ (Tap one, or t|Tap kijiye, ya |टैप कीजिए, या )/, (x) => x.startsWith(" Tap one") ? " T" : " ")));
  if (!past.messages.length) greet();
  await showActiveOrder(); await checkReminders(); await checkGroup();
  if (past.messages.length) scroll();
}
open();
