"use strict";
/* Osservatorio dei cantieri: globo CesiumJS, mosaici annuali EOX, scene per passaggio dal Planetary Computer. */

const PC_TILE = "https://planetarycomputer.microsoft.com/api/data/v1/item/tiles/WebMercatorQuad/{z}/{x}/{y}@1x";
const ANNI = [2016, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025];   // il 2017 di EOX e' vuoto
const eox = (a) => `https://tiles.maps.eox.at/wmts/1.0.0/${a === 2016 ? "s2cloudless_3857" : `s2cloudless-${a}_3857`}/default/g/{z}/{y}/{x}.jpg`;

const SETTORI = {
  difesa:      { nome: "Difesa",            colore: "#338ced", forma: "quadrato" },
  aerospazio:  { nome: "Aerospazio",        colore: "#e76624", forma: "triangolo" },
  ai:          { nome: "Data center AI",    colore: "#00a888", forma: "esagono" },
  immobiliare: { nome: "Immobiliare",       colore: "#d28e05", forma: "cerchio" },
  hospitality: { nome: "Hospitality",       colore: "#e24d8b", forma: "rombo" },
  controllo:   { nome: "Controlli del metodo", colore: "#9aa3ad", forma: "croce" },
};
const SENSORI = {
  S2: { nome: "Sentinel-2", corto: "S2", nota: "10 m", coll: "sentinel-2-l2a",
        resa: [["assets", "B04"], ["assets", "B03"], ["assets", "B02"], ["nodata", "0"], ["color_formula", "Gamma RGB 3.2 Saturation 0.8 Sigmoidal RGB 25 0.35"]],
        resaPrima: [["assets", "B04"], ["assets", "B03"], ["assets", "B02"], ["nodata", "0"], ["color_formula", "Gamma RGB 3.7 Saturation 1.5 Sigmoidal RGB 15 0.35"]],
        credito: "Copernicus Sentinel-2 L2A" },
  LS: { nome: "Landsat 8/9", corto: "LS", nota: "30 m", coll: "landsat-c2-l2",
        resa: [["assets", "red"], ["assets", "green"], ["assets", "blue"], ["nodata", "0"], ["color_formula", "gamma RGB 2.7, saturation 1.5, sigmoidal RGB 15 0.55"]],
        credito: "Landsat 8/9 C2 L2, USGS" },
  S1: { nome: "Sentinel-1", corto: "S1", nota: "radar", coll: "sentinel-1-rtc",
        resa: [["expression", "0.03 + log (10e-4 - log (0.05 / (0.02 + 2 * vv)));0.05 + exp (0.25 * (log (0.01 + 2 * vv) + log (0.02 + 5 * vh)));1 - log (0.05 / (0.045 - 0.9 * vv))"],
               ["rescale", "0,.8000"], ["rescale", "0,1.000"], ["rescale", "0,1.000"], ["asset_as_band", "true"]],
        credito: "Copernicus Sentinel-1 RTC" },
};
const CORSIE = ["S2", "LS", "S1"];
// A.7: immagini d'archivio sotto il metro (Esri World Imagery Wayback, 199 versioni dal 2014): solo da guardare,
// non sono dati aperti e non entrano nelle misure
const WAYBACK = "https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json";
let versioni = null;
// E.9: riprese sotto il metro del sito aperto, con la data VERA di acquisizione (sito/dati/metro/<id>.json)
let metro = null;
const URL_NAIP = (item) => `${PC_TILE}?collection=naip&item=${encodeURIComponent(item)}&assets=image&asset_bidx=${encodeURIComponent("image|1,2,3")}&nodata=0`;
// rampa della data del cambiamento: 2019 scuro e recessivo, oggi chiaro (deve coincidere con RAMPA di osserva.py)
const RAMPA = ["#7a1252", "#e74c3c", "#fdae61", "#ffeca0"];

const $ = (s) => document.querySelector(s);
const num = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 1 });
const num0 = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 0 });
const metri = (x) => `${new Intl.NumberFormat("it-IT", { maximumFractionDigits: 2 }).format(x)} m`;   // 0,34 m, non 0,3
const ha = (x) => (x == null ? "—" : `${(x >= 100 ? num0 : num).format(x)} ha`);
const dataIt = (d) => (d ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : "—");
const meseIt = (d) => (d ? (d.length >= 7 ? `${d.slice(5, 7)}/${d.slice(0, 4)}` : d) : "—");
const giorni = (d) => Date.parse(d + "T00:00:00Z") / 864e5;
const oggi = () => new Date().toISOString().slice(0, 10);
const riduciMoto = matchMedia("(prefers-reduced-motion: reduce)").matches;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const stato = {
  siti: [], filtro: new Set(Object.keys(SETTORI)), ordine: "attivi", cerca: "",
  scelto: null, usati: { S2: [], LS: [], S1: [] }, sel: { A: null, B: null }, lato: "B",
  confronto: true, cambio: true, intervallo: "tutto", anno: 2025, divisore: 0.5, altaRis: false,
};
let viewer, strato = {};

/* ---------------------------------------------------------------- globo */

function avvisa(testo) {
  const a = $("#avviso");
  a.textContent = testo;
  a.hidden = !testo;
  if (testo) setTimeout(() => { if (a.textContent === testo) a.hidden = true; }, 9000);
}

// quota minima della telecamera: con il campo visivo di 60° su 1440 px, a 1200 m un pixel dello schermo copre ~1 m
// (un pixel di Sentinel-2 ne occupa gia' 10); a 300 m ~0,24 m, il dettaglio del livello 19 di Esri Wayback
const QUOTA_MINIMA = { satelliti: 1200, altaRis: 300 };

function quotaMinima() {
  const m = QUOTA_MINIMA[stato.altaRis ? "altaRis" : "satelliti"];
  viewer.scene.screenSpaceCameraController.minimumZoomDistance = m;
  const c = viewer.camera.positionCartographic;
  if (c.height < m) viewer.camera.setView({
    destination: Cesium.Cartesian3.fromRadians(c.longitude, c.latitude, m),
    orientation: { heading: viewer.camera.heading, pitch: viewer.camera.pitch, roll: viewer.camera.roll },
  });
}

function provider(url, credito, opz = {}) {
  return new Cesium.UrlTemplateImageryProvider({
    url, tilingScheme: new Cesium.WebMercatorTilingScheme(), maximumLevel: opz.max ?? 16,
    minimumLevel: opz.min ?? 0, rectangle: opz.rettangolo, credit: new Cesium.Credit(credito),
  });
}

function avviaGlobo() {
  if (typeof Cesium === "undefined") throw new Error("Cesium non caricato");
  viewer = new Cesium.Viewer("globo", {
    baseLayer: false, baseLayerPicker: false, geocoder: false, homeButton: false, sceneModePicker: false,
    navigationHelpButton: false, animation: false, timeline: false, fullscreenButton: false, infoBox: false,
    selectionIndicator: false, requestRenderMode: true, maximumRenderTimeChange: Infinity,
    creditContainer: document.createElement("div"),
  });
  const sc = viewer.scene;
  sc.globe.baseColor = Cesium.Color.fromCssColorString("#0b0e12");
  sc.globe.maximumScreenSpaceError = 1.5;
  sc.globe.showGroundAtmosphere = true;
  sc.backgroundColor = Cesium.Color.BLACK;
  sc.screenSpaceCameraController.minimumZoomDistance = QUOTA_MINIMA.satelliti;
  viewer.cesiumWidget.screenSpaceEventHandler.removeInputAction(Cesium.ScreenSpaceEventType.LEFT_DOUBLE_CLICK);
  strato.base = viewer.imageryLayers.addImageryProvider(provider(eox(stato.anno), creditoEox(stato.anno), { max: 15 }));
  strato.nomi = viewer.imageryLayers.addImageryProvider(provider(
    "https://tiles.maps.eox.at/wmts/1.0.0/overlay_bright_3857/default/g/{z}/{y}/{x}.png",
    "Nomi e confini © OpenStreetMap, EOX", { max: 15 }));
  strato.nomi.alpha = 0.85;
  viewer.camera.setView({ destination: Cesium.Cartesian3.fromDegrees(22, 30, 16_500_000) });

  const h = new Cesium.ScreenSpaceEventHandler(sc.canvas);
  h.setInputAction((e) => {
    const p = sc.pick(e.position);
    if (p && p.id && p.id.sitoId) apri(p.id.sitoId);
  }, Cesium.ScreenSpaceEventType.LEFT_CLICK);
  h.setInputAction((e) => {
    const p = sc.pick(e.endPosition);
    sc.canvas.style.cursor = p && p.id && p.id.sitoId ? "pointer" : "";
  }, Cesium.ScreenSpaceEventType.MOUSE_MOVE);
  aggiornaCrediti();
}

function creditoEox(a) {
  return `Sentinel-2 cloudless ${a} by EOX IT Services GmbH (contiene dati Copernicus Sentinel modificati ${a}), ${a === 2016 ? "CC BY 4.0" : "CC BY-NC-SA 4.0"}`;
}

function aggiornaCrediti() {
  const voci = new Set([creditoEox(stato.anno), "Nomi © OpenStreetMap"]);
  for (const k of ["A", "B"]) {
    const o = stato.sel[k];
    if (!o) continue;
    if (!stato.altaRis) { voci.add(`${SENSORI[o[1]].credito}, Microsoft Planetary Computer`); continue; }
    const rp = ripresa(o[0]);
    voci.add(rp?.tipo === "naip" ? "NAIP, USDA Farm Production and Conservation, Microsoft Planetary Computer, non entra nelle misure"
      : rp?.tipo === "wms" ? `Ortofoto © ${rp.fonte}, non entra nelle misure`
      : "Esri World Imagery Wayback (Esri, Vantor, Earthstar Geographics e fornitori locali), non entra nelle misure");
  }
  voci.add("CesiumJS");
  $("#crediti").textContent = [...voci].join(" · ");
}

function cambiaAnno(a) {
  stato.anno = a;
  const vecchio = strato.base;
  strato.base = viewer.imageryLayers.addImageryProvider(provider(eox(a), creditoEox(a), { max: 15 }), 0);
  viewer.imageryLayers.remove(vecchio, true);
  document.querySelectorAll("#anni button").forEach((b) => b.setAttribute("aria-pressed", String(+b.dataset.anno === a)));
  aggiornaCrediti();
  viewer.scene.requestRender();
}

function disegnaForma(forma, colore, lato = 18, anello = "#07090b") {
  const c = document.createElement("canvas");
  const d = window.devicePixelRatio || 1;
  c.width = c.height = lato * d;
  const x = c.getContext("2d");
  x.scale(d, d);
  const m = lato / 2, r = lato / 2 - 3;
  x.beginPath();
  if (forma === "cerchio") x.arc(m, m, r, 0, Math.PI * 2);
  else if (forma === "quadrato") x.rect(m - r * 0.85, m - r * 0.85, r * 1.7, r * 1.7);
  else if (forma === "rombo") { x.moveTo(m, m - r); x.lineTo(m + r, m); x.lineTo(m, m + r); x.lineTo(m - r, m); x.closePath(); }
  else if (forma === "triangolo") { x.moveTo(m, m - r); x.lineTo(m + r, m + r * 0.8); x.lineTo(m - r, m + r * 0.8); x.closePath(); }
  else if (forma === "esagono") { for (let i = 0; i < 6; i++) { const a = Math.PI / 3 * i + Math.PI / 6; x[i ? "lineTo" : "moveTo"](m + r * Math.cos(a), m + r * Math.sin(a)); } x.closePath(); }
  else { const s = r * 0.42; x.moveTo(m - s, m - r); x.lineTo(m + s, m - r); x.lineTo(m + s, m - s); x.lineTo(m + r, m - s); x.lineTo(m + r, m + s); x.lineTo(m + s, m + s); x.lineTo(m + s, m + r); x.lineTo(m - s, m + r); x.lineTo(m - s, m + s); x.lineTo(m - r, m + s); x.lineTo(m - r, m - s); x.lineTo(m - s, m - s); x.closePath(); }
  x.lineWidth = 2.5; x.strokeStyle = anello; x.stroke();
  x.fillStyle = colore; x.fill();
  return c;
}

function iconaHtml(settore, lato = 12) {
  const s = SETTORI[settore] || SETTORI.controllo;
  const c = disegnaForma(s.forma, s.colore, lato + 4, "transparent");
  return `<img class="forma" alt="" src="${c.toDataURL()}" width="${lato + 4}" height="${lato + 4}">`;
}

function segnaposti() {
  for (const s of stato.siti) {
    const st = SETTORI[s.settore] || SETTORI.controllo;
    s._entita = viewer.entities.add({
      // 30 m sopra l'ellissoide e col test di profondita': senza, i segnaposti dell'altra faccia del globo si vedevano attraverso la Terra
      position: Cesium.Cartesian3.fromDegrees(s.lon, s.lat, 30),
      billboard: { image: disegnaForma(st.forma, st.colore) },
      label: {
        text: s.nome, font: "500 13px Archivo, Arial, sans-serif", fillColor: Cesium.Color.fromCssColorString("#e9ecef"),
        outlineColor: Cesium.Color.BLACK, outlineWidth: 3, style: Cesium.LabelStyle.FILL_AND_OUTLINE,
        horizontalOrigin: Cesium.HorizontalOrigin.LEFT, pixelOffset: new Cesium.Cartesian2(14, 0),
        distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 2_600_000),
      },
    });
    s._entita.sitoId = s.id;
  }
}

/* ---------------------------------------------------------------- elenco */

function visibili() {
  const q = stato.cerca.trim().toLowerCase();
  const v = stato.siti.filter((s) => stato.filtro.has(s.settore) &&
    (!q || `${s.nome} ${s.luogo} ${s.paese} ${s.committente}`.toLowerCase().includes(q)));
  const chiave = {
    attivi: (s) => -((s.sintesi?.ha_allerta ?? -1) * 1000 + (s.sintesi?.ha_ultimi_12_mesi ?? 0)),
    ettari: (s) => -(s.sintesi?.ha_cambiati ?? -1),
    recenti: (s) => -(s.sintesi?.inizio_misurato ? giorni(s.sintesi.inizio_misurato) : -1e9),
    nome: () => 0,
  }[stato.ordine];
  return v.sort((a, b) => chiave(a) - chiave(b) || a.nome.localeCompare(b.nome, "it"));
}

function rendiFiltri() {
  const conti = {};
  for (const s of stato.siti) conti[s.settore] = (conti[s.settore] || 0) + 1;
  $("#filtri").innerHTML = Object.entries(SETTORI).filter(([k]) => conti[k]).map(([k, s]) =>
    `<button type="button" class="filtro" data-settore="${k}" aria-pressed="${stato.filtro.has(k)}">${iconaHtml(k)}${esc(s.nome)} <span class="quanti">${conti[k]}</span></button>`).join("");
}

function rendiElenco() {
  const v = visibili();
  const vis = new Set(v.map((s) => s.id));
  for (const s of stato.siti) if (s._entita) s._entita.show = vis.has(s.id);
  viewer?.scene.requestRender();
  $("#elenco").innerHTML = v.map((s) => {
    const x = s.sintesi || {};
    const recenti = x.ha_allerta ?? null;
    return `<li><button type="button" class="riga" data-id="${esc(s.id)}" aria-current="${stato.scelto?.id === s.id}">
      ${iconaHtml(s.settore)}
      <span><span class="nome">${esc(s.nome)}</span><span class="dove">${esc(s.luogo)} · ${esc(s.paese)}</span></span>
      <span class="valori"><span class="ettari">${x.ha_cambiati == null ? "in misura" : ha(x.ha_cambiati)}</span>
      <span class="recenti${recenti > 0 ? " vivo" : ""}">${recenti == null ? "" : recenti > 0 ? `in allerta ${ha(recenti)}` : "fermo ora"}</span></span>
    </button></li>`;
  }).join("");
  $("#elenco-vuoto").hidden = v.length > 0;
  $("#stato-elenco").textContent = `${v.length} cantieri su ${stato.siti.length} · ordinati per ${$("#ordina").selectedOptions[0].textContent.toLowerCase()}`;
}

/* ---------------------------------------------------------------- scheda */

async function apri(id, daHash = false) {
  const base = stato.siti.find((s) => s.id === id);
  if (!base) return;
  $("#vista-elenco").hidden = true;
  $("#vista-scheda").hidden = false;
  $("#scheda").innerHTML = `<p class="piccolo">Carico le misure di ${esc(base.nome)}…</p>`;
  if (!daHash) history.replaceState(null, "", `#${encodeURIComponent(id)}`);
  volaA(base);
  const fm = fetch(`dati/metro/${encodeURIComponent(id)}.json`, { cache: "no-cache" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  let d;
  try {
    const r = await fetch(`dati/siti/${encodeURIComponent(id)}.json`, { cache: "no-cache" });
    if (!r.ok) throw new Error(r.status);
    d = await r.json();
    metro = await fm;
  } catch (e) {
    $("#scheda").innerHTML = `<p class="esito-dubbio">Le misure di ${esc(base.nome)} non si caricano (${esc(e.message)}). Ricarica la pagina; se resta così, il giro di aggiornamento non le ha ancora scritte.</p>`;
    return;
  }
  stato.scelto = d;
  for (const k of CORSIE) stato.usati[k] = d.oss.filter((o) => o[1] === k && o[4] != null && o[3] > 0);
  scegliPassaggiIniziali();
  rendiScheda(d);
  await mostraCambio(d);
  impostaTempoSito(true);
  aggiornaScene();
  rendiElenco();
  for (const s of stato.siti) if (s._entita) s._entita.label.show = s.id !== id;
  if (!daHash) $("#indietro").focus({ preventScroll: true });
}

function chiudi() {
  stato.scelto = null;
  metro = null;
  stato.sel = { A: null, B: null };
  $("#vista-scheda").hidden = true;
  $("#vista-elenco").hidden = false;
  history.replaceState(null, "", location.pathname + location.search);
  for (const k of ["scenaA", "scenaB", "cambio", "riquadro", "poligono"]) togli(k);
  for (const s of stato.siti) if (s._entita) s._entita.label.show = true;
  impostaTempoSito(false);
  rendiElenco();
  aggiornaLettura();
  aggiornaCrediti();
  viewer.scene.requestRender();
}

function volaA(s) {
  const [W, S, E, N] = s.riquadro || [s.lon - 0.02, s.lat - 0.02, s.lon + 0.02, s.lat + 0.02];
  const dx = (E - W) * 0.9, dy = (N - S) * 0.9;
  viewer.camera.flyTo({ destination: Cesium.Rectangle.fromDegrees(W - dx, S - dy, E + dx, N + dy), duration: riduciMoto ? 0 : 2.4 });
}

function scegliPassaggiIniziali() {
  const s2 = stato.usati.S2.length ? stato.usati.S2 : stato.usati.LS;
  const limpidi = s2.filter((o) => o[3] >= 0.95);
  const rif = limpidi.find((o) => o[0] < "2019-01-01") || s2[0] || null;
  const ultimi = limpidi.length ? limpidi : s2;
  stato.sel = { A: rif, B: ultimi[ultimi.length - 1] || null };
  stato.lato = "B";
}

function scarto(dich, mis) {
  if (!dich || !mis) return "";
  const d = giorni(dich.length === 4 ? `${dich}-07-01` : `${dich.slice(0, 7)}-15`);
  const mesi = Math.round((giorni(mis) - d) / 30.44);
  if (Math.abs(mesi) <= 1) return "lo stesso mese dichiarato";
  return mesi > 0 ? `${mesi} mesi dopo la data dichiarata` : `${-mesi} mesi prima della data dichiarata`;
}

function rendiScheda(d) {
  const x = d.sintesi, st = SETTORI[d.settore] || SETTORI.controllo;
  const quota = x.ha_area ? (100 * x.ha_cambiati / x.ha_area) : 0;
  const atteso = d.atteso ? `<p class="piccolo ${(d.atteso === "fermo") === (quota < 2) ? "esito-buono" : "esito-dubbio"}">Controllo ${d.atteso === "fermo" ? "negativo: deve restare vicino allo zero" : "positivo: deve cambiare vicino alla data dichiarata"}. Esito: ${num.format(quota)}% del riquadro cambiato.</p>` : "";
  const righeSens = CORSIE.map((k) => {
    const s = d.sensori[k] || {};
    return `<tr><td>${SENSORI[k].nome} <span class="piccolo">${SENSORI[k].nota}</span></td><td class="n">${num0.format(s.usati ?? 0)} / ${num0.format(s.passaggi ?? 0)}</td><td class="n">${dataIt(s.ultimo)}</td><td class="n">${ha(s.ha_cambiati)}</td></tr>`;
  }).join("");
  $("#scheda").innerHTML = `
    <p class="settore-etichetta">${iconaHtml(d.settore)}${esc(st.nome)}</p>
    <h2>${esc(d.nome)}</h2>
    <p class="dove">${esc(d.luogo)} · ${esc(d.paese)}${d.committente ? ` · ${esc(d.committente)}` : ""}</p>
    <p class="cosa">${esc(d.cosa)}</p>
    ${atteso}
    ${d.poligono ? `<p class="piccolo">Cifre contate dentro il poligono OpenStreetMap <a href="https://www.openstreetmap.org/${esc(d.poligono.osm.split(" ")[0])}" target="_blank" rel="noopener noreferrer">${esc(d.poligono.osm)}</a> (${ha(d.poligono.ettari)}, contorno ambra); il riquadro bianco serve alle immagini.</p>` : ""}
    <dl class="letture">
      <div><dt>Cambiati dal 2019</dt><dd><span class="grande num">${ha(x.ha_cambiati)}</span><span class="nota">su ${ha(x.ha_area)} ${d.poligono ? "del poligono del cantiere" : "del riquadro"}, ${num.format(quota)}%; ${ha(x.ha_ultimi_12_mesi)} iniziati negli ultimi 12 mesi</span></dd></div>
      <div><dt>Confermati da ottico e radar</dt><dd><span class="grande num">${ha(x.ha_confermati)}</span><span class="nota">solo ottico ${ha(x.ha_solo_ottico)} · solo radar ${ha(x.ha_solo_radar)}</span></dd></div>
      <div><dt>In allerta adesso</dt><dd><span class="grande num">${ha(x.ha_allerta)}</span><span class="nota">${["S2", "S1"].filter((k) => x.allerta?.[k]).map((k) => `${SENSORI[k].corto} del ${dataIt(x.allerta[k].data)}: ${ha(x.allerta[k].ha)}`).join(" · ") || "nessun passaggio recente"}; fuori soglia da almeno 3 passaggi, non ancora confermati</span></dd></div>
      <div><dt>Inizio dei lavori</dt><dd><span class="grande num">${x.inizio_misurato ? dataIt(x.inizio_misurato) : "—"}</span><span class="nota">${x.inizio_misurato ? `misurato: ${esc(x.inizio_misurato_da)}${x.meta_misurata ? `, metà il ${dataIt(x.meta_misurata)}` : ""}; dichiarato ${meseIt(d.inizio_lavori)}, ${scarto(d.inizio_lavori, x.inizio_misurato)}` : `meno di 1 ha confermato da ottico e radar; dichiarato ${meseIt(d.inizio_lavori)}`}</span></dd></div>
    </dl>
    <div class="sezione"><h3>Ettari cambiati, mese per mese</h3><div class="grafico" id="grafico"></div></div>
    <div class="sezione"><h3>Passaggi dei satelliti</h3>
      <table class="sensori"><thead><tr><th>Satellite</th><th class="n">usati / tutti</th><th class="n">ultimo</th><th class="n">cambiati</th></tr></thead><tbody>${righeSens}</tbody></table>
      <p class="piccolo">Un passaggio è «usato» quando almeno un quarto del riquadro è senza nuvole (ottici) o coperto (radar). Aggiornato il ${dataIt(d.aggiornato)}.</p>
    </div>
    ${rendiMetro()}
    ${d.perche_conta ? `<div class="sezione"><h3>Perché conta</h3><p>${esc(d.perche_conta)}</p><p class="piccolo">Stato dichiarato: ${esc(d.stato || "—")}</p>${d.nota ? `<p class="piccolo">${esc(d.nota)}</p>` : ""}</div>` : ""}
    ${d.fonti?.length ? `<div class="sezione"><h3>Fonti</h3><ul class="fonti">${d.fonti.map((f) => `<li><a href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">${esc(f.titolo || f.url)}</a></li>`).join("")}</ul><p class="piccolo">Coordinate: ${esc(d.verifica_coordinate)}</p></div>` : ""}
    <div class="sezione"><h3>Metodo ${esc(d.metodo)}</h3><p class="piccolo">Per ogni pixel di 10 m e ogni satellite si stima il ciclo delle stagioni del 2017-2018. Un passaggio successivo è fuori soglia quando se ne allontana oltre il 99% statistico e di almeno ~0,15-0,2 di riflettanza (ottici) o ~4,5 dB (radar). Il cambiamento è confermato quando resta fuori soglia in almeno il 90% dei passaggi dei 120 giorni seguenti; la data è quella del primo passaggio fuori soglia. Il radar ha un modello per ogni orbita e un pixel cambia quando lo confermano almeno due orbite, cioè due geometrie di vista. Dove esiste il poligono OpenStreetMap del cantiere, le cifre si contano lì dentro. L'inizio dei lavori misurato è il giorno in cui si raggiunge il 10% degli ettari confermati da ottico e radar. Soglie tarate su tre luoghi fermi (Firenze, Acropoli, vigneti di Barolo: falsi fra 0,0% e 3,2% per satellite) e due cantieri dalla data nota (Tesla a Grünheide e ad Austin: data misurata fra 2 e 36 giorni dopo quella vera).</p></div>`;
  disegnaGrafico(x.curva_mensile || []);
}

// C: quanto e' vecchia l'immagine sotto il metro, perche' un dettaglio di 0,3 m di due anni fa non dice com'e' oggi
function rendiMetro() {
  const r = metro?.riprese || [];
  const nota = `<p class="piccolo">Si guardano con «Alta risoluzione»: per ogni scena compare l'ultima ripresa sotto il metro fatta entro quel giorno, con la sua data vera. Fonti gratuite: Esri World Imagery Wayback (letta la data di ripresa in ogni versione in cui l'immagine del cantiere cambia, fra le ${num0.format(metro?.versioni_totali || 0)} dal 2014) e, negli Stati Uniti, NAIP. Si rinnovano da pochi mesi a qualche anno e non entrano nelle misure.</p>`;
  if (!metro) return `<div class="sezione"><h3>Immagini sotto il metro</h3><p class="piccolo">L'elenco delle riprese di questo sito non si carica: il giro di aggiornamento non l'ha ancora scritto.</p></div>`;
  if (!r.length) return `<div class="sezione"><h3>Immagini sotto il metro</h3><p>Nessuna ripresa gratuita a 1 m o meglio sul centro del sito.</p>${nota}</div>`;
  const u = r[r.length - 1];
  return `<div class="sezione"><h3>Immagini sotto il metro</h3>
    <p><span class="num">${num0.format(r.length)}</span> riprese dal ${r[0].data.slice(0, 4)}; l'ultima del <span class="num">${dataIt(u.data)}</span>, ${durata(giorni(oggi()) - giorni(u.data))} fa, ${metri(u.ris)}, ${esc(u.fonte)}.</p>
    ${nota}</div>`;
}

/* ---------------------------------------------------------------- grafico mensile */

function disegnaGrafico(mesi) {
  const g = $("#grafico");
  if (!mesi.length) { g.innerHTML = `<p class="piccolo">Nessun pixel cambiato dal 2019: la curva è piatta a zero.</p>`; return; }
  const L = 344, A = 150, sx = 8, dx = 44, sy = 12, gy = 22;
  const max = Math.max(1, ...mesi.map((m) => m[1]));
  const passo = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000].find((p) => max / p <= 4) || 10000;
  const top = Math.ceil(max / passo) * passo;
  const X = (i) => sx + (L - sx - dx) * (i / Math.max(1, mesi.length - 1));
  const Y = (v) => sy + (A - sy - gy) * (1 - v / top);
  let gr = "";
  for (let v = 0; v <= top + 1e-9; v += passo) gr += `<line class="griglia" x1="${sx}" x2="${L - dx}" y1="${Y(v)}" y2="${Y(v)}"/><text class="asse" x="${L - dx + 6}" y="${Y(v) + 4}">${num0.format(v)}</text>`;
  const anni = mesi.map((m, i) => [m[0], i]).filter(([m]) => m.endsWith("-01"));
  for (const [m, i] of anni) gr += `<text class="asse" x="${X(i)}" y="${A - 6}" text-anchor="middle">${m.slice(0, 4)}</text>`;
  const area = `M${X(0)},${Y(0)} ` + mesi.map((m, i) => `L${X(i)},${Y(m[1])}`).join(" ") + ` L${X(mesi.length - 1)},${Y(0)} Z`;
  const linea = mesi.map((m, i) => `${i ? "L" : "M"}${X(i)},${Y(m[2])}`).join(" ");
  const u = mesi[mesi.length - 1];
  g.innerHTML = `<div class="legenda-grafico"><span><i style="background:rgb(255 181 71 / .22)"></i>almeno un satellite</span><span><i style="background:var(--accento);height:2px"></i>ottico e radar</span></div>
    <svg viewBox="0 0 ${L} ${A}" role="img" aria-label="Ettari cambiati cumulati per mese: ${ha(u[1])} con almeno un satellite, ${ha(u[2])} confermati da ottico e radar a ${meseIt(u[0])}">
      ${gr}<path class="serie-uno" d="${area}"/><path class="serie-due" d="${linea}"/>
      <line class="croce" id="g-croce" y1="${sy}" y2="${A - gy}" visibility="hidden"/><circle class="punto" id="g-punto" r="4" visibility="hidden"/>
      <rect x="${sx}" y="0" width="${L - sx - dx}" height="${A}" fill="transparent" id="g-area"/>
    </svg><div class="tip" id="g-tip" hidden></div>`;
  const svg = g.querySelector("svg"), tip = $("#g-tip"), croce = $("#g-croce"), punto = $("#g-punto");
  const mostra = (ev) => {
    const r = svg.getBoundingClientRect();
    const xv = (ev.clientX - r.left) * (L / r.width);
    const i = Math.max(0, Math.min(mesi.length - 1, Math.round((xv - sx) / ((L - sx - dx) / Math.max(1, mesi.length - 1)))));
    const m = mesi[i];
    croce.setAttribute("x1", X(i)); croce.setAttribute("x2", X(i)); croce.setAttribute("visibility", "visible");
    punto.setAttribute("cx", X(i)); punto.setAttribute("cy", Y(m[2])); punto.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.innerHTML = `${meseIt(m[0])}<br>almeno un satellite <b>${ha(m[1])}</b><br>ottico e radar <b>${ha(m[2])}</b>`;
    const px = X(i) * r.width / L;
    tip.style.left = `${Math.min(px + 12, r.width - 160)}px`;
    tip.style.top = `${Y(m[1]) * r.height / A - 10}px`;
  };
  $("#g-area").addEventListener("pointermove", mostra);
  $("#g-area").addEventListener("pointerleave", () => { tip.hidden = true; croce.setAttribute("visibility", "hidden"); punto.setAttribute("visibility", "hidden"); });
}

/* ---------------------------------------------------------------- strati del sito */

function togli(k) {
  if (strato[k]) {
    if (strato[k] instanceof Cesium.ImageryLayer) viewer.imageryLayers.remove(strato[k], true);
    else if (strato[k] instanceof Cesium.CustomDataSource) viewer.dataSources.remove(strato[k], true);
    else viewer.entities.remove(strato[k]);
    strato[k] = null;
  }
}

async function mostraCambio(d) {
  togli("cambio"); togli("riquadro"); togli("poligono");
  const [W, S, E, N] = d.riquadro;
  strato.riquadro = viewer.entities.add({
    polyline: { positions: Cesium.Cartesian3.fromDegreesArray([W, S, E, S, E, N, W, N, W, S]), width: 1.5,
                material: Cesium.Color.fromCssColorString("#e9ecef").withAlpha(d.poligono ? 0.35 : 0.9), clampToGround: true },
  });
  if (d.poligono) {   // E.8: le cifre si contano dentro il poligono OSM del cantiere
    const gj = d.poligono.geojson;
    const anelli = (gj.type === "MultiPolygon" ? gj.coordinates : [gj.coordinates]).map((p) => p[0]);
    strato.poligono = new Cesium.CustomDataSource("poligono");
    for (const a of anelli) strato.poligono.entities.add({ polyline: { positions: Cesium.Cartesian3.fromDegreesArray(a.flat()), width: 2,
      material: Cesium.Color.fromCssColorString("#ffb547"), clampToGround: true } });
    viewer.dataSources.add(strato.poligono);
  }
  try {
    const p = await Cesium.SingleTileImageryProvider.fromUrl(`dati/siti/${encodeURIComponent(d.id)}.png?${d.aggiornato}`,
      { rectangle: Cesium.Rectangle.fromDegrees(W, S, E, N), credit: "Osservatorio dei cantieri, metodo " + d.metodo });
    if (stato.scelto?.id !== d.id) return;
    strato.cambio = viewer.imageryLayers.addImageryProvider(p);
    strato.cambio.magnificationFilter = Cesium.TextureMagnificationFilter.NEAREST;
    strato.cambio.minificationFilter = Cesium.TextureMinificationFilter.NEAREST;
    strato.cambio.show = stato.cambio;
  } catch (e) {
    avvisa("La mappa del cambiamento di questo cantiere non si carica: restano le scene dei satelliti.");
  }
}

function urlScena(o) {
  const [data, sigla, id] = o;
  const c = SENSORI[sigla];
  const resa = sigla === "S2" && data < "2022-01-25" ? c.resaPrima : c.resa;
  return `${PC_TILE}?` + [["collection", c.coll], ["item", id], ...resa].map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
}

async function caricaWayback() {
  if (versioni) return versioni;
  const r = await fetch(WAYBACK);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const d = await r.json();
  versioni = Object.entries(d).map(([num, v]) => ({ num: Number(num), data: (v.itemTitle.match(/\d{4}-\d{2}-\d{2}/) || [""])[0],
    url: v.itemURL.replace("{level}", "{z}").replace("{row}", "{y}").replace("{col}", "{x}") }))
    .filter((v) => v.data).sort((a, b) => a.data.localeCompare(b.data));
  return versioni;
}

function versione(data) {
  let v = versioni[0];
  for (const x of versioni) if (x.data <= data) v = x;
  return v;
}

// l'ultima ripresa sotto il metro fatta entro il giorno della scena; se non ce n'e', la prima che esiste
function ripresa(data) {
  const r = metro?.riprese || [];
  let x = null;
  for (const y of r) if (y.data <= data) x = y;
  return x || r[0] || null;
}

function urlRipresa(rp) {
  if (!rp) return null;
  return rp.tipo === "naip" ? URL_NAIP(rp.rif) : versioni?.find((v) => v.num === rp.rif)?.url || null;
}

function durata(g) {
  g = Math.abs(Math.round(g));
  if (g < 60) return `${g} ${g === 1 ? "giorno" : "giorni"}`;
  if (g < 730) return `${Math.round(g / 30.44)} mesi`;
  return `${num.format(g / 365.25)} anni`;
}

function strScena(o, lato) {
  const [W, S, E, N] = stato.scelto.riquadro;
  const dx = (E - W) * 2.5, dy = (N - S) * 2.5;
  const rett = Cesium.Rectangle.fromDegrees(W - dx, S - dy, E + dx, N + dy);
  if (stato.altaRis && versioni) {
    const rp = ripresa(o[0]), url = urlRipresa(rp);
    const l = viewer.imageryLayers.addImageryProvider(rp?.tipo === "wms"
      ? new Cesium.WebMapServiceImageryProvider({ url: rp.rif.url, layers: rp.rif.layer, parameters: { format: "image/jpeg" },
          tilingScheme: new Cesium.WebMercatorTilingScheme(), rectangle: rett, minimumLevel: 8, maximumLevel: 20, credit: new Cesium.Credit(rp.fonte) })
      : url ? provider(url, rp.tipo === "naip" ? "NAIP, USDA, Microsoft Planetary Computer" : "Esri World Imagery Wayback", { min: 8, max: rp.tipo === "naip" ? 18 : 19, rettangolo: rett })
      : provider(versione(o[0]).url, "Esri World Imagery Wayback", { min: 8, max: 19, rettangolo: rett }));
    l.splitDirection = lato;
    return l;
  }
  const p = provider(urlScena(o), `${SENSORI[o[1]].credito}, Microsoft Planetary Computer`,
    { min: 8, max: 16, rettangolo: rett });
  let segnalato = false;
  p.errorEvent.addEventListener(() => {
    if (!segnalato) { segnalato = true; avvisa(`Il Planetary Computer non risponde per la scena ${SENSORI[o[1]].nome} del ${dataIt(o[0])}: sotto resta il mosaico annuale.`); }
  });
  const l = viewer.imageryLayers.addImageryProvider(p);
  l.splitDirection = lato;
  return l;
}

function aggiornaScene() {
  togli("scenaA"); togli("scenaB");
  if (!stato.scelto) return;
  const { A, B } = stato.sel;
  const S = Cesium.SplitDirection;
  if (stato.confronto && A) strato.scenaA = strScena(A, S.LEFT);
  if (B) strato.scenaB = strScena(B, stato.confronto && A ? S.RIGHT : S.NONE);
  if (strato.cambio) {
    viewer.imageryLayers.raiseToTop(strato.cambio);
    strato.cambio.splitDirection = stato.confronto && A ? S.RIGHT : S.NONE;
  }
  viewer.scene.splitPosition = stato.divisore;
  const div = $("#divisore");
  div.hidden = !(stato.confronto && A && B);
  posizionaDivisore();
  for (const k of ["A", "B"]) {
    const o = stato.sel[k];
    const rp = o && stato.altaRis && versioni ? ripresa(o[0]) : null;
    $(`#lato-${k} span`).textContent = rp ? `≤1 m ${dataIt(rp.data)}` : o ? `${SENSORI[o[1]].corto} ${dataIt(o[0])}` : "—";
  }
  $("#lato-A").hidden = !stato.confronto;
  aggiornaLettura();
  aggiornaCrediti();
  disegnaTempo();
  viewer.scene.requestRender();
}

function aggiornaLettura() {
  const r = [];
  for (const k of stato.confronto ? ["A", "B"] : ["B"]) {
    const o = stato.sel[k];
    const rp = o && stato.altaRis && versioni ? ripresa(o[0]) : null;
    if (rp) {
      const g = giorni(o[0]) - giorni(rp.data);
      r.push(`<span>${stato.confronto ? `<b>${k}</b> ` : ""}Ripresa del ${dataIt(rp.data)} · ${metri(rp.ris)} · ${esc(rp.fonte)}${rp.tipo === "wayback" ? " via Esri" : ""} · ${g >= 0 ? `${durata(g)} prima della scena del ${dataIt(o[0])}` : `nessuna prima della scena: questa è ${durata(g)} dopo`}</span>`);
    } else if (o && stato.altaRis && versioni) r.push(`<span>${stato.confronto ? `<b>${k}</b> ` : ""}Esri Wayback · versione pubblicata il ${dataIt(versione(o[0]).data)} (data della ripresa non letta)</span>`);
    else if (o) r.push(`<span>${stato.confronto ? `<b>${k}</b> ` : ""}${SENSORI[o[1]].nome} · ${dataIt(o[0])} · ${o[1] === "S1" ? "radar" : `${num0.format(o[3] * 100)}% limpido`}</span>`);
  }
  if (!stato.scelto) r.push(`<span>Mosaico Sentinel-2 senza nuvole · ${stato.anno}</span>`);
  $("#lettura").innerHTML = r.join("");
}

function posizionaDivisore() {
  const c = viewer.scene.canvas.getBoundingClientRect();
  $("#divisore").style.left = `${c.left + c.width * stato.divisore}px`;
  $("#divisore").setAttribute("aria-valuenow", String(Math.round(stato.divisore * 100)));
}

function trascinaDivisore() {
  const div = $("#divisore");
  const sposta = (x) => {
    const c = viewer.scene.canvas.getBoundingClientRect();
    stato.divisore = Math.min(0.97, Math.max(0.03, (x - c.left) / c.width));
    viewer.scene.splitPosition = stato.divisore;
    posizionaDivisore();
    viewer.scene.requestRender();
  };
  div.addEventListener("pointerdown", (e) => {
    div.setPointerCapture(e.pointerId);
    const mv = (ev) => sposta(ev.clientX);
    const su = () => { div.removeEventListener("pointermove", mv); div.removeEventListener("pointerup", su); };
    div.addEventListener("pointermove", mv);
    div.addEventListener("pointerup", su);
  });
  div.addEventListener("keydown", (e) => {
    const c = viewer.scene.canvas.getBoundingClientRect();
    const passo = e.shiftKey ? 0.1 : 0.02;
    if (e.key === "ArrowLeft") { sposta(c.left + c.width * (stato.divisore - passo)); e.preventDefault(); }
    if (e.key === "ArrowRight") { sposta(c.left + c.width * (stato.divisore + passo)); e.preventDefault(); }
  });
  addEventListener("resize", posizionaDivisore);
}

/* ---------------------------------------------------------------- linea del tempo */

const tl = { sx: 76, dx: 12, alto: 14, corsia: 18, asse: 18, dominio: [0, 1], hover: null };

function dominio() {
  const fine = giorni(oggi()) + 3;
  const inizio = stato.intervallo === "tutto" ? giorni("2017-01-01") : fine - +stato.intervallo - 3;
  return [inizio, fine];
}

function disegnaTempo() {
  const cv = $("#linea-tela");
  if (!stato.scelto || $("#linea").hidden) return;
  const r = cv.getBoundingClientRect(), d = devicePixelRatio || 1;
  if (!r.width) return;
  cv.width = r.width * d; cv.height = r.height * d;
  const x = cv.getContext("2d");
  x.scale(d, d);
  tl.dominio = dominio();
  const [a, b] = tl.dominio, W = r.width, H = r.height;
  const X = (g) => tl.sx + (W - tl.sx - tl.dx) * (g - a) / (b - a);
  x.font = "400 11px 'IBM Plex Mono', monospace";
  x.textBaseline = "middle";
  // riferimento 2017-2018
  const f = giorni("2019-01-01");
  if (f > a) {
    x.fillStyle = "rgba(255,255,255,0.035)";
    x.fillRect(X(a), tl.alto, X(Math.min(f, b)) - X(a), tl.corsia * 3);
  }
  // anni e mesi
  x.strokeStyle = "#232a33"; x.fillStyle = "#7f8995"; x.textAlign = "center";
  const span = b - a;
  for (let y = 2017; y <= new Date().getUTCFullYear() + 1; y++) {
    for (let m = 1; m <= 12; m++) {
      const g = giorni(`${y}-${String(m).padStart(2, "0")}-01`);
      if (g < a || g > b) continue;
      const anno = m === 1;
      if (!anno && span > 400) continue;
      x.beginPath(); x.moveTo(X(g) + 0.5, tl.alto); x.lineTo(X(g) + 0.5, tl.alto + tl.corsia * 3 + (anno ? 4 : 0)); x.stroke();
      const pxAnno = (W - tl.sx - tl.dx) * 365 / span, ogni = pxAnno < 34 ? 3 : pxAnno < 48 ? 2 : 1;
      if (anno && y % ogni) continue;
      if (anno || span <= 400) x.fillText(anno ? String(y) : `${String(m).padStart(2, "0")}/${String(y).slice(2)}`, X(g) + (span > 400 ? Math.min(18, pxAnno / 2) : 0), H - 7);
    }
  }
  // corsie
  CORSIE.forEach((k, i) => {
    const y0 = tl.alto + i * tl.corsia;
    x.textAlign = "left"; x.fillStyle = "#a3acb7";
    x.fillText(`${SENSORI[k].corto}`, 0, y0 + tl.corsia / 2);
    x.fillStyle = "#7f8995";
    x.fillText(SENSORI[k].nota, 26, y0 + tl.corsia / 2);
    for (const o of stato.scelto.oss) {
      if (o[1] !== k) continue;
      const g = giorni(o[0]);
      if (g < a || g > b) continue;
      const usato = o[4] != null && o[3] > 0;
      x.fillStyle = usato ? "#a3acb7" : "rgba(127,137,149,0.35)";
      const h = usato ? 12 : 4;
      x.fillRect(Math.round(X(g)), y0 + (tl.corsia - h) / 2, span > 1500 ? 1 : 2, h);
    }
  });
  // passaggi scelti
  for (const k of ["A", "B"]) {
    const o = stato.sel[k];
    if (!o || (k === "A" && !stato.confronto)) continue;
    const g = giorni(o[0]);
    if (g < a || g > b) continue;
    const i = CORSIE.indexOf(o[1]);
    const xx = Math.round(X(g)), y0 = tl.alto + i * tl.corsia;
    x.fillStyle = "#ffb547";
    x.fillRect(xx - 1, y0 + 1, 3, tl.corsia - 2);
    x.font = "500 11px 'IBM Plex Mono', monospace"; x.textAlign = "center";
    x.fillText(k, xx, 6);
    x.font = "400 11px 'IBM Plex Mono', monospace";
  }
  if (tl.hover) {
    const xx = Math.round(X(giorni(tl.hover[0])));
    x.strokeStyle = "#e9ecef"; x.beginPath(); x.moveTo(xx + 0.5, tl.alto); x.lineTo(xx + 0.5, tl.alto + tl.corsia * 3); x.stroke();
  }
  const sel = stato.sel[stato.lato];
  const tutti = CORSIE.reduce((n, k) => n + stato.usati[k].length, 0);
  const el = $("#linea");
  el.setAttribute("aria-valuemax", String(tutti));
  el.setAttribute("aria-valuetext", sel ? `${stato.lato}: ${SENSORI[sel[1]].nome} del ${dataIt(sel[0])}. Frecce sinistra e destra per il passaggio prima e dopo, su e giù per cambiare satellite.` : "Nessun passaggio scelto");
}

function vicino(px, py) {
  const r = $("#linea-tela").getBoundingClientRect();
  const [a, b] = tl.dominio;
  const g = a + (px - r.left - tl.sx) / (r.width - tl.sx - tl.dx) * (b - a);
  const i = Math.max(0, Math.min(2, Math.floor((py - r.top - tl.alto) / tl.corsia)));
  const lista = stato.usati[CORSIE[i]];
  let meglio = null, dist = Infinity;
  for (const o of lista) { const dd = Math.abs(giorni(o[0]) - g); if (dd < dist) { dist = dd; meglio = o; } }
  const pxGiorno = (r.width - tl.sx - tl.dx) / (b - a);
  return meglio && dist * pxGiorno < 24 ? meglio : null;
}

function scegli(o) {
  if (!o) return;
  stato.sel[stato.confronto ? stato.lato : "B"] = o;
  aggiornaScene();
}

function passo(dir, corsia) {
  const cur = stato.sel[stato.lato] || stato.sel.B;
  const k = corsia || cur?.[1] || "S2";
  const lista = stato.usati[k];
  if (!lista.length) return;
  if (!cur || cur[1] !== k) {
    const g = cur ? giorni(cur[0]) : giorni(oggi());
    let m = lista[0];
    for (const o of lista) if (Math.abs(giorni(o[0]) - g) < Math.abs(giorni(m[0]) - g)) m = o;
    return scegli(m);
  }
  const i = lista.indexOf(cur);
  scegli(lista[Math.max(0, Math.min(lista.length - 1, i + dir))]);
}

function legaTempo() {
  const el = $("#linea"), tip = $("#suggerimento");
  el.addEventListener("pointermove", (e) => {
    const o = vicino(e.clientX, e.clientY);
    tl.hover = o;
    if (o) {
      const r = el.getBoundingClientRect();
      tip.hidden = false;
      tip.style.left = `${Math.max(120, Math.min(r.width - 120, e.clientX - r.left))}px`;
      tip.textContent = `${SENSORI[o[1]].nome} · ${dataIt(o[0])} · ${o[1] === "S1" ? "radar" : `${num0.format(o[3] * 100)}% limpido`} · in allerta ${ha(o[4])}`;
    } else tip.hidden = true;
    disegnaTempo();
  });
  el.addEventListener("pointerleave", () => { tl.hover = null; tip.hidden = true; disegnaTempo(); });
  el.addEventListener("click", (e) => scegli(vicino(e.clientX, e.clientY)));
  el.addEventListener("keydown", (e) => {
    const cur = stato.sel[stato.lato] || stato.sel.B;
    const i = cur ? CORSIE.indexOf(cur[1]) : 0;
    const m = { ArrowLeft: () => passo(-1), ArrowRight: () => passo(1),
      ArrowUp: () => passo(0, CORSIE[Math.max(0, i - 1)]), ArrowDown: () => passo(0, CORSIE[Math.min(2, i + 1)]),
      Home: () => scegli(stato.usati[cur?.[1] || "S2"][0]), End: () => { const l = stato.usati[cur?.[1] || "S2"]; scegli(l[l.length - 1]); } }[e.key];
    if (m) { m(); e.preventDefault(); }
  });
  new ResizeObserver(disegnaTempo).observe(el);
}

function impostaTempoSito(acceso) {
  $("#comandi-sito").hidden = !acceso;
  $("#linea").hidden = !acceso;
  $("#legenda").hidden = !acceso;
  $("#invito").hidden = acceso;
  $("#anni").hidden = acceso;
  document.body.classList.toggle("con-sito", acceso);
  requestAnimationFrame(() => { viewer.resize(); posizionaDivisore(); viewer.scene.requestRender(); });
  if (acceso) {
    const a = 2019, b = new Date().getUTCFullYear();
    $("#legenda").innerHTML = `<span>Data del cambiamento</span><span class="num">${a}</span><span class="rampa" style="background:linear-gradient(90deg, ${RAMPA.join(",")})"></span><span class="num">oggi</span><span>· pieno: ottico e radar · tenue: un solo satellite · fascia chiara: riferimento 2017-2018</span>`;
    requestAnimationFrame(disegnaTempo);
  }
}

/* ---------------------------------------------------------------- comandi */

function legaComandi() {
  $("#anni").innerHTML = ANNI.map((a) => `<button type="button" data-anno="${a}" aria-pressed="${a === stato.anno}">${a}</button>`).join("");
  $("#anni").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { cambiaAnno(+b.dataset.anno); aggiornaLettura(); } });
  $("#filtri").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const k = b.dataset.settore;
    stato.filtro.has(k) ? stato.filtro.delete(k) : stato.filtro.add(k);
    b.setAttribute("aria-pressed", String(stato.filtro.has(k)));
    rendiElenco();
  });
  $("#azzera").addEventListener("click", () => { stato.filtro = new Set(Object.keys(SETTORI)); stato.cerca = ""; $("#cerca").value = ""; rendiFiltri(); rendiElenco(); });
  $("#cerca").addEventListener("input", (e) => { stato.cerca = e.target.value; rendiElenco(); });
  $("#ordina").addEventListener("change", (e) => { stato.ordine = e.target.value; rendiElenco(); });
  $("#elenco").addEventListener("click", (e) => { const b = e.target.closest(".riga"); if (b) apri(b.dataset.id); });
  $("#indietro").addEventListener("click", chiudi);
  $("#riduci").addEventListener("click", () => {
    const p = $("#pannello"); const r = p.classList.toggle("ridotto");
    $("#riduci").textContent = r ? "Apri" : "Riduci"; $("#riduci").setAttribute("aria-expanded", String(!r));
    requestAnimationFrame(() => { posizionaDivisore(); disegnaTempo(); });
  });
  document.querySelector(".intervallo").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    stato.intervallo = b.dataset.intervallo;
    document.querySelectorAll(".intervallo button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    disegnaTempo();
  });
  document.querySelector(".lati").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    stato.lato = b.dataset.lato;
    document.querySelectorAll(".lati button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    disegnaTempo();
    $("#linea").focus();
  });
  $("#confronto").addEventListener("click", (e) => {
    stato.confronto = !stato.confronto;
    e.currentTarget.setAttribute("aria-pressed", String(stato.confronto));
    if (!stato.confronto) { stato.lato = "B"; document.querySelectorAll(".lati button").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.lato === "B"))); }
    aggiornaScene();
  });
  $("#alta-ris").addEventListener("click", async (e) => {
    const b = e.currentTarget;
    if (!stato.altaRis) {
      b.setAttribute("aria-busy", "true");
      try { await caricaWayback(); } catch (err) {
        b.removeAttribute("aria-busy");
        avvisa(`L'archivio Esri Wayback non risponde (${err.message}): restano le scene dei satelliti.`);
        return;
      }
      b.removeAttribute("aria-busy");
    }
    stato.altaRis = !stato.altaRis;
    b.setAttribute("aria-pressed", String(stato.altaRis));
    quotaMinima();
    aggiornaScene();
  });
  $("#mostra-cambio").addEventListener("click", (e) => {
    stato.cambio = !stato.cambio;
    e.currentTarget.setAttribute("aria-pressed", String(stato.cambio));
    if (strato.cambio) strato.cambio.show = stato.cambio;
    viewer.scene.requestRender();
  });
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && stato.scelto && !e.target.closest("input, select")) chiudi();
  });
  addEventListener("hashchange", () => { const id = decodeURIComponent(location.hash.slice(1)); if (id && id !== stato.scelto?.id) apri(id, true); });
  trascinaDivisore();
  legaTempo();
}

/* ---------------------------------------------------------------- avvio */

async function avvia() {
  try { avviaGlobo(); } catch (e) {
    $("#globo").innerHTML = `<p class="globo-guasto">Il globo ha bisogno di WebGL e di CesiumJS: aprilo con Chrome, Safari o Firefox aggiornati. (${esc(e.message)})</p>`;
    return;
  }
  legaComandi();
  try {
    const r = await fetch("dati/siti.json", { cache: "no-cache" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    stato.siti = await r.json();
  } catch (e) {
    $("#stato-elenco").textContent = `I cantieri non si caricano (${e.message}). Ricarica la pagina; se resta così, il giro di aggiornamento è fermo.`;
    return;
  }
  const agg = stato.siti.map((s) => s.aggiornato).sort().pop();
  $("#fonti-riga").textContent = `Sentinel-2 · Landsat 8/9 · Sentinel-1 — metodo ${stato.siti[0]?.metodo || ""} — aggiornato il ${dataIt(agg)}`;
  segnaposti();
  rendiFiltri();
  rendiElenco();
  aggiornaLettura();
  const id = decodeURIComponent(location.hash.slice(1));
  if (id) apri(id, true);
}
avvia();
window.osservatorio = { stato, get viewer() { return viewer; } };   // per le prove nel browser
