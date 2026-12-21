/* ==========================================================================
   Boîte Fraîche — logique de la landing page
   Données : window.BOITE_FRAICHE_DATA (généré par scripts/generate_pack.py)
   Config  : window.BF_CONFIG (assets/config.js)
   ========================================================================== */
(function () {
  "use strict";

  var DATA = window.BOITE_FRAICHE_DATA || null;
  var CONFIG = window.BF_CONFIG || {};
  if (!DATA) return;

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  /* ---------- Formatage ---------- */

  var nf = new Intl.NumberFormat("fr-FR");

  function fmtInt(n) { return nf.format(n); }

  function mondayDate(iso, opts) {
    // iso = "YYYY-MM-DD" — on force midi pour éviter tout décalage de fuseau
    var d = new Date(iso + "T12:00:00");
    return new Intl.DateTimeFormat("fr-FR", opts).format(d);
  }

  function shortDate(iso) {
    if (!iso) return "—";
    var d = new Date(iso + "T12:00:00");
    return d.getDate().toString().padStart(2, "0") + "/" + (d.getMonth() + 1).toString().padStart(2, "0");
  }

  function dayMonth(iso) {
    if (!iso) return "—";
    return mondayDate(iso, { day: "numeric", month: "short" });
  }

  function yearOf(iso) { return iso.slice(0, 4); }

  function weekRangeLong(start, end) {
    var sameMonth = start.slice(0, 7) === end.slice(0, 7);
    var sameYear = start.slice(0, 4) === end.slice(0, 4);
    var d1 = mondayDate(start, { day: "numeric", month: "long" });
    var d2 = mondayDate(end, { day: "numeric", month: "long", year: "numeric" });
    if (sameMonth && sameYear) {
      return d1 + " au " + d2;
    }
    var d1full = mondayDate(start, { day: "numeric", month: "long", year: "numeric" });
    return d1full + " au " + d2;
  }

  function weekRangeShort(start, end) {
    var d1 = new Date(start + "T12:00:00");
    var d2 = new Date(end + "T12:00:00");
    var f = function (d, withYear) {
      return mondayDate(d.toISOString().slice(0, 10), withYear
        ? { day: "numeric", month: "short", year: "numeric" }
        : { day: "numeric", month: "short" });
    };
    return f(d1, false) + " → " + f(d2, true);
  }

  function parutionRange(dates) {
    if (!dates || !dates.length) return { long: "", short: "" };
    var first = dates[0], last = dates[dates.length - 1];
    var long = "parutions du " + mondayDate(first, { day: "numeric", month: "long" }) +
      " au " + mondayDate(last, { day: "numeric", month: "long", year: "numeric" });
    var short = "entre le " + mondayDate(first, { day: "numeric", month: "long" }) +
      " et le " + mondayDate(last, { day: "numeric", month: "long", year: "numeric" });
    return { long: long, short: short };
  }

  function shortCity(city) {
    return (city || "").replace(/ Arrondissement$/i, "");
  }

  function shortForm(forme) {
    var map = {
      "Société par actions simplifiée": "SAS",
      "Société à responsabilité limitée": "SARL",
      "Société civile immobilière": "SCI",
      "Société civile": "SC",
      "Société d'exercice libéral à responsabilité limitée": "SELARL",
      "Société d'exercice libéral par actions simplifiée": "SELAS",
      "Société civile de moyens": "SCM",
      "Société civile d'exploitation agricole": "SCEA",
      "Société civile de portefeuille": "SCP",
      "Exploitation agricole à responsabilité limitée": "EARL",
      "Entreprise individuelle": "EI"
    };
    if (map[forme]) return map[forme];
    // Repli : premières lettres des mots significatifs
    return (forme || "").replace(/[^A-Za-zÀ-ÿ ]/g, "").split(/\s+/).filter(function (w) {
      return w && ["de", "la", "le", "les", "des", "du", "et", "à", "en"].indexOf(w.toLowerCase()) === -1;
    }).map(function (w) { return w[0].toUpperCase(); }).join("").slice(0, 6);
  }

  function formatDirigeant(raw, type) {
    raw = (raw || "").trim();
    if (!raw) return { name: "—", role: "" };
    if (type === "Indépendant") {
      return { name: raw, role: "Entrepreneur individuel" };
    }
    var first = raw.split(" ; ")[0] || raw;
    var idx = first.indexOf(" : ");
    var role = "", person = first;
    if (idx !== -1) {
      role = first.slice(0, idx).trim();
      person = first.slice(idx + 3).trim();
    }
    // BODACC écrit "NOM Prénom, Prénom2" : on remet le prénom avant le nom.
    var m = person.match(/^([A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ'’\- ]*?)\s+([A-ZÀ-ÖØ-Þ]?[a-zà-öø-ÿ].*)$/);
    if (m) {
      var surname = m[1].trim();
      var given = m[2].replace(/\s*,\s*/g, " ").trim();
      return { name: given + " " + surname, role: role };
    }
    return { name: person, role: role };
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  /* ---------- Textes dynamiques ---------- */

  var weekLong = weekRangeLong(DATA.weekStart, DATA.weekEnd);
  var par = parutionRange(DATA.dateParutions);
  var edition = String(DATA.edition);
  var total = DATA.stats.total;
  var fileName = "boitefraiche_pack_" + DATA.dept + "_" + DATA.annee + "-W" + String(DATA.edition).padStart(2, "0") + ".csv";
  var webEnabled = !!(DATA.web && DATA.web.enabled);
  var webSites = webEnabled && DATA.web.withSite ? DATA.web.withSite : 0;
  var webNote = "";
  if (webEnabled) {
    webNote = fmtInt(webSites) + " site" + (webSites > 1 ? "s" : "") + " web officiel" + (webSites > 1 ? "s" : "") +
      " identifi" + (webSites > 1 ? "és" : "é") + " via Exa (OpenRouter)";
  }

  var tokens = {
    edition: edition,
    weekLine: weekLong,
    weekLineShort: weekRangeShort(DATA.weekStart, DATA.weekEnd),
    total: fmtInt(total),
    societes: fmtInt(DATA.stats.societes),
    societesActives: fmtInt(DATA.stats.societesActives),
    prioriteA: fmtInt(DATA.stats.prioriteA),
    independants: fmtInt(DATA.stats.independants),
    parutionLine: par.long,
    parutionShort: par.short,
    sampleCount: fmtInt(DATA.sampleCount),
    displayCount: fmtInt(DATA.display.length),
    fileName: fileName,
    generatedLine: mondayDate(DATA.weekEnd, { day: "numeric", month: "long", year: "numeric" }),
    aiNote: (DATA.ai && DATA.ai.enriched ? fmtInt(DATA.ai.enriched) + " entreprises analysées par IA" : "Enrichissement IA en cours"),
    webNote: webNote
  };

  $$("[data-bf]").forEach(function (node) {
    var key = node.getAttribute("data-bf");
    if (tokens[key] !== undefined) node.textContent = tokens[key];
  });

  /* ---------- Email de contact ---------- */

  if (CONFIG.contactEmail) {
    $$("[data-bf='contactMail']").forEach(function (a) {
      a.textContent = CONFIG.contactEmail;
      a.setAttribute("href", "mailto:" + CONFIG.contactEmail);
    });
  }

  /* ---------- Liste du pack (hero) ---------- */

  var packList = $("#pack-list");
  if (packList) {
    packList.textContent = "";
    DATA.display.slice(0, 4).forEach(function (r) {
      var li = el("li");
      li.appendChild(el("span", "pack-dot")).setAttribute("aria-hidden", "true");
      var co = el("span", "pack-co");
      co.appendChild(el("strong", "", r.nom));
      co.appendChild(el("span", "", r.secteur + " · " + shortCity(r.ville)));
      li.appendChild(co);
      li.appendChild(el("span", "pack-date", shortDate(r.date_immat)));
      packList.appendChild(li);
    });
  }

  /* ---------- Secteurs ---------- */

  var chips = $("#sector-chips");
  if (chips && DATA.stats.topSecteurs) {
    chips.textContent = "";
    DATA.stats.topSecteurs.forEach(function (s) {
      var chip = el("span", "sector-chip");
      chip.appendChild(document.createTextNode(s.secteur + " "));
      chip.appendChild(el("b", "", String(s.n)));
      chips.appendChild(chip);
    });
  }

  /* ---------- Ticker ---------- */

  var track = $("#ticker-track");
  if (track && DATA.ticker && DATA.ticker.length) {
    track.textContent = "";
    var items = DATA.ticker.map(function (t) {
      var item = el("span", "ticker-item");
      item.appendChild(document.createTextNode(t.nom));
      item.appendChild(el("em", "", "· " + shortCity(t.ville)));
      item.appendChild(el("span", "ticker-sep", "✦"));
      return item;
    });
    // Deux groupes identiques → boucle sans couture (translateX(-50%))
    for (var g = 0; g < 2; g++) {
      var group = el("div", "ticker-group");
      items.forEach(function (item) { group.appendChild(item.cloneNode(true)); });
      track.appendChild(group);
    }
  }

  /* ---------- Tableau de l'échantillon ---------- */

  var tbody = $("#sample-rows");
  if (tbody) {
    tbody.textContent = "";
    var prioLabel = {
      A: "Priorité A — société active à contacter en priorité",
      B: "Priorité B — autre société",
      C: "Priorité C — entreprise individuelle"
    };
    DATA.display.forEach(function (r) {
      var tr = el("tr");

      // Entreprise (+ site web / page sociale si trouvés par la recherche Exa)
      var tdCo = el("td", "cell-co");
      tdCo.appendChild(el("strong", "", r.nom));
      var sub = shortForm(r.forme);
      if (r.capital) sub += " · " + fmtInt(Math.round(r.capital)) + " € de capital";
      tdCo.appendChild(el("span", "cell-sub", sub));
      if (r.site || r.social) {
        var href = r.site || r.social;
        var label = "";
        if (r.site) {
          try { label = new URL(r.site).hostname.replace(/^www\./, ""); } catch (e) { label = "site web"; }
        } else if (window.URL && /linkedin\./i.test(r.social)) {
          label = "Page LinkedIn";
        } else if (/instagram\./i.test(r.social)) {
          label = "Page Instagram";
        } else {
          label = "Page Facebook";
        }
        if (/^https?:\/\//i.test(href)) {
          var link = el("a", "cell-site", label);
          link.setAttribute("href", href);
          link.setAttribute("target", "_blank");
          link.setAttribute("rel", "noopener noreferrer");
          tdCo.appendChild(link);
        }
      }
      tr.appendChild(tdCo);

      // Activité (résumé IA, sinon activité officielle)
      var tdAct = el("td", "cell-activity");
      tdAct.appendChild(el("span", "tag", r.secteur));
      var actText = r.resume || r.activite || "Activité non renseignée";
      var act = el("span", "cell-act-text", actText);
      act.setAttribute("title", r.activite || actText);
      tdAct.appendChild(act);
      tr.appendChild(tdAct);

      // Accroche prête à dire (IA)
      var tdHook = el("td", "cell-hook");
      if (r.accroche) {
        var hook = el("span", "cell-hook-text", "«\u00a0" + r.accroche + "\u00a0»");
        hook.setAttribute("title", r.accroche);
        tdHook.appendChild(hook);
      } else {
        tdHook.appendChild(document.createTextNode("—"));
      }
      tr.appendChild(tdHook);

      // Dirigeant
      var dir = formatDirigeant(r.dirigeants, r.type);
      var tdDir = el("td", "cell-dir");
      tdDir.appendChild(el("strong", "", dir.name));
      if (dir.role) tdDir.appendChild(el("span", "cell-sub", dir.role));
      tr.appendChild(tdDir);

      // Ville
      var tdCity = el("td", "cell-nowrap");
      tdCity.appendChild(document.createTextNode(shortCity(r.ville)));
      tr.appendChild(tdCity);

      // Date
      var tdDate = el("td", "cell-nowrap");
      tdDate.appendChild(document.createTextNode(dayMonth(r.date_immat)));
      tr.appendChild(tdDate);

      // Priorité + score IA
      var tdPrio = el("td");
      var wrap = el("span", "prio-wrap");
      var prio = el("span", "prio prio-" + r.priorite, r.priorite);
      var hasScore = r.score !== null && r.score !== undefined && r.score !== "";
      var prioTitle = (prioLabel[r.priorite] || ("Priorité " + r.priorite)) + (hasScore ? " — score IA " + r.score + "/100" : "");
      prio.setAttribute("title", prioTitle);
      prio.setAttribute("aria-label", prioTitle);
      wrap.appendChild(prio);
      if (hasScore) wrap.appendChild(el("span", "prio-score", String(r.score)));
      tdPrio.appendChild(wrap);
      tr.appendChild(tdPrio);

      tbody.appendChild(tr);
    });
  }

  /* ---------- Utilitaires formulaire ---------- */

  function isEmail(value) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test((value || "").trim());
  }

  function sendLead(payload) {
    if (!CONFIG.formEndpoint) return Promise.resolve();
    var body = new FormData();
    Object.keys(payload).forEach(function (k) { body.append(k, payload[k]); });
    return fetch(CONFIG.formEndpoint, {
      method: "POST",
      body: body,
      headers: { Accept: "application/json" }
    }).catch(function () { /* on n'empêche jamais le parcours visiteur */ });
  }

  function triggerDownload() {
    var a = document.createElement("a");
    a.href = "data/echantillon_boitefraiche_" + DATA.dept + ".csv";
    a.download = "echantillon_boitefraiche_" + DATA.dept + ".csv";
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  /* ---------- Formulaire échantillon ---------- */

  var sampleForm = $("#sample-form");
  var sampleNote = $("#sample-note");
  if (sampleForm && sampleNote) {
    sampleForm.addEventListener("submit", function (e) {
      e.preventDefault();
      var input = $("#sample-email");
      var email = (input.value || "").trim();
      if (!isEmail(email)) {
        sampleNote.classList.remove("is-success");
        sampleNote.classList.add("is-error");
        sampleNote.textContent = "Entrez un email valide (ex. prenom@cabinet.fr) pour recevoir l'échantillon.";
        input.focus();
        return;
      }
      sendLead({ email: email, source: "echantillon", dept: DATA.dept });
      triggerDownload();
      sampleNote.classList.remove("is-error");
      sampleNote.classList.add("is-success");
      sampleNote.textContent = "C'est parti : le téléchargement des 30 lignes démarre.";
    });
  }

  /* ---------- Précommande ---------- */

  var dialog = $("#lead-dialog");
  var leadForm = $("#lead-form");
  var leadSuccess = $("#lead-success");
  var leadCopy = $("#lead-copy");
  var leadPlanInput = $("#lead-plan");
  var leadError = $("#lead-error");
  var dialogNote = $(".dialog-note", dialog);

  var PLANS = {
    solo: { label: "Le pack du 13", price: "49 €/mois HT", link: CONFIG.paymentLinkSolo },
    cabinet: { label: "Cabinet PACA", price: "99 €/mois HT", link: CONFIG.paymentLinkCabinet }
  };

  function openDialog(planKey) {
    if (!dialog) return;
    var plan = PLANS[planKey] || PLANS.solo;
    leadPlanInput.value = planKey;
    leadCopy.textContent = "Vous réservez " + plan.label + " (" + plan.price + "). Le paiement en ligne ouvre dans quelques jours : laissez votre email, vous recevrez le lien de précommande en avant-première.";
    leadForm.hidden = false;
    leadSuccess.hidden = true;
    leadError.hidden = true;
    if (dialogNote) dialogNote.hidden = false;
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    var emailInput = $("#lead-email");
    if (emailInput) window.setTimeout(function () { emailInput.focus(); }, 30);
  }

  $$("[data-checkout]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var planKey = btn.getAttribute("data-checkout") || "solo";
      var plan = PLANS[planKey] || PLANS.solo;
      if (plan.link) {
        window.location.href = plan.link;
      } else {
        openDialog(planKey);
      }
    });
  });

  if (dialog) {
    dialog.addEventListener("click", function (e) {
      if (e.target === dialog) dialog.close();
    });
  }

  if (leadForm) {
    leadForm.addEventListener("submit", function (e) {
      e.preventDefault();
      var emailInput = $("#lead-email");
      var email = (emailInput.value || "").trim();
      if (!isEmail(email)) {
        leadError.hidden = false;
        emailInput.focus();
        return;
      }
      leadError.hidden = true;
      var planKey = leadPlanInput.value || "solo";
      var plan = PLANS[planKey] || PLANS.solo;
      sendLead({ email: email, source: "precommande", plan: plan.label, dept: DATA.dept });
      leadForm.hidden = true;
      leadSuccess.hidden = false;
      if (dialogNote) dialogNote.hidden = true;
      $("#lead-success-copy").textContent = "Vous recevrez le lien de précommande pour " + plan.label + " à l'adresse " + email + ". En attendant, téléchargez l'échantillon de la semaine.";
    });
  }
})();
