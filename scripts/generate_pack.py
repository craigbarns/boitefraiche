#!/usr/bin/env python3
"""
Boîte Fraîche — générateur de pack hebdomadaire BODACC.

Récupère les créations d'entreprises publiées au BODACC pour un département
sur une semaine, nettoie les données, calcule un secteur et une priorité,
puis écrit :
  - packs/pack_<dept>_<annee>-W<semaine>.csv   (pack complet, à livrer au client)
  - site/data/echantillon_boitefraiche_<dept>.csv (échantillon public, 30 lignes)
  - site/data/pack<dept>.js                    (données pour la landing page)

Source : API Opendatasoft BODACC (DILA), données publiques.
Aucune dépendance externe : python3 stdlib uniquement.

Usage :
  python3 scripts/generate_pack.py --dept 13
  python3 scripts/generate_pack.py --dept 13 --end 2026-12-20 --days 7
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/annonces-commerciales/records"
UA = {"User-Agent": "BoiteFraiche/0.1 (prototype; contact: bonjour@boitefraiche.fr)"}

# ---------------------------------------------------------------------------
# Classification sectorielle (heuristique par mots-clés, suffisante pour trier)
# ---------------------------------------------------------------------------
SECTEURS: list[tuple[str, tuple[str, ...]]] = [
    ("Holding & participations", ("prise de participation", "prise de participations", "portefeuille",
                                  "participations", "holding", "animation de societes", "animation de filiales",
                                  "gestion financiere de ses biens", "societes commerciales ou civiles")),
    ("Immobilier", ("immobilier", "immobiliere", "immobilieres", "marchand de biens",
                    "promotion immobiliere", "syndic", "copropriete", "gestion locative",
                    "location immobiliere", "location de logements", "location meublee",
                    "agence immobiliere", "transaction immobiliere", "acquisition d'immeubles",
                    "gestion de biens immobiliers", "propriete immobiliere")),
    ("BTP & travaux", ("travaux", "plomberie", "maconnerie", "electricite", "electricite generale",
                       "peinture", "menuiserie", "renovation", "construction", "charpente",
                       "couverture", "carrelage", "batiment", "terrassement", "climatisation",
                       "chauffage", "isolation", "toiture", "serrurerie", "paysagiste", "platrerie",
                       "gros oeuvre", "second oeuvre")),
    ("Conseil & digital", ("conseil", "consulting", "informatique", "logiciel", "developpement",
                           "programmation", "numerique", "digital", "site internet", "creation de sites",
                           "web", "data", "intelligence artificielle", "marketing", "communication",
                           "publicite", "design", "graphisme", "strategie", "seo", "reseaux sociaux",
                           "ux", "ingenierie informatique", "services numeriques")),
    ("Commerce", ("vente au detail", "vente en gros", "commerce de", "commerce electronique", "e-commerce",
                  "vente a distance", "achat-vente", "achat et vente", "achat pour revente", "revente",
                  "boutique", "merchandising", "import-export", "negoce", "distribution de")),
    ("Restauration & hôtellerie", ("restauration", "restaurant", "hotel", "hotellerie", "cafe", "bar",
                                   "traiteur", "brasserie", "pizzeria", "snack", "boulangerie", "patisserie",
                                   "agrotourisme", "chambre d'hotes")),
    ("Santé & bien-être", ("sante", "medical", "medicale", "soins", "kine", "kinesitherapie", "infirmier",
                           "psychologue", "therapeute", "bien-etre", "esthetique", "coiffure", "beaute",
                           "massage", "sophrologie", "dietetique", "opticien", "dentaire", "orthophon",
                           "ostéopathe", "osteopathe", "naturopath")),
    ("Transport & logistique", ("transport", "logistique", "chauffeur", "vtc", "demenagement",
                                "livraison", "entreposage", "taxi", "fret", "coursier", "convoyage",
                                "commissionnaire de transport", "routier de marchandises")),
    ("Finance & assurances", ("assurance", "courtage", "banque", "finance", "financier", "financiere",
                              "comptable", "comptabilite", "expert-comptable", "fiscal", "patrimoine",
                              "investissement", "gestion de fortune", "tresorerie", "credit")),
    ("Formation & éducation", ("formation", "enseignement", "ecole", "education", "coaching", "cours",
                               "soutien scolaire", "pedagogie", "auto-ecole", "creche")),
    ("Juridique", ("avocat", "juridique", "notaire", "huissier", "droit", "mediation")),
    ("Événementiel & loisirs", ("evenementiel", "evenement", "spectacle", "loisirs", "sport", "salle de sport",
                                "fitness", "musique", "artistique", "photographie", "discotheque",
                                "salle de reception", "audiovisuel", "production audiovisuelle", "yoga")),
    ("Industrie & artisanat", ("fabrication", "industrie", "industrielle", "production", "usinage",
                               "atelier", "metallurgie", "soudure", "mecanique", "imprimerie",
                               "bijouterie", "ebenisterie", "couture", "artisan", "transformation",
                               "conditionnement")),
    ("Agriculture", ("agricole", "exploitation agricole", "elevage", "culture de", "cultures", "viticol",
                     "viticole", "peche", "maraich", "apiculture", "forestier", "mycologie",
                     "agroforesterie", "herboristerie")),
]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s.lower()).strip()


def sector_of(activity: str) -> str:
    """Secteur le plus probable : score = nombre de mots-clés distincts,
    départage par la position du premier mot-clé (l'activité principale est
    généralement citée en premier), puis par l'ordre de la liste."""
    a = norm(activity)
    best_key = None
    best_name = "Autre"
    for idx, (name, words) in enumerate(SECTEURS):
        positions = []
        for w in words:
            m = re.search(r"\b" + re.escape(w), a)
            if m:
                positions.append(m.start())
        if positions:
            key = (len(positions), -min(positions), -idx)
            if best_key is None or key > best_key:
                best_key = key
                best_name = name
    return best_name


# ---------------------------------------------------------------------------
# Accès API
# ---------------------------------------------------------------------------
def api_fetch(where: str, order_by: str = "dateparution desc", limit: int = 100) -> tuple[int, list[dict]]:
    out: list[dict] = []
    offset = 0
    total = None
    while True:
        qs = urllib.parse.urlencode({"where": where, "order_by": order_by, "limit": limit, "offset": offset})
        req = urllib.request.Request(f"{API}?{qs}", headers=UA)
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.load(resp)
        if "error_code" in data:
            raise RuntimeError(data)
        total = data["total_count"]
        results = data.get("results", [])
        out.extend(results)
        if len(out) >= total or not results:
            break
        offset += limit
    return int(total or 0), out


def latest_publication(dept: str) -> str:
    _, recs = api_fetch(f'numerodepartement="{dept}" and familleavis="creation"', limit=1)
    if not recs:
        raise RuntimeError(f"Aucune création trouvée pour le département {dept}")
    return recs[0]["dateparution"]


# ---------------------------------------------------------------------------
# Nettoyage
# ---------------------------------------------------------------------------
def jparse(v):
    if not v:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


def unwrap(node):
    """BODACC encapsule parfois un objet dans une liste ou une clé du même nom."""
    while True:
        if isinstance(node, list):
            node = node[0] if node else {}
        elif isinstance(node, dict) and "etablissement" in node and isinstance(node["etablissement"], (dict, list)):
            node = node["etablissement"]
        elif isinstance(node, dict) and "personne" in node and isinstance(node["personne"], (dict, list)):
            node = node["personne"]
        else:
            return node if isinstance(node, dict) else {}


def clean_text(s: str | None) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def upper_name(s: str) -> str:
    return clean_text(s)


def fmt_adresse(a: dict | None) -> tuple[str, str, str]:
    """Retourne (rue, code postal, ville)."""
    if not isinstance(a, dict):
        return "", "", ""
    voie = " ".join(x for x in [clean_text(a.get("numeroVoie")), clean_text(a.get("typeVoie")),
                                clean_text(a.get("nomVoie"))] if x)
    compl = clean_text(a.get("complGeographique"))
    if compl:
        voie = f"{voie} ({compl})" if voie else compl
    return voie, clean_text(a.get("codePostal")), clean_text(a.get("ville"))


def build_row(r: dict) -> dict:
    lp = unwrap(jparse(r.get("listepersonnes")) or {})
    etab = unwrap(jparse(r.get("listeetablissements")) or {})
    acte = jparse(r.get("acte")) or {}
    adr = unwrap(etab.get("adresse") or lp.get("adresseSiegeSocial") or {})
    rue, cp, ville = fmt_adresse(adr)
    if not ville:
        ville = clean_text(r.get("ville"))

    typ = lp.get("typePersonne") or ("pm" if lp.get("denomination") else "pp")
    activite = clean_text(etab.get("activite"))
    date_immat = clean_text(acte.get("dateImmatriculation"))
    date_debut = clean_text(acte.get("dateCommencementActivite"))
    cat = clean_text((acte.get("creation") or {}).get("categorieCreation")) if isinstance(acte.get("creation"), dict) else ""

    if typ == "pm":
        nom = clean_text(lp.get("denomination"))
        forme = clean_text(lp.get("formeJuridique"))
        capital_raw = (lp.get("capital") or {}).get("montantCapital") if isinstance(lp.get("capital"), dict) else None
        try:
            capital = float(capital_raw) if capital_raw not in (None, "") else None
        except Exception:
            capital = None
        dirigeants = clean_text(lp.get("administration"))
        type_label = "Société"
    else:
        nom_legal = " ".join(x for x in [clean_text(lp.get("prenom")), clean_text(lp.get("nom"))] if x)
        nom = clean_text(lp.get("nomCommercial")) or nom_legal
        forme = "Entreprise individuelle"
        capital = None
        dirigeants = nom_legal
        type_label = "Indépendant"

    siren = clean_text((r.get("registre") or [""])[0])
    siren = re.sub(r"\D", "", siren) or re.sub(r"\D", "", clean_text((lp.get("numeroImmatriculation") or {}).get("numeroIdentification")))

    activity_for_sector = activite or nom
    secteur = sector_of(activity_for_sector)

    # Priorité de contact pour un cabinet comptable :
    #  A = société avec activité, hors SCI pure, capital renseigné > 0
    #  B = autre société (SCI, sans activité, etc.)
    #  C = entreprise individuelle / micro-entrepreneur
    if typ == "pm":
        is_sci = ("civile immobiliere" in norm(forme)) or (norm(forme) == "societe civile")
        if activite and not is_sci and (capital or 0) > 0:
            priorite = "A"
        else:
            priorite = "B"
    else:
        priorite = "C"

    if typ == "pm" and not activite:
        categorie = "Société sans activité"
    elif typ == "pm":
        categorie = "Société avec activité"
    else:
        categorie = "Entreprise individuelle"

    return {
        "siren": siren,
        "nom": nom or "(sans dénomination)",
        "type": type_label,
        "forme_juridique": forme,
        "categorie": categorie,
        "capital": capital,
        "dirigeants": dirigeants,
        "activite": activite,
        "secteur": secteur,
        "rue": rue,
        "code_postal": cp or clean_text(r.get("cp")),
        "ville": ville,
        "date_immatriculation": date_immat,
        "date_debut_activite": date_debut,
        "date_parution": clean_text(r.get("dateparution")),
        "priorite": priorite,
        "url_bodacc": clean_text(r.get("url_complete")),
        "id_bodacc": clean_text(r.get("id")),
    }


# ---------------------------------------------------------------------------
# Sorties
# ---------------------------------------------------------------------------
CSV_COLS = ["priorite", "nom", "type", "forme_juridique", "categorie", "secteur", "activite", "dirigeants",
            "capital", "rue", "code_postal", "ville", "date_immatriculation", "date_debut_activite",
            "date_parution", "siren", "url_bodacc"]


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in CSV_COLS})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dept", default="13")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--end", default="", help="Dernier jour de parution (YYYY-MM-DD). Défaut : dernière parution dispo.")
    args = ap.parse_args()

    dept = args.dept
    end_s = args.end or latest_publication(dept)
    end = dt.date.fromisoformat(end_s)
    start = end - dt.timedelta(days=args.days - 1)

    where = (f'numerodepartement="{dept}" and familleavis="creation" '
             f'and dateparution >= date\'{start.isoformat()}\' and dateparution <= date\'{end.isoformat()}\'')
    total, recs = api_fetch(where)
    rows = [build_row(r) for r in recs]

    # Tri : priorité A > B > C, puis capital décroissant, puis date d'immatriculation
    rows.sort(key=lambda r: ({"A": 0, "B": 1, "C": 2}[r["priorite"]], -(r["capital"] or 0), r["date_immatriculation"]), reverse=False)
    # (tri stable : on remet la date décroissante à l'intérieur de chaque groupe)
    rows.sort(key=lambda r: ({"A": 0, "B": 1, "C": 2}[r["priorite"]], -(r["capital"] or 0)))

    iso = end.isocalendar()
    edition = iso[1]
    annee = iso[0]

    societes = [r for r in rows if r["type"] == "Société"]
    societes_actives = [r for r in societes if r["categorie"] == "Société avec activité"]
    independants = [r for r in rows if r["type"] == "Indépendant"]
    date_parutions = sorted({r["date_parution"] for r in rows if r["date_parution"]})

    # Stats secteurs (sociétés avec activité en priorité, sinon tout)
    from collections import Counter
    sec_counter = Counter(r["secteur"] for r in (societes_actives or rows) if r["secteur"] != "Autre")
    top_secteurs = [{"secteur": s, "n": n} for s, n in sec_counter.most_common(6)]

    # Échantillon : 30 lignes = 20 sociétés prioritaires les plus récentes + 10 indépendants
    sample_a = [r for r in rows if r["priorite"] == "A"][:20]
    sample_c = [r for r in rows if r["priorite"] == "C"][:10]
    sample = sample_a + sample_c
    if len(sample) < 30:
        extra = [r for r in rows if r not in sample][: 30 - len(sample)]
        sample += extra

    packs_dir = ROOT / "packs"
    site_data = ROOT / "site" / "data"
    packs_dir.mkdir(exist_ok=True)
    site_data.mkdir(parents=True, exist_ok=True)

    pack_csv = packs_dir / f"pack_{dept}_{annee}-W{edition:02d}.csv"
    write_csv(pack_csv, rows)
    write_csv(site_data / f"echantillon_boitefraiche_{dept}.csv", sample)

    # Données pour la landing page (échantillon d'affichage : 9 sociétés récentes)
    display_rows = []
    for r in rows:
        if r["priorite"] == "A":
            display_rows.append(r)
        if len(display_rows) >= 9:
            break
    # On privilégie la diversité de secteurs pour la démo
    seen: set[str] = set()
    diverse = []
    for r in display_rows:
        if r["secteur"] not in seen:
            diverse.append(r); seen.add(r["secteur"])
    for r in display_rows:
        if r not in diverse:
            diverse.append(r)
    display_rows = diverse[:9]

    def public_row(r: dict) -> dict:
        return {
            "nom": r["nom"], "type": r["type"], "forme": r["forme_juridique"], "secteur": r["secteur"],
            "activite": r["activite"], "dirigeants": r["dirigeants"], "capital": r["capital"],
            "ville": r["ville"], "cp": r["code_postal"], "rue": r["rue"],
            "date_immat": r["date_immatriculation"], "date_parution": r["date_parution"],
            "priorite": r["priorite"], "url": r["url_bodacc"], "siren": r["siren"],
        }

    ticker_pool = [r for r in rows if r["priorite"] in ("A", "C")][:40]
    ticker = [{"nom": r["nom"], "ville": re.sub(r" \d+[eè]r? Arrondissement$", "", r["ville"]), "type": r["type"]} for r in ticker_pool]

    payload = {
        "dept": dept,
        "deptNom": "Bouches-du-Rhône" if dept == "13" else dept,
        "edition": edition,
        "annee": annee,
        "weekStart": start.isoformat(),
        "weekEnd": end.isoformat(),
        "dateParutions": date_parutions,
        "generatedAt": dt.datetime.now().isoformat(timespec="seconds"),
        "source": "BODACC (DILA) — API Opendatasoft annonces-commerciales",
        "sourceUrl": "https://www.data.gouv.fr/fr/datasets/bodacc/",
        "stats": {
            "total": len(rows),
            "societes": len(societes),
            "societesActives": len(societes_actives),
            "independants": len(independants),
            "prioriteA": sum(1 for r in rows if r["priorite"] == "A"),
            "joursParution": len(date_parutions),
            "topSecteurs": top_secteurs,
        },
        "sampleCount": len(sample),
        "display": [public_row(r) for r in display_rows],
        "ticker": ticker,
    }
    (site_data / f"pack{dept}.js").write_text(
        "// Généré par scripts/generate_pack.py — ne pas éditer à la main\n"
        f"window.BOITE_FRAICHE_DATA = {json.dumps(payload, ensure_ascii=False, indent=2)};\n",
        encoding="utf-8",
    )
    (site_data / f"stats{dept}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Semaine {start} → {end} | édition n°{edition} | dept {dept}")
    print(f"  créations: {len(rows)} | sociétés: {len(societes)} (actives: {len(societes_actives)}) | indépendants: {len(independants)}")
    print(f"  priorité A: {payload['stats']['prioriteA']} | jours de parution: {len(date_parutions)}")
    print(f"  top secteurs: {top_secteurs}")
    print(f"  pack complet  : {pack_csv} ({len(rows)} lignes)")
    print(f"  échantillon   : {site_data / f'echantillon_boitefraiche_{dept}.csv'} ({len(sample)} lignes)")
    print(f"  données page  : {site_data / f'pack{dept}.js'}")

    # Aperçu de l'échantillon
    print("\nÉchantillon affiché :")
    for r in payload["display"]:
        cap = f"{int(r['capital']):,}".replace(",", " ") + " €" if r["capital"] else "—"
        print(f"  [{r['priorite']}] {r['nom']} | {r['secteur']} | {r['ville']} | {cap} | {r['date_immat']}")


if __name__ == "__main__":
    main()
