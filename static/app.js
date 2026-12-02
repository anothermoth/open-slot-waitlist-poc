const banner = document.getElementById("banner");

async function api(path, method = "GET") {
  const res = await fetch(path, { method });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function fmt(iso) {
  const d = new Date(iso);
  return d.toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function card(html) {
  const el = document.createElement("article");
  el.className = "card";
  el.innerHTML = html;
  return el;
}

function render(state) {
  const schedule = document.getElementById("schedule");
  const waitlist = document.getElementById("waitlist");
  const offers = document.getElementById("offers");
  schedule.innerHTML = "";
  waitlist.innerHTML = "";
  offers.innerHTML = "";

  for (const a of state.schedule) {
    const actions = a.status === "booked"
      ? `<div class="row"><button data-cancel="${a.id}">Cancel and offer slot</button></div>`
      : "";
    schedule.append(card(`
      <header><strong>${a.patient_name}</strong><span class="status ${a.status}">${a.status}</span></header>
      <div>${a.provider_name} · ${a.visit_type_name}</div>
      <div class="muted">${fmt(a.start)} · ${a.source}</div>
      ${actions}
    `));
  }

  for (const w of state.waitlist) {
    const provider = w.provider_name || "Any provider";
    waitlist.append(card(`
      <header><strong>${w.patient_name}</strong><span class="status ${w.status}">${w.status}</span></header>
      <div>${provider} · ${w.visit_type_name} · priority ${w.priority}</div>
      <div class="muted">Window ${fmt(w.window_start)} – ${fmt(w.window_end)}</div>
    `));
  }

  if (!state.offers.length) {
    offers.append(card(`<div class="muted">No offers yet. Cancel a booked follow-up with Dr. Lee to start a batch.</div>`));
  }
  for (const o of state.offers) {
    const actions = o.status === "pending"
      ? `<div class="row">
           <button data-confirm="${o.id}">Confirm</button>
           <button class="secondary" data-decline="${o.id}">Decline</button>
         </div>`
      : "";
    offers.append(card(`
      <header><strong>${o.patient_name}</strong><span class="status ${o.status}">${o.status} · batch ${o.batch}</span></header>
      <div>${o.provider_name} · ${o.visit_type_name}</div>
      <div class="muted">${fmt(o.start)}</div>
      ${actions}
    `));
  }
}

async function refresh() {
  const state = await api("/api/state");
  render(state);
}

function show(error) {
  banner.hidden = !error;
  banner.textContent = error || "";
}

document.body.addEventListener("click", async (event) => {
  const t = event.target;
  if (!(t instanceof HTMLElement)) return;
  try {
    show("");
    if (t.id === "reset") {
      const data = await api("/api/reset", "POST");
      render(data.state);
      return;
    }
    if (t.dataset.cancel) {
      const data = await api(`/api/cancel/${t.dataset.cancel}`, "POST");
      render(data.state);
      show(`Offered to ${data.offers.length} patient(s).`);
      return;
    }
    if (t.dataset.confirm) {
      const data = await api(`/api/confirm/${t.dataset.confirm}`, "POST");
      render(data.state);
      show(`Booked back into the EHR as ${data.appointment.id}.`);
      return;
    }
    if (t.dataset.decline) {
      const data = await api(`/api/decline/${t.dataset.decline}`, "POST");
      render(data.state);
      return;
    }
  } catch (err) {
    show(err.message);
  }
});

refresh().catch((err) => show(err.message));
