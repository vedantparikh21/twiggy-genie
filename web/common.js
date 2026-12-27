// Shared by Genie's page and the friends' page. All server text goes in through textContent.
const $ = (id) => document.getElementById(id);
const DIETS = { veg: "Vegetarian", jain: "Jain", eggetarian: "Eggetarian", nonveg: "Non-veg" };
const ALLERGENS = { peanut: "Peanut", tree_nut: "Tree nuts", dairy: "Dairy", gluten: "Gluten", soy: "Soy", egg: "Egg", shellfish: "Shellfish" };
const COMMON = ["peanut", "tree_nut", "dairy", "gluten"];  // these get a button; every other allergy is typed
const STAGES = { PLACED: "Placed", ACCEPTED: "Accepted", PREPARING: "Cooking", OUT_FOR_DELIVERY: "On its way", DELIVERED: "Delivered" };
const rupees = (n) => "₹" + n.toLocaleString("en-IN");
const picture = (name) => el("img", { src: `/static/dishes/${name.split(" (")[0].toLowerCase().replaceAll(" ", "-")}.svg`, alt: "", loading: "lazy", onerror: (e) => e.target.remove() });

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}
const pills = (type, name, options, chosen) => el("div", { className: "pills" }, ...Object.entries(options).map(([value, label]) =>
  el("label", {}, el("input", { type, name, value, checked: chosen.includes(value) }), el("span", { textContent: label }))));
const dietField = (diet) => el("fieldset", {}, el("legend", { textContent: "I eat" }), pills("radio", "diet", DIETS, [diet]));
const allergyFields = (chosen = [], typed = "") => [
  el("fieldset", {}, el("legend", { textContent: "I am allergic to" }), pills("checkbox", "allergens", Object.fromEntries(COMMON.map((a) => [a, ALLERGENS[a]])), chosen)),
  el("label", {}, "Other allergies, with commas", el("input", { name: "other", placeholder: "e.g. egg, soy, prawns, sesame", value: typed }))];
const readAllergies = (data) => [...data.getAll("allergens"), ...data.get("other").split(",").map((x) => x.trim()).filter(Boolean)];
const errorText = (data) => (Array.isArray(data.detail) ? data.detail.map((d) => d.msg.replace("Value error, ", "")).join(" ") : data.detail)
  || data.message || "That did not work. Please try again.";
