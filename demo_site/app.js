// Kapda Bazaar: a demo shop with usability bugs planted ON PURPOSE.
// The list of planted bugs is in planted_bugs.json. Do not "fix" them:
// they are the answer key PersonaTest is evaluated against.

const PRODUCTS = [
  { id: 1, name: "Cotton T-Shirt", color: "Blue", hex: "#2563eb", price: 499, material: "100% cotton" },
  { id: 2, name: "Cotton T-Shirt", color: "White", hex: "#f1f5f9", price: 449, material: "100% cotton" },
  { id: 3, name: "Linen Shirt", color: "Blue", hex: "#60a5fa", price: 1299, material: "Linen" },
  { id: 4, name: "Festive Kurta", color: "Maroon", hex: "#7f1d1d", price: 1599, material: "Cotton silk" },
];

const shirtSvg = (hex) =>
  `<svg viewBox="0 0 100 100" width="100%" height="100%"><path d="M30 15 L45 10 Q50 18 55 10 L70 15 L88 32 L76 44 L70 38 L70 90 L30 90 L30 38 L24 44 L12 32 Z" fill="${hex}" stroke="#334155" stroke-width="1.5"/></svg>`;

function getCart() { return JSON.parse(localStorage.getItem("cart") || "[]"); }
function setCart(c) { localStorage.setItem("cart", JSON.stringify(c)); renderCount(); }

function renderCount() {
  const el = document.getElementById("cart-count");
  if (!el) return;
  const n = getCart().reduce((s, i) => s + i.qty, 0);
  el.textContent = n ? n : "";
}

// BUG B1: icon-only cart button with no text and no accessible name.
function header() {
  return `<header class="top">
    <a class="logo" href="index.html">Kapda<b>Bazaar</b></a>
    <input class="search" placeholder="Search">
    <button class="icon-btn" onclick="location.href='cart.html'">
      <svg viewBox="0 0 24 24" width="22" height="22"><path d="M6 7h12l-1 13H7L6 7zm3 0a3 3 0 0 1 6 0" fill="none" stroke="#0f172a" stroke-width="1.8"/></svg>
      <span id="cart-count" class="badge"></span>
    </button>
  </header>`;
}

document.addEventListener("DOMContentLoaded", () => {
  const h = document.getElementById("header");
  if (h) h.outerHTML = header();
  renderCount();
});

// ---------- home page ----------
// BUG B5: products appear only after ~3 seconds, with a silent spinner.
// BUG B7: discount popup covers the page; close "x" is tiny, faint and not a button.
function initHome() {
  setTimeout(() => {
    document.getElementById("products").innerHTML = PRODUCTS.map(p => `
      <a class="product" href="product.html?id=${p.id}">
        <div class="pic">${shirtSvg(p.hex)}</div>
        <div class="pname">${p.name} - ${p.color}</div>
        <div class="price">&#8377;${p.price}</div>
      </a>`).join("");
  }, 3000);
  if (!sessionStorage.getItem("popupSeen")) {
    setTimeout(() => {
      document.getElementById("popup").style.display = "flex";
      sessionStorage.setItem("popupSeen", "1");
    }, 1200);
  }
}
function closePopup() { document.getElementById("popup").style.display = "none"; }

// ---------- product page ----------
let chosenSize = null;
function initProduct() {
  const id = Number(new URLSearchParams(location.search).get("id")) || 1;
  const p = PRODUCTS.find(x => x.id === id) || PRODUCTS[0];
  document.title = `${p.name} - ${p.color} | Kapda Bazaar`;
  document.getElementById("pic").innerHTML = shirtSvg(p.hex);
  document.getElementById("title").textContent = `${p.name} - ${p.color}`;
  document.getElementById("price").innerHTML = `&#8377;${p.price}`;
  document.getElementById("material").textContent = p.material;
  window.currentProduct = p;
}
// BUG B9: sizes are clickable <div>s, not buttons or radios; selection is barely visible.
function pickSize(el, size) {
  document.querySelectorAll(".size").forEach(s => s.classList.remove("on"));
  el.classList.add("on");
  chosenSize = size;
}
// BUG B10: no feedback. Without a size nothing happens; with one, only the tiny badge changes.
function addToBag() {
  if (!chosenSize) return;
  const p = window.currentProduct;
  const cart = getCart();
  const line = cart.find(i => i.id === p.id && i.size === chosenSize);
  if (line) line.qty += 1; else cart.push({ id: p.id, size: chosenSize, qty: 1 });
  setCart(cart);
}
function joinClub() {
  document.getElementById("club-msg").textContent = "Welcome to the Style Club! Check your inbox for gifts.";
}

// ---------- cart page ----------
function initCart() {
  const cart = getCart();
  const box = document.getElementById("lines");
  if (!cart.length) {
    box.innerHTML = "<p>Your bag is empty.</p>";
    document.getElementById("go").style.display = "none";
    return;
  }
  let total = 0;
  box.innerHTML = cart.map(i => {
    const p = PRODUCTS.find(x => x.id === i.id);
    total += p.price * i.qty;
    return `<div class="line"><div class="mini">${shirtSvg(p.hex)}</div>
      <div><b>${p.name} - ${p.color}</b><br>Size ${i.size} &middot; Qty ${i.qty}</div>
      <div class="lprice">&#8377;${p.price * i.qty}</div></div>`;
  }).join("");
  document.getElementById("total").innerHTML = `Total: &#8377;${total}`;
}

// ---------- checkout ----------
// BUG B4: phone must be exactly 10 digits starting 6-9 (no +91, spaces, dashes, leading 0).
// BUG B8: errors appear only at the top as a generic "Invalid input"; pincode is required but unmarked.
function placeOrder(ev) {
  ev.preventDefault();
  const f = ev.target;
  const ok =
    f.fullname.value.trim().length > 1 &&
    /^[6-9]\d{9}$/.test(f.phone.value) &&
    f.address.value.trim().length > 5 &&
    /^\d{6}$/.test(f.pincode.value) &&
    f.mode.value !== "";
  if (!ok) {
    document.getElementById("err").textContent = "Invalid input";
    return;
  }
  localStorage.setItem("lastOrder", String(Math.floor(100000 + Math.random() * 900000)));
  setCart([]);
  location.href = "success.html";
}
