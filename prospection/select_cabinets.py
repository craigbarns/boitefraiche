#!/usr/bin/env python3
"""
Boîte Fraîche — Prospection : sélectionne 100 cabinets d'expertise comptable
dans les Bouches-du-Rhône à partir de raw_cabinets.json (annuaire officiel de l'Ordre).

Critères : indépendants / cabinets locaux (réseaux nationaux exclus), téléphone fixe
privilégié, 1 à 4 experts-comptables, un seul cabinet par marque, quotas par ville.

Sortie : prospection/cabinets_selected.json
"""
from __future__ import annotations

import hashlib
import html as htmlmod
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Réseaux nationaux / internationaux / associations à exclure du premier mailing
BIG_KEYWORDS = [
    "pwc", "pricewaterhouse", "deloitte", "ernst", "kpmg", "mazars", "forvis", "grant thornton",
    "bdo", "rsm", "baker tilly", "crowe", "hlb", "nexia", "fiducial", "fidexpertise", "in extenso",
    "cerfrance", "fiteco", "sopher", "arthur andersen", "agc ", "midi med", "exco", "talenz",
    "la poste", "bnp", "credit agricole", "groupement", "france defi", "edf", "orange", "pkf",
    "arsilon", "legrand", "deloitte",
]
EXCLUDE_TYPES = ("association de gestion et de comptabilité", "société pluri-professionnelle")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s.lower()).strip()


def name_key(name: str) -> str:
    """Clé de dédoublonnage de marque (sans formes juridiques ni ponctuation)."""
    n = norm(name)
    n = re.sub(r"\b(sas|sarl|sasu|eurl|sa|sc|sci|selarl|selas|societe|ste|cabinet|d'expertise|expertise|comptable|experts?|comptables?|associes?|et|de|du|des|la|le|les)\b", " ", n)
    return re.sub(r"[^a-z0-9]+", "", n) or re.sub(r"[^a-z0-9]+", "", norm(name))


def clean_name(name: str) -> str:
    name = htmlmod.unescape(name or "")
    name = re.sub(r"\s+", " ", name.strip())
    name = name.replace("’", "'")
    return name


def fmt_expert(e: dict) -> dict:
    last = clean_name(e.get("last", ""))
    first = clean_name(e.get("first", ""))
    first_tc = " ".join(w.capitalize() if len(w) > 2 else w.lower() for w in first.split())
    display = f"{first_tc} {last}".strip()
    search = f"{first.title()} {last.title()}".strip()
    return {"display": display, "search": search, "last": last, "first": first}


def main() -> None:
    rows = json.loads((ROOT / "raw_cabinets.json").read_text(encoding="utf-8"))
    print("bruts:", len(rows))

    pool = []
    for r in rows:
        name = clean_name(r.get("name_ld") or r.get("name") or "")
        typ = (r.get("type") or "").strip()
        phone = (r.get("phone") or "").strip()
        experts = [fmt_expert(e) for e in (r.get("experts") or []) if e.get("last")]
        city = clean_name(r.get("city") or r.get("source_city") or "")
        cp = r.get("postal_code") or ""
        if not name or not phone or not experts or not cp.startswith("13"):
            continue
        if any(x in norm(typ) for x in EXCLUDE_TYPES):
            continue
        if any(k in norm(name) for k in BIG_KEYWORDS):
            continue
        phone_digits = re.sub(r"\D", "", phone)
        is_landline = phone_digits.startswith(("04", "09", "01", "02", "03", "05"))
        score = 0
        score += 4 if is_landline else 0
        score += 3 if "societe d'expertise comptable" in norm(typ) else 1
        n_exp = len(experts)
        score += 3 if 2 <= n_exp <= 4 else (2 if n_exp == 1 else 0)
        # adresse complète
        score += 1 if r.get("street") else 0
        # pseudo-aléa stable pour diversifier
        score += int(hashlib.sha1(r["fiche_url"].encode()).hexdigest()[:2], 16) / 256.0 * 2.0
        pool.append({
            "cabinet": name, "type": typ, "city": city, "postal_code": cp,
            "street": clean_name(r.get("street", "")), "phone": phone,
            "experts": experts, "nb_experts": n_exp, "fiche_url": r["fiche_url"],
            "source_city": r.get("source_city", city), "fit_score": round(score, 2),
            "_brand": name_key(name),
        })

    print("pool éligible:", len(pool))

    # Quotas par ville (total = 100)
    quotas = [
        ("Marseille", 48), ("Aix-en-Provence", 24), ("Aubagne", 5), ("Salon-de-Provence", 4),
        ("La Ciotat", 4), ("Gardanne", 3), ("Arles", 3), ("Meyreuil", 2), ("Vitrolles", 2),
        ("Martigues", 2), ("Istres", 1), ("Saint-Rémy-de-Provence", 1), ("Bouc-Bel-Air", 1),
    ]
    by_city: dict[str, list[dict]] = defaultdict(list)
    for p in pool:
        by_city[p["city"]].append(p)

    selected: list[dict] = []
    used_brands: set[str] = set()
    used_urls: set[str] = set()
    used_phones: set[str] = set()
    used_experts: set[str] = set()

    def expert_keys(it: dict) -> set[str]:
        return {norm((e.get("first", "") + " " + e.get("last", ""))) for e in it["experts"]}

    for city, q in quotas:
        items = sorted(by_city.get(city, []), key=lambda x: -x["fit_score"])
        taken = 0
        for it in items:
            if taken >= q:
                break
            phone_key = re.sub(r"\D", "", it["phone"])
            ekeys = expert_keys(it)
            if (it["_brand"] in used_brands or it["fiche_url"] in used_urls or phone_key in used_phones
                    or (ekeys & used_experts)):
                continue
            used_brands.add(it["_brand"])
            used_urls.add(it["fiche_url"])
            used_phones.add(phone_key)
            used_experts |= ekeys
            selected.append(it)
            taken += 1
        print(f"  {city}: {taken}/{q}")

    # Si une ville n'a pas assez de candidats, complète avec le reste du pool
    if len(selected) < 100:
        rest = sorted(pool, key=lambda x: -x["fit_score"])
        for it in rest:
            if len(selected) >= 100:
                break
            phone_key = re.sub(r"\D", "", it["phone"])
            ekeys = expert_keys(it)
            if (it["_brand"] in used_brands or it["fiche_url"] in used_urls or phone_key in used_phones
                    or (ekeys & used_experts)):
                continue
            used_brands.add(it["_brand"])
            used_urls.add(it["fiche_url"])
            used_phones.add(phone_key)
            used_experts |= ekeys
            selected.append(it)
            print("  + complément:", it["cabinet"], it["city"])

    # Contact principal = 1er expert ; contact secondaire si plusieurs experts
    for i, s in enumerate(selected, 1):
        s["rank"] = i
        s["contact_1"] = s["experts"][0]["display"] if s["experts"] else ""
        s["contact_1_search"] = s["experts"][0]["search"] if s["experts"] else ""
        s["contact_2"] = s["experts"][1]["display"] if len(s["experts"]) > 1 else ""
        s["all_experts"] = " ; ".join(e["display"] for e in s["experts"])
        s.pop("_brand", None)

    (ROOT / "cabinets_selected.json").write_text(json.dumps(selected, ensure_ascii=False, indent=1), encoding="utf-8")
    print("sélectionnés:", len(selected))
    for s in selected[:12]:
        print(f"  #{s['rank']:>3} {s['cabinet'][:38]:38s} | {s['city'][:18]:18s} | {s['phone']:14s} | {s['contact_1']} | score {s['fit_score']}")


if __name__ == "__main__":
    main()
