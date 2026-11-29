(function () {
  function bars(container, counts) {
    container.innerHTML = "";
    const entries = Object.entries(counts || {}).sort((a, b) => b[1] - a[1]);
    const max = entries[0][1] || 1;
    const title = document.createElement("h2");
    title.className = "fb-alaotsikko";
    title.textContent = "Useimmin mainitut vahvuudet";
    const list = document.createElement("div");
    list.className = "fb-palkit";
    entries.forEach(([label, count], index) => {
      const row = document.createElement("div");
      row.className = "fb-palkki" + (index === 0 ? " karki" : "");
      row.innerHTML = '<div class="rivi"><span class="nimi"></span><span class="maara"></span></div><div class="ura"><div class="tayte"></div></div>';
      row.querySelector(".nimi").textContent = label;
      row.querySelector(".maara").textContent = String(count);
      row.querySelector(".tayte").style.width = Math.max(4, (count / max) * 100) + "%";
      list.appendChild(row);
    });
    container.appendChild(title);
    container.appendChild(list);
  }

  function note(el, text) {
    el.innerHTML = "";
    const p = document.createElement("p");
    p.className = "ps-pieni";
    p.textContent = text;
    el.appendChild(p);
  }

  async function load() {
    const el = document.getElementById("cloud");
    try {
      const res = await fetch("/api/public-stats");
      if (!res.ok) return note(el, "Julkiset tilastot eivät ole käytössä.");
      const data = await res.json();
      if (!Object.keys(data.strength_counts || {}).length) return note(el, "Ei vastauksia vielä.");
      bars(el, data.strength_counts);
    } catch (_) {
      note(el, "Tilastoja ei voitu ladata. Päivitä sivu hetken päästä.");
    }
  }
  load();
})();
