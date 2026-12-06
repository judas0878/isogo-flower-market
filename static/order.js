"use strict";

const form = document.getElementById("order-form");
const products = [...form.querySelectorAll("[data-search]")];
const quantities = [...form.querySelectorAll("[data-price]")];
const search = document.getElementById("product-search");
const filters = [...document.querySelectorAll("[data-filter]")];
let activeCategory = "";
const count = document.getElementById("search-count");
const summary = form.querySelector(".order-summary");
const selectedQuantity = document.getElementById("selected-quantity");
const selectedTotal = document.getElementById("selected-total");
const number = new Intl.NumberFormat("ja-JP");

function updateSummary() {
  let items = 0;
  let stems = 0;
  let total = 0;
  for (const input of quantities) {
    const quantity = input.validity.valid ? Number(input.value) : 0;
    input.closest("[data-search]").classList.toggle("product-selected", quantity > 0);
    if (quantity > 0) {
      items += 1;
      stems += quantity;
      total += quantity * Number(input.dataset.price);
    }
    const [decrease, increase] = input.parentElement.querySelectorAll("button");
    decrease.disabled = quantity <= 0;
    increase.disabled = quantity >= Number(input.max);
  }
  summary.hidden = items === 0;
  selectedQuantity.textContent = number.format(items) + "品・" + number.format(stems) + "本";
  selectedTotal.textContent = "商品代 " + number.format(total) + "円";
}

for (const input of quantities) {
  for (const button of input.parentElement.querySelectorAll("button")) {
    button.hidden = false;
    button.addEventListener("click", () => {
      const next = Math.min(Number(input.max), Math.max(0, Math.trunc(Number(input.value)) + Number(button.dataset.step)));
      input.value = String(next);
      updateSummary();
    });
  }
  input.addEventListener("input", updateSummary);
}

function normalize(value) {
  return value.normalize("NFKC").toLocaleLowerCase("ja").replace(/[ァ-ヶ]/g, char =>
    String.fromCharCode(char.charCodeAt(0) - 0x60));
}
function filterProducts() {
  const keyword = normalize(search.value.trim());
  let visible = 0;
  for (const product of products) {
    product.hidden = (activeCategory !== "" && product.dataset.category !== activeCategory) ||
      !normalize(product.dataset.search).includes(keyword);
    if (!product.hidden) visible += 1;
  }
  count.textContent = visible ? number.format(visible) + "件の商品" : "該当する商品はありません";
}
search.closest(".catalog-search").hidden = false;
search.addEventListener("input", filterProducts);
for (const button of filters) {
  button.addEventListener("click", () => {
    activeCategory = button.dataset.filter;
    for (const filter of filters) {
      filter.setAttribute("aria-pressed", String(filter === button));
    }
    filterProducts();
  });
}
form.addEventListener("submit", () => {
  for (const product of products) product.hidden = false;
});
form.addEventListener("invalid", event => {
  const product = event.target.closest("[data-search]");
  if (product) product.hidden = false;
}, true);
window.addEventListener("pageshow", () => {
  filterProducts();
  updateSummary();
});
