// Sehat Clinic: a second demo site with usability bugs planted ON PURPOSE.
// The answer key is planted_bugs.json. Do not "fix" them: PersonaTest is evaluated against them.

// BUG C1: departments use medical words only, with nothing in plain language.
const DOCTORS = [
  { id: "derma", name: "Dr Rohan Kapoor", dept: "Dermatology & Venereology" },
  { id: "ophth", name: "Dr Farah Khan", dept: "Ophthalmology" },
  { id: "ent", name: "Dr Meera Nair", dept: "Otorhinolaryngology" },
  { id: "ortho", name: "Dr Vikram Singh", dept: "Orthopaedics" },
];
const FEE = 600, PLUS = 499, BOOKING_FEE = 149;
const DAYS = ["Mon 11 Jan", "Tue 12 Jan", "Wed 13 Jan", "Thu 14 Jan", "Fri 15 Jan", "Sat 16 Jan"];
const TIMES = [["10:00 am", 0], ["10:30 am", 0], ["11:00 am", 1], ["11:30 am", 1], ["5:00 pm", 0], ["5:30 pm", 1]];

const $ = (id) => document.getElementById(id);
const booking = () => JSON.parse(sessionStorage.getItem("booking") || "{}");
const save = (change) => sessionStorage.setItem("booking", JSON.stringify({ ...booking(), ...change }));
const showVisit = () => { const b = booking(); $("visit").textContent = `${b.doctor}, ${b.day}, ${b.time}`; };

// BUG C9: on narrow screens a chat bar sits on top of the main button, which is fixed to the bottom of the screen.
document.addEventListener("DOMContentLoaded", () => {
  if (sessionStorage.getItem("chatClosed")) return;
  const bar = document.createElement("aside");
  bar.className = "chat";
  bar.innerHTML = '<span>Need help? Chat with us</span><button type="button">Hide chat</button>';
  bar.querySelector("button").onclick = () => { bar.remove(); sessionStorage.setItem("chatClosed", "1"); };
  document.body.appendChild(bar);
});

// ---------- home page ----------
function initHome() {
  $("doctors").innerHTML = DOCTORS.map(d => `<section class="card"><div><h2>${d.name}</h2><p>${d.dept}</p>
    <p>Consultation &#8377;${FEE}</p></div><a class="primary" href="doctor.html?id=${d.id}">Book ${d.name}</a></section>`).join("");
}

// ---------- choose a time ----------
let first = 0, day = null, time = null;
function initDoctor() {
  const d = DOCTORS.find(x => x.id === new URLSearchParams(location.search).get("id")) || DOCTORS[0];
  $("name").textContent = d.name;
  $("about").innerHTML = `${d.dept}. Consultation &#8377;${FEE}.`;
  save({ doctor: d.name });
  drawDays();
}
function drawDays() {
  $("days").innerHTML = DAYS.slice(first, first + 3)
    .map(d => `<button class="day" aria-pressed="${d === day}" onclick="pickDay('${d}')">${d}</button>`).join("");
}
// BUG C3: the only way to later days is a small arrow with no text and no accessible name.
function moreDays() { first = first ? 0 : 3; drawDays(); }
function pickDay(d) { day = d; time = null; $("picked").textContent = ""; drawDays(); drawTimes(); }
// BUG C2: full times differ from free ones only by a faint colour, and clicking them silently does nothing.
function drawTimes() {
  $("times").innerHTML = TIMES.map(([t, free]) =>
    `<button class="time ${free ? "free" : "full"}" aria-pressed="${t === time}" onclick="pickTime('${t}', ${free})">${t}</button>`).join("");
}
function pickTime(t, free) {
  if (!free) return;
  time = t;
  drawTimes();
  $("picked").textContent = `Selected: ${day}, ${t}`;
}
function toDetails() {
  if (!day || !time) { $("picked").textContent = "Please choose a day and a time first."; return; }
  save({ day, time });
  location.href = "details.html";
}

// ---------- patient details ----------
let agreed = false;
function initDetails() { showVisit(); refresh(); }
// BUG C8: the terms "checkbox" is a plain <div>, so keyboards and screen readers cannot reach it.
function toggleConsent() { agreed = !agreed; refresh(); }
function ready() { return agreed && $("pname").value.trim() && $("dob").value.trim() && $("phone").value.trim(); }
// BUG C7: until everything is filled in, "Continue" is grey, does nothing and never says why.
function refresh() {
  $("box").textContent = agreed ? "\u2713" : "";
  $("go").classList.toggle("off", !ready());
}
// BUG C4: the paid membership is ticked in advance (see details.html).
// BUG C5: the date must be month first (MM/DD/YYYY); neither the field nor the error says so.
// BUG C6: a rejected form is emptied, so everything has to be typed again.
function toReview(ev) {
  ev.preventDefault();
  if (!ready()) return;
  const m = $("dob").value.trim().match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  if (!m || m[1] < 1 || m[1] > 12 || m[2] < 1 || m[2] > 31) {
    ev.target.reset();
    agreed = false;
    refresh();
    $("err").textContent = "Enter a valid date of birth.";
    return;
  }
  save({ plus: $("plus").checked });
  location.href = "review.html";
}

// ---------- review and confirmation ----------
// BUG C10: a booking fee is first mentioned here, in tiny pale text.
function initReview() {
  showVisit();
  const plus = booking().plus ? PLUS : 0;
  $("bill").innerHTML = `<p>Consultation: &#8377;${FEE}</p>${plus ? `<p>Sehat Plus yearly membership: &#8377;${PLUS}</p>` : ""}
    <p class="total">Total: &#8377;${FEE + plus + BOOKING_FEE}</p>
    <p class="fee">Includes a non-refundable online booking fee of &#8377;${BOOKING_FEE}</p>`;
}
function confirmBooking() { location.href = "booked.html"; }
function initBooked() { showVisit(); $("ref").textContent = "SC-48213"; }
