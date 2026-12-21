#!/usr/bin/env python3
"""
Boîte Fraîche — Prospection : enrichit les 100 cabinets sélectionnés via la recherche web
OpenRouter (plugin web → Exa) : site officiel, email public, page LinkedIn du cabinet,
profil LinkedIn de l'expert-comptable contact.

Entrée  : prospection/cabinets_selected.json
Sorties : prospection/cabinets_enriched.json + cache prospection/web_cache.json
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "scripts"))
import generate_pack as gp  # noqa: E402  (réutilise openrouter_chat, fetch_site, extract_contacts…)

PROMPT_VERSION = "c3"
CACHE_FILE = ROOT / "web_cache.json"
MIN_CONF = 70

EMAIL_BLOCKED_LOCALPARTS = (
    "rgpd", "dpo", "privacy", "cookies", "donneespersonnelles", "donnees-personnelles",
    "abuse", "postmaster", "webmaster", "noreply", "no-reply", "newsletter", "phishing",
)
EMAIL_JUNK_DOMAINS = tuple(gp.WEB_JUNK_EMAIL_DOMAINS) + ("local.fr", "localhost", "example.org", "test.fr")
EMAIL_PREFERRED_LOCAL = ("contact", "accueil", "bonjour", "hello", "info", "infos", "cabinet", "secretariat")


def email_valid(e: str, require_role: bool = False) -> bool:
    e = (e or "").strip().lower()
    if not re.match(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$", e):
        return False
    local, dom = e.split("@", 1)
    if any(local == b or local.startswith(b + ".") or local.startswith(b + "-") or local.startswith(b + "_")
           for b in EMAIL_BLOCKED_LOCALPARTS):
        return False
    if ".local." in dom or dom.endswith(".local") or any(dom == j or dom.endswith("." + j) for j in EMAIL_JUNK_DOMAINS):
        return False
    if require_role:
        return any(local == r or local.startswith(r + ".") or local.startswith(r + "-") or local.startswith(r + "_")
                   for r in gp.WEB_ROLE_LOCALPARTS)
    return True


def email_rank(e: str, site_host: str, city: str) -> tuple:
    local, dom = e.split("@", 1)
    same = 1 if (site_host and (dom == site_host or dom.endswith("." + site_host) or site_host.endswith("." + dom))) else 0
    city_word = gp.alnum_norm((city or "").split("-")[0])[:6]
    city_match = 1 if city_word and len(city_word) >= 4 and city_word in local else 0
    pref = 1 if any(local == p or local.startswith(p) for p in EMAIL_PREFERRED_LOCAL) else 0
    return (same, city_match, pref)

EXCLUDE_DOMAINS = [
    "annuaire.experts-comptables.org", "experts-comptables.org", "experts-comptables.fr",
    "pappers.fr", "societe.com", "verif.com", "pagesjaunes.fr", "annuaire-entreprises.data.gouv.fr",
    "infogreffe.fr", "manageo.fr", "bilansgratuits.fr", "societe-info.com", "leboncoin.fr",
    "indeed.fr", "indeed.com", "glassdoor.fr", "welcometothejungle.com", "hellowork.com",
    "monster.fr", "apec.fr", "optioncarriere.com", "jooble.org", "jobijoba.com", "cadremploi.fr",
    "figaro.fr", "leboncoin.fr", "xerfi.com", "verif.com", "dirigeant.fr", "societe.ninja",
    "bodacc.fr", "data.inpi.fr", "exa.ai", "facebook.com", "instagram.com", "youtube.com",
]
SOCIAL_DOMAINS = ("linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "tiktok.com", "youtube.com")

SYSTEM_PROMPT = """Tu prépares une liste de cabinets d'expertise comptable français à contacter.
Tu dois trouver leur présence en ligne à partir de la recherche web. Réponds STRICTEMENT par un seul objet JSON :
{"site_web": "https://... ou chaîne vide", "linkedin_cabinet": "https://www.linkedin.com/company/... ou chaîne vide", "linkedin_expert": "https://www.linkedin.com/in/... ou chaîne vide", "expert_linkedin_nom": "Prénom NOM ou chaîne vide", "email_public": "... ou chaîne vide", "confiance": 0-100, "preuve": "courte justification"}

Règles :
- "site_web" = site officiel du cabinet (son propre nom de domaine), avec concordance nom + ville. Pas un annuaire, pas LinkedIn/Facebook, pas PagesJaunes, pas Pappers/Societe.com. Sinon "".
- "linkedin_cabinet" = page LinkedIn ENTREPRISE officielle du cabinet (URL contenant linkedin.com/company/). Sinon "".
- "linkedin_expert" = profil LinkedIn personnel (URL contenant linkedin.com/in/) de l'un des experts-comptables du cabinet cités dans la fiche, en priorité le contact principal. Indique son nom dans "expert_linkedin_nom". Sinon "".
- "email_public" = email professionnel générique affiché sur le site officiel (contact@, cabinet@, accueil@, info@…). Sinon "".
- Ignore les annuaires, avis, offres d'emploi, réseaux sociaux pour "site_web".
- "confiance" = niveau de certitude global 0-100 ; n'accepte une URL que si tu es sûr à au moins 70 %.
- "preuve" = 1 phrase courte (domaine + indice concordant).
Réponds uniquement le JSON."""


def cache_key(cab: dict) -> str:
    raw = "|".join([PROMPT_VERSION, cab.get("cabinet", ""), cab.get("city", ""), cab.get("postal_code", ""),
                    cab.get("phone", ""), cab.get("contact_1", "")])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def prompt_for(cab: dict) -> str:
    return (
        "CABINET D'EXPERTISE COMPTABLE\n"
        f"Nom : {cab['cabinet']}\n"
        f"Ville : {cab['city']} ({cab['postal_code']})\n"
        f"Adresse : {cab.get('street', '')}\n"
        f"Téléphone : {cab.get('phone', '')}\n"
        f"Experts-comptables du cabinet : {cab.get('all_experts', '')}\n"
        f"Contact principal à retrouver sur LinkedIn : {cab.get('contact_1', '')}"
    )


def has_brand(url: str, cabinet: str) -> bool:
    return gp.url_matches_brand(url, cabinet)


def has_brand_or_expert(url: str, cab: dict) -> bool:
    """URL cohérente avec la dénomination du cabinet OU le nom d'un de ses experts."""
    if gp.url_matches_brand(url, cab["cabinet"]):
        return True
    slug = gp.alnum_norm(url.replace("https://", "").replace("http://", ""))
    for e in cab.get("experts", []):
        last = gp.alnum_norm(e.get("last", ""))
        if len(last) >= 4 and last in slug:
            return True
    return False


def robust_fetch_site(url: str, timeout: int = 10) -> tuple[str, int, str]:
    """fetch_site avec repli www. / http:// quand le domaine sans www ne répond pas."""
    final, status, html = gp.fetch_site(url, timeout=timeout)
    if status and 200 <= status < 400 and html:
        return final, status, html
    if status == 0 or status >= 500:
        p = urllib.parse.urlparse(url)
        host = p.hostname or ""
        cands = []
        if not host.startswith("www."):
            cands.append(urllib.parse.urlunparse(p._replace(netloc="www." + p.netloc)))
        if p.scheme == "https":
            cands.append(urllib.parse.urlunparse(p._replace(scheme="http")))
            if not host.startswith("www."):
                cands.append(urllib.parse.urlunparse(p._replace(scheme="http", netloc="www." + p.netloc)))
        for cand in cands:
            f2, s2, h2 = gp.fetch_site(cand, timeout=timeout)
            if s2 and 200 <= s2 < 400 and h2:
                return f2, s2, h2
    return final, status, html


def linkedin_company_ok(url: str, cab: dict, conf: int) -> bool:
    if not gp.social_url_ok(url) or not gp.host_matches(gp.url_host(url), ("linkedin.com",)):
        return False
    path = (urllib.parse.urlparse(url).path or "").lower()
    if not path.startswith("/company/"):
        return False
    return conf >= 85 or has_brand_or_expert(url, cab)


def linkedin_expert_match(url: str, cab: dict, conf: int) -> tuple[str, str]:
    """Retourne (url valide ou '', nom de l'expert identifié)."""
    if not url or not gp.social_url_ok(url) or not gp.host_matches(gp.url_host(url), ("linkedin.com",)):
        return "", ""
    path = (urllib.parse.urlparse(url).path or "").lower()
    if not path.startswith("/in/"):
        return "", ""
    slug = re.sub(r"[^a-z0-9]", "", gp.norm(urllib.parse.unquote(url.split("linkedin.com")[-1])))
    # match sur le nom de famille (ou prénom+nom) d'un des experts du cabinet
    for e in cab.get("experts", []):
        last = re.sub(r"[^a-z0-9]", "", gp.norm(e.get("last", "")))
        first = re.sub(r"[^a-z0-9]", "", gp.norm(e.get("first", "")))
        if last and len(last) >= 3 and last in slug:
            return url, e.get("display", "")
        if first and last and (first[:5] + last[:6]) in slug:
            return url, e.get("display", "")
    if conf >= 85:
        return url, ""
    return "", ""


def find_email_on_site(site: str, html_home: str) -> tuple[str, str]:
    """Cherche un email pro sur la page d'accueil puis quelques pages contact classiques."""
    host = gp.url_host(site)
    email, phone = gp.extract_contacts(html_home, host)
    if email:
        return email, phone
    if not site:
        return "", phone
    base = site.rstrip("/")
    for suffix in ("/contact", "/contact/", "/contactez-nous", "/nous-contacter", "/contact.html", "/fr/contact"):
        url = base + suffix
        final, status, html = robust_fetch_site(url, timeout=7)
        if status and 200 <= status < 400 and html:
            e2, p2 = gp.extract_contacts(html, host)
            if e2:
                return e2, phone or p2
    return "", phone


def sanitize(obj: dict | None, cab: dict, api_key: str, model: str) -> dict | None:
    if not isinstance(obj, dict):
        return None
    site = gp.clean_text(obj.get("site_web"))
    li_cab = gp.clean_text(obj.get("linkedin_cabinet"))
    li_exp = gp.clean_text(obj.get("linkedin_expert"))
    li_exp_nom = gp.clean_text(obj.get("expert_linkedin_nom"))
    email = gp.clean_text(obj.get("email_public")).lower()
    preuve = gp.clean_text(obj.get("preuve"))[:220]
    try:
        conf = int(round(float(obj.get("confiance"))))
    except Exception:
        conf = 0
    conf = max(0, min(100, conf))
    if conf < MIN_CONF:
        site = li_cab = li_exp = ""
    # --- site web ---
    final_site, html_home = "", ""
    if site:
        h = gp.url_host(site)
        ok = (site.lower().startswith(("http://", "https://")) and h and "." in h
              and not gp.host_matches(h, EXCLUDE_DOMAINS) and not gp.host_matches(h, SOCIAL_DOMAINS)
              and (conf >= 85 or has_brand_or_expert(site, cab)))
        if ok:
            final, status, html = robust_fetch_site(site, timeout=10)
            if status and 200 <= status < 400 and html:
                final_site, html_home = final or site, html
            else:
                # certains sites bloquent les bots (403/429) : on garde l'URL si confiance élevée
                if status in (401, 403, 406, 429) and conf >= 80:
                    final_site = site
    # --- LinkedIn cabinet ---
    if li_cab and not linkedin_company_ok(li_cab, cab, conf):
        li_cab = ""
    # --- LinkedIn expert ---
    if li_exp:
        li_exp, matched = linkedin_expert_match(li_exp, cab, conf)
        if li_exp:
            li_exp_nom = matched or li_exp_nom
        else:
            li_exp_nom = ""
    else:
        li_exp_nom = ""
    # --- email (site officiel prioritaire, sinon email donné par l'IA s'il est générique et valide) ---
    email_site, phone_site = ("", "")
    if final_site and html_home:
        email_site, phone_site = find_email_on_site(final_site, html_home)
    site_host = gp.url_host(final_site) if final_site else ""
    cands = []
    if email_valid(email_site, require_role=False):
        cands.append((email_site.lower(), "site"))
    if email_valid(email, require_role=True):
        cands.append((email.lower(), "ia"))
    if cands:
        best = max(cands, key=lambda c: (email_rank(c[0], site_host, cab.get("city", "")), c[1] == "site"))
        email_final, email_source = best
    else:
        email_final, email_source = "", ""
    return {
        "site_web": final_site, "linkedin_cabinet": li_cab, "linkedin_expert": li_exp,
        "expert_linkedin_nom": li_exp_nom, "email_public": email_final, "email_source": email_source,
        "confiance": conf, "preuve": preuve,
    }


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="Ne traite que les N premiers cabinets à enrichir (test).")
    ap.add_argument("--force", action="store_true", help="Ignore le cache.")
    args = ap.parse_args()

    gp.load_env()
    api_key = (gp.os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if not api_key:
        raise SystemExit("OPENROUTER_API_KEY manquante (.env)")
    model = (gp.os.environ.get("OPENROUTER_MODEL") or "").strip() or gp.DEFAULT_AI_MODEL
    cabs = json.loads((ROOT / "cabinets_selected.json").read_text(encoding="utf-8"))
    try:
        cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    todo = []
    for c in cabs:
        k = cache_key(c)
        c["_cache_key"] = k
        if cache.get(k) and not args.force:
            c.update({kk: cache[k].get(kk, "") for kk in
                      ("site_web", "linkedin_cabinet", "linkedin_expert", "expert_linkedin_nom", "email_public", "email_source", "confiance", "preuve")})
        else:
            todo.append(c)
    if args.limit is not None:
        todo = todo[:args.limit]
    print(f"cabinets: {len(cabs)} | en cache: {len(cabs) - len(todo)} | à enrichir: {len(todo)}")

    def work(cab: dict) -> tuple[dict, dict | None, float]:
        msgs = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt_for(cab)}]
        extra = {"plugins": [{"id": "web", "engine": "exa", "mode": "auto", "max_results": 5,
                              "exclude_domains": EXCLUDE_DOMAINS}]}
        content, usage = gp.openrouter_chat(msgs, api_key=api_key, model=model, max_tokens=700,
                                            temperature=0.1, timeout=90, extra=extra)
        cost = float(usage.get("cost") or 0.0)
        res = sanitize(gp.parse_ai_json(content), cab, api_key, model)
        if res is None:
            content, usage = gp.openrouter_chat(
                msgs + [{"role": "assistant", "content": content or "(vide)"},
                        {"role": "user", "content": "Réponse invalide. Réponds uniquement par l'objet JSON demandé."}],
                api_key=api_key, model=model, max_tokens=700, temperature=0.1, timeout=90, extra=extra)
            cost += float(usage.get("cost") or 0.0)
            res = sanitize(gp.parse_ai_json(content), cab, api_key, model)
        return cab, res, cost

    total_cost, done, fail = 0.0, 0, 0
    if todo:
        with ThreadPoolExecutor(max_workers=5) as ex:
            futs = {ex.submit(work, c): c for c in todo}
            for fut in as_completed(futs):
                c = futs[fut]
                done += 1
                try:
                    _, res, cost = fut.result()
                    total_cost += cost
                    if res is not None:
                        cache[c["_cache_key"]] = {**res, "model": model, "ts": dt.datetime.now().isoformat(timespec="seconds")}
                        c.update(res)
                    else:
                        fail += 1
                        c.update({"site_web": "", "linkedin_cabinet": "", "linkedin_expert": "", "expert_linkedin_nom": "",
                                  "email_public": "", "email_source": "", "confiance": 0, "preuve": ""})
                        print(f"  ⚠️ réponse invalide: {c['cabinet']}", flush=True)
                except Exception as e:
                    fail += 1
                    print(f"  ⚠️ échec {c['cabinet']}: {str(e)[:120]}", flush=True)
                if done % 10 == 0 or done == len(todo):
                    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
                    n_site = sum(1 for x in cabs if x.get("site_web"))
                    n_li_c = sum(1 for x in cabs if x.get("linkedin_cabinet"))
                    n_li_e = sum(1 for x in cabs if x.get("linkedin_expert"))
                    print(f"  {done}/{len(todo)} — sites: {n_site}, LinkedIn cabinets: {n_li_c}, LinkedIn experts: {n_li_e}, échecs: {fail}, coût: {total_cost:.4f} $", flush=True)
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    for c in cabs:
        c.pop("_cache_key", None)
    (ROOT / "cabinets_enriched.json").write_text(json.dumps(cabs, ensure_ascii=False, indent=1), encoding="utf-8")
    print("TERMINÉ:", len(cabs), "cabinets |",
          "sites:", sum(1 for c in cabs if c.get("site_web")),
          "| LinkedIn cabinet:", sum(1 for c in cabs if c.get("linkedin_cabinet")),
          "| LinkedIn expert:", sum(1 for c in cabs if c.get("linkedin_expert")),
          "| emails:", sum(1 for c in cabs if c.get("email_public")),
          "| coût:", round(total_cost, 4), "$")


if __name__ == "__main__":
    main()
