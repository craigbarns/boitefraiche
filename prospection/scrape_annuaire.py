#!/usr/bin/env python3
"""
Boîte Fraîche — Prospection : scrape l'annuaire officiel de l'Ordre des experts-comptables
(annuaire.experts-comptables.org) pour le département 13, puis récupère pour chaque cabinet
l'adresse, le téléphone et les experts-comptables (fiches individuelles).

Sortie : prospection/raw_cabinets.json
"""
from __future__ import annotations

import html as htmlmod
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = "https://annuaire.experts-comptables.org"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}


def norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s.lower()).strip()


def fetch(url: str, timeout: int = 40, retries: int = 3) -> str:
    if url.startswith("/"):
        url = BASE + url
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:  # noqa
            last = e
            time.sleep(1.0 + attempt)
    raise RuntimeError(f"fetch failed {url}: {last}")


def strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_listing(page_html: str) -> list[dict]:
    """Extrait les fiches cabinets d'une page de liste (ville)."""
    out: dict[str, dict] = {}
    for m in re.finditer(r'<a href="(/expert-comptable/[^"]+)" title="En savoir plus sur le cabinet ([^"]+)"', page_html):
        url, name = m.group(1), htmlmod.unescape(m.group(2)).strip()
        if url in out:
            continue
        chunk = page_html[m.start():m.start() + 1800]
        tm = re.search(r'<span class="name-type">(.*?)</span>', chunk, re.S)
        typ = strip_tags(tm.group(1)) if tm else ""
        am = re.search(r'<span class="address">(.*?)</span>', chunk, re.S)
        addr = strip_tags(am.group(1)) if am else ""
        cp = re.search(r"\((\d{5})\)", addr)
        city = re.sub(r"\s*\(\d{5}\)\s*$", "", addr).strip()
        out[url] = {
            "fiche_url": url, "name": name, "type": typ,
            "city": city, "postal_code": cp.group(1) if cp else "", "listing_address": addr,
        }
    return list(out.values())


def parse_fiche(fiche_url: str) -> dict:
    t = fetch(fiche_url)
    info: dict = {"fiche_url": fiche_url}
    # JSON-LD principal
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, re.S):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        if isinstance(data, dict) and data.get("@type") and "expertise" in norm(data.get("@type", "")):
            addr = data.get("address") or {}
            info.update({
                "name_ld": data.get("name", ""),
                "street": addr.get("streetAddress", ""),
                "postal_code": addr.get("postalCode", ""),
                "city": addr.get("addressLocality", ""),
                "phone": data.get("telephone", "") or "",
            })
    # Experts-comptables du cabinet
    experts = []
    for m in re.finditer(r'<span class="text-uppercase">([^<]+)</span>\s*<br\s*/?>\s*<span>([^<]+)</span>', t):
        last = strip_tags(m.group(1)).strip()
        first = strip_tags(m.group(2)).strip()
        experts.append({"last": last, "first": first})
    info["experts"] = experts
    # Langues
    lm = re.search(r'Langues parlées(.*?)</div>', t, re.S)
    info["langues"] = strip_tags(lm.group(1)) if lm else ""
    return info


def get_cities() -> list[dict]:
    t = fetch("/tous-les-cabinets-experts-comptables-par-region/provence-alpes-cote-d-azur/bouches-du-rhone")
    cities = []
    seen = set()
    for h, l in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', t, re.S):
        if "/recherche/ville/" in h:
            txt = strip_tags(l)
            m = re.match(r"(.+?)\s*-\s*(\d+)\s*cabinets", txt)
            if m and h not in seen:
                seen.add(h)
                cities.append({"url": htmlmod.unescape(h), "name": m.group(1), "count": int(m.group(2))})
    return cities


def scrape_city(city: dict, max_items: int) -> list[dict]:
    """Parcourt les pages d'une ville jusqu'à max_items fiches."""
    items: list[dict] = []
    url = city["url"]
    pages = 0
    while url and len(items) < max_items and pages < 80:
        t = fetch(url)
        page_items = parse_listing(t)
        for it in page_items:
            it["source_city"] = city["name"]
            items.append(it)
        pages += 1
        # lien "page suivante" : numéro de page courant + 1
        cur_num = re.search(r"/recherche/ville/[^/]+/(\d+)\?", url)
        next_num = (int(cur_num.group(1)) + 1) if cur_num else 2
        m = re.search(r'href="(/recherche/ville/[^/]+/' + str(next_num) + r'\?[^"]+)"', t)
        if not m or not page_items:
            break
        url = htmlmod.unescape(m.group(1))
    # dédoublonne dans la ville
    uniq = {}
    for it in items:
        uniq.setdefault(it["fiche_url"], it)
    return list(uniq.values())[:max_items]


def main() -> None:
    cities = get_cities()
    print(f"villes: {len(cities)}")
    quotas = {
        "marseille": 230, "aix-en-provence": 130, "aubagne": 47, "salon-de-provence": 35,
        "la-ciotat": 34, "gardanne": 24, "arles": 23, "meyreuil": 20, "vitrolles": 20,
        "saint-remy-de-provence": 17, "bouc-bel-air": 15, "gemenos": 13, "martigues": 13,
        "venelles": 13, "chateaurenard": 12, "eguilles": 12, "istres": 12, "carry-le-rouet": 10,
        "tarascon": 10, "cabries": 9, "plan-de-cuques": 9, "allauch": 8, "marignane": 8,
    }
    all_items: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {}
        for c in cities:
            slug = c["url"].split("/recherche/ville/")[1].split("?")[0]
            q = quotas.get(slug, 12)
            futs[ex.submit(scrape_city, c, min(q, c["count"]))] = c
        for f in as_completed(futs):
            c = futs[f]
            try:
                items = f.result()
            except Exception as e:
                print("  ⚠️", c["name"], e)
                continue
            new = 0
            for it in items:
                if it["fiche_url"] not in all_items:
                    all_items[it["fiche_url"]] = it
                    new += 1
            print(f"  {c['name']}: {len(items)} listés ({new} nouveaux) — total {len(all_items)}", flush=True)
    print("fiches uniques à récupérer:", len(all_items))

    # Récupération des fiches (téléphone, adresse, experts)
    keys = list(all_items.keys())

    def work(k: str):
        try:
            return k, parse_fiche(k)
        except Exception as e:  # noqa
            return k, {"error": str(e)}

    done = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for fut in as_completed([ex.submit(work, k) for k in keys]):
            k, info = fut.result()
            all_items[k].update(info)
            done += 1
            if done % 50 == 0 or done == len(keys):
                print(f"  fiches: {done}/{len(keys)}", flush=True)

    rows = list(all_items.values())
    (ROOT / "raw_cabinets.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    ok_phone = sum(1 for r in rows if r.get("phone"))
    ok_exp = sum(1 for r in rows if r.get("experts"))
    print(f"OK: {len(rows)} cabinets | téléphone: {ok_phone} | experts: {ok_exp}")


if __name__ == "__main__":
    main()
