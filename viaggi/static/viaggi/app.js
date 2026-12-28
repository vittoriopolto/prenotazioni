// Salvataggio automatico di città e programma: parte da solo mentre si scrive.
document.querySelectorAll("form.appunti").forEach((form) => {
  const status = form.querySelector(".salvato");
  const pending = new Map();
  let timer = 0, chain = Promise.resolve();

  const show = (text, error = false) => {
    status.textContent = text;
    status.classList.toggle("errore", error);
  };

  async function send() {
    clearTimeout(timer);
    if (!pending.size) return;
    const fields = new Map(pending);
    pending.clear();
    const body = new URLSearchParams([...fields, ["csrfmiddlewaretoken", form.elements.csrfmiddlewaretoken.value]]);
    try {
      const response = await fetch(form.action, {
        method: "POST", body, keepalive: true, headers: { "X-Requested-With": "fetch" },
      });
      if (response.status !== 204) throw new Error(response.status);
      if (!pending.size) show("Salvato");
    } catch {
      // Il testo resta in coda: si ritenta da solo, o alla prossima modifica.
      fields.forEach((value, name) => { if (!pending.has(name)) pending.set(name, value); });
      show("Non salvato, riprovo", true);
      timer = setTimeout(flush, 5000);
    }
  }
  // Un invio alla volta: un testo vecchio non può arrivare dopo quello nuovo.
  const flush = () => { chain = chain.then(send); };

  form.addEventListener("input", (event) => {
    pending.set(event.target.name, event.target.value);
    show("Salvo…");
    clearTimeout(timer);
    timer = setTimeout(flush, 700);
  });
  form.addEventListener("change", flush);
  form.addEventListener("submit", (event) => { event.preventDefault(); flush(); document.activeElement.blur(); });
  // Chi lascia la pagina a metà frase non perde niente.
  addEventListener("pagehide", send);
  addEventListener("beforeunload", (event) => { if (status.classList.contains("errore")) event.preventDefault(); });
});

// Dove il browser non allunga da solo le note mentre si scrive.
if (!CSS.supports("field-sizing", "content")) {
  document.querySelectorAll(".appunti textarea").forEach((area) => {
    const grow = () => { area.style.height = "auto"; area.style.height = `${area.scrollHeight + 2}px`; };
    area.addEventListener("input", grow);
    grow();
  });
}

// Moduli con due date: la seconda segue la prima. La foto scelta si vede subito.
const start = document.getElementById("id_start"), end = document.getElementById("id_end");
if (start && end) {
  const align = () => {
    if (!start.value) return;
    end.min = start.value;
    if (end.value < start.value) end.value = start.value;
  };
  start.addEventListener("change", align);
  align();
}
const image = document.getElementById("id_image"), preview = document.querySelector(".anteprima");
if (image && preview) {
  image.addEventListener("change", () => {
    if (!image.files[0]) return;
    preview.src = URL.createObjectURL(image.files[0]);
    preview.hidden = false;
  });
}

// Calendario: ogni box sta all'altezza della sua settimana; se due si toccano, il secondo scende.
const stack = () => document.querySelectorAll(".corpo").forEach((month) => {
  let free = 0;
  month.querySelectorAll(".box").forEach((box) => {
    box.style.top = "";
    const top = Math.max(box.offsetTop, free);
    box.style.top = `${top}px`;
    free = top + box.offsetHeight + 5;
  });
  month.style.minHeight = `${free}px`;
});
stack();
document.fonts.ready.then(stack);
addEventListener("resize", stack);

// Le spunte aggiornano mesi ed elenco sul posto, senza perdere il punto in cui si era.
const content = document.querySelector("#mesi, #elenco");
const people = document.getElementById("chi"), kinds = document.getElementById("tipi");
let request;
async function refresh(url) {
  request?.abort();
  request = new AbortController();
  try {
    const response = await fetch(url, { signal: request.signal });
    const page = new DOMParser().parseFromString(await response.text(), "text/html").getElementById(content.id);
    if (!page) throw new Error(response.status);
    content.replaceChildren(...page.childNodes);
    history.replaceState(null, "", url);
    stack();
  } catch (error) {
    if (error.name !== "AbortError") location.assign(url);
  }
}
people?.addEventListener("change", () => refresh(`?${new URLSearchParams(new FormData(people))}`));

// Viaggio e lavoro: la scelta resta salvata in questo browser. Un invio alla volta, in ordine.
let saving = Promise.resolve();
kinds?.addEventListener("change", () => {
  const body = new FormData(kinds);
  saving = saving.then(async () => {
    try {
      const response = await fetch(kinds.action, { method: "POST", body, redirect: "manual" });
      if (response.type !== "opaqueredirect") throw new Error(response.status);
      await refresh(location.pathname + location.search);
    } catch {
      kinds.submit();
    }
  });
});
