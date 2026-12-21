#!/usr/bin/env python3
"""
Boîte Fraîche — générateur de pack hebdomadaire BODACC.

Récupère les créations d'entreprises publiées au BODACC pour un département
sur une semaine, nettoie les données, les enrichit avec une IA (OpenRouter)
— secteur corrigé, résumé d'activité, accroche d'appel, score de pertinence —
calcule une priorité, puis écrit :
  - packs/pack_<dept>_<annee>-W<semaine>.csv   (pack complet, à livrer au client)
  - site/data/echantillon_boitefraiche_<dept>.csv (échantillon public, 30 lignes)
  - site/data/pack<dept>.js                    (données pour la landing page)

Sources :
  - BODACC (DILA) via l'API Opendatasoft annonces-commerciales (données publiques)
  - OpenRouter (clé OPENROUTER_API_KEY dans .env ou l'environnement) — optionnel :
    sans clé, le script retombe sur la classification par mots-clés.
Aucune dépendance externe : python3 stdlib uniquement.

Usage :
  python3 scripts/generate_pack.py --dept 13
  python3 scripts/generate_pack.py --dept 13 --end 2026-12-20 --days 7
  python3 scripts/generate_pack.py --dept 13 --no-ai        # sans IA
  python3 scripts/generate_pack.py --dept 13 --ai-limit 10  # tester l'IA sur 10 lignes
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/annonces-commerciales/records"
UA = {"User-Agent": "BoiteFraiche/0.1 (prototype; contact: bonjour@boitefraiche.fr)"}

# ---------------------------------------------------------------------------
# Enrichissement IA via OpenRouter
# ---------------------------------------------------------------------------
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
AI_CACHE_FILE = ROOT / "packs" / "ai_cache.json"   # packs/ est ignoré par git
DEFAULT_AI_MODEL = "deepseek/deepseek-v4.1-flash-1017"

SECTEURS_CHOICES = [
    "Immobilier", "BTP & travaux", "Conseil & digital", "Commerce",
    "Restauration & hôtellerie", "Santé & bien-être", "Transport & logistique",
    "Finance & assurances", "Formation & éducation", "Juridique",
    "Événementiel & loisirs", "Industrie & artisanat", "Agriculture",
    "Holding & participations", "Autre",
]

# Seuils du score IA (0-100) → priorité de contact
AI_SCORE_A = 78   # à appeler en premier (vraies sociétés actives)
AI_SCORE_B = 55   # secondaire (holdings, SCI, indépendants prometteurs)
AI_PROMPT_VERSION = "v3"   # à incrémenter pour invalider le cache IA après modification du prompt

AI_SYSTEM_PROMPT = """Tu es analyste B2B pour un cabinet d'expertise comptable français.
Pour l'entreprise fournie, réponds STRICTEMENT par un seul objet JSON, sans markdown ni texte autour :
{"secteur": "...", "resume": "...", "accroche": "...", "score": 0}

Règles :
- "secteur" : UN SEUL choix parmi : Immobilier | BTP & travaux | Conseil & digital | Commerce | Restauration & hôtellerie | Santé & bien-être | Transport & logistique | Finance & assurances | Formation & éducation | Juridique | Événementiel & loisirs | Industrie & artisanat | Agriculture | Holding & participations | Autre. Choisis le secteur de l'activité PRINCIPALE (la première citée), pas un secteur secondaire.
  Précisions : pharmacie, officine, cabinet médical, paramédical, bien-être → Santé & bien-être. Salle de sport, fitness, coaching sportif, loisirs → Événementiel & loisirs. Expertise comptable, comptabilité, audit, assurance, courtage, banque → Finance & assurances. Marchand de biens, location meublée, promotion → Immobilier. Prise de participations / holding → Holding & participations. N'utilise "Autre" qu'en dernier recours.
- "resume" : 1 phrase en français, 100 caractères maximum, sans jargon, qui explique ce que fait réellement l'entreprise. Si l'activité est vide, écris "Société immatriculée sans activité déclarée."
- "accroche" : UNE seule phrase COMPLÈTE et courte (100 caractères maximum, 15 mots maximum), en vouvoiement, prête à être dite au téléphone par l'expert-comptable au dirigeant. Spécifique à l'activité et au stade de l'entreprise (elle vient d'être immatriculée), utile, sans promesse exagérée. Exemple : "Vous venez de créer votre société : mettons en place votre suivi comptable dès maintenant."
- "score" : entier 0-100 = pertinence pour un cabinet d'expertise comptable. 85-100 = société active avec un vrai besoin comptable dès maintenant ; 70-84 = société active au profil correct ; 55-69 = SCI, holding ou structure au besoin ponctuel ; 30-54 = indépendant / micro-entrepreneur ; 0-29 = entité sans activité ou sans potentiel. ATTENTION : si l'entreprise est elle-même un cabinet d'expertise comptable, de commissariat aux comptes ou de comptabilité, c'est un CONCURRENT du client → score maximum 20.
Réponds uniquement le JSON."""


def load_env(path: Path | None = None) -> None:
    """Charge .env (sans écraser les variables déjà définies dans l'environnement)."""
    path = path or (ROOT / ".env")
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and not os.environ.get(k):
            os.environ[k] = v


def ai_cache_key(row: dict) -> str:
    raw = "|".join([AI_PROMPT_VERSION, row.get("nom", ""), row.get("activite", ""), row.get("ville", ""),
                    row.get("forme_juridique", "")])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def truncate_clean(text: str, maxlen: int = 160) -> str:
    """Coupe proprement : d'abord à la dernière ponctuation forte (phrase complète),
    sinon au dernier mot avant maxlen (ajoute … si tronqué)."""
    text = (text or "").strip()
    if len(text) <= maxlen:
        return text
    cut = text[:maxlen]
    ends = list(re.finditer(r"[.!?](?=\s|$)", cut))
    if ends and ends[-1].end() >= 70:
        return cut[:ends[-1].end()].strip()
    if " " in cut:
        cut = cut[:cut.rfind(" ")].rstrip()
    return cut.rstrip(",;:.") + "…"


def load_ai_cache() -> dict:
    try:
        return json.loads(AI_CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_ai_cache(cache: dict) -> None:
    AI_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    AI_CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def ai_prompt_for(row: dict) -> str:
    cap = f"{int(row['capital']):,} €".replace(",", " ") if row.get("capital") else "non renseigné"
    return (
        "ENTREPRISE\n"
        f"Nom : {row.get('nom', '')}\n"
        f"Type : {row.get('type', '')} — {row.get('forme_juridique', '')}\n"
        f"Capital : {cap}\n"
        f"Ville : {row.get('ville', '')} ({row.get('code_postal', '')})\n"
        f"Dirigeant(s) : {row.get('dirigeants', '')[:250]}\n"
        f"Activité déclarée au BODACC : {(row.get('activite') or '(non renseignée)')[:1500]}"
    )


def openrouter_chat(messages: list[dict], *, api_key: str, model: str,
                    max_tokens: int = 450, temperature: float = 0.2,
                    timeout: int = 60, retries: int = 4,
                    extra: dict | None = None) -> tuple[str, dict]:
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "reasoning": {"enabled": False},
    }
    if extra:
        for k, v in extra.items():
            payload[k] = v
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://boitefraiche.fr",
        "X-Title": "Boite Fraiche",
        "User-Agent": UA["User-Agent"],
    }
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(OPENROUTER_URL, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.load(resp)
            content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            return content, (data.get("usage") or {})
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "ignore")[:200]
            except Exception:
                pass
            last_err = RuntimeError(f"HTTP {e.code} {body}")
            if e.code in (400, 401, 402, 403):   # inutile de réessayer
                break
        except Exception as e:  # timeout, réseau, JSON…
            last_err = e
        time.sleep(1.2 * attempt)
    raise RuntimeError(f"OpenRouter: {last_err}")


def parse_ai_json(text: str) -> dict | None:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def sanitize_ai(obj: dict | None, fallback_secteur: str) -> dict | None:
    if not isinstance(obj, dict):
        return None
    secteur = clean_text(obj.get("secteur"))
    if secteur not in SECTEURS_CHOICES:
        match = next((s for s in SECTEURS_CHOICES if norm(s) == norm(secteur)), None)
        secteur = match or fallback_secteur
    # "Autre" donné par l'IA alors que la règle mots-clés a trouvé mieux → on garde la règle
    if secteur == "Autre" and fallback_secteur and fallback_secteur != "Autre":
        secteur = fallback_secteur
    resume = truncate_clean(clean_text(obj.get("resume")), 150)
    accroche = truncate_clean(clean_text(obj.get("accroche")), 165)
    try:
        score = int(round(float(obj.get("score"))))
    except Exception:
        score = None
    if not resume or not accroche or score is None:
        return None
    score = max(0, min(100, score))
    return {"secteur": secteur, "resume": resume, "accroche": accroche, "score": score}


COMPETITOR_MARKERS = (
    "exercice de la profession d'expert-comptable", "cabinet d'expertise comptable",
    "cabinet de comptabilite", "commissariat aux comptes", "expertise comptable et de commissariat",
)


def is_competitor(row: dict) -> bool:
    """Vrai si l'entreprise est elle-même un cabinet comptable (concurrent du client)."""
    a = norm(row.get("activite", ""))
    return any(m in a for m in (norm(x) for x in COMPETITOR_MARKERS))


def apply_ai(row: dict, ai: dict) -> None:
    """Applique le résultat IA à la ligne (avec garde-fou concurrent)."""
    if is_competitor(row):
        ai = {**ai, "score": min(int(ai["score"]), 20)}
    row.update({"secteur": ai["secteur"], "resume_ia": ai["resume"],
                "accroche_ia": ai["accroche"], "score_ia": ai["score"]})


def ai_enrich_rows(rows: list[dict], *, api_key: str, model: str, workers: int = 8,
                   limit: int | None = None, force: bool = False) -> tuple[int, int, float]:
    """Enrichit les lignes en place (secteur, resume_ia, accroche_ia, score_ia).
    Retourne (nb enrichis via IA, nb en cache, coût total en USD)."""
    cache = load_ai_cache()
    todo: list[tuple[dict, str]] = []
    nb_cache = 0
    for row in rows:
        key = ai_cache_key(row)
        cached = cache.get(key)
        if cached and not force:
            ai = sanitize_ai(cached, row["secteur"])
            if ai:
                apply_ai(row, ai)
                nb_cache += 1
                continue
        todo.append((row, key))

    if limit is not None:
        todo = todo[:max(0, limit)]

    nb_api, nb_fail, cost = 0, 0, 0.0
    lock = threading.Lock()
    last_save = time.time()

    def work(row: dict) -> tuple[dict, str | None, dict | None, float]:
        content, usage = openrouter_chat(
            [{"role": "system", "content": AI_SYSTEM_PROMPT}, {"role": "user", "content": ai_prompt_for(row)}],
            api_key=api_key, model=model,
        )
        ai = sanitize_ai(parse_ai_json(content), row["secteur"])
        cost_local = float(usage.get("cost") or 0.0)
        if ai is None:
            # Deuxième chance : on signale l'erreur de format au modèle et on redemande.
            content, usage = openrouter_chat(
                [{"role": "system", "content": AI_SYSTEM_PROMPT},
                 {"role": "user", "content": ai_prompt_for(row)},
                 {"role": "assistant", "content": content or "(vide)"},
                 {"role": "user", "content": "Réponse invalide. Réponds uniquement par l'objet JSON demandé, avec les 4 clés secteur, resume, accroche, score, et une accroche complète de moins de 110 caractères."}],
                api_key=api_key, model=model,
            )
            cost_local += float(usage.get("cost") or 0.0)
            ai = sanitize_ai(parse_ai_json(content), row["secteur"])
        return row, content, ai, cost_local

    total_todo = len(todo)
    if total_todo:
        print(f"  IA : {total_todo} entreprises à analyser via OpenRouter ({model})…", flush=True)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futures = {ex.submit(work, row): (row, key) for row, key in todo}
        done = 0
        for fut in as_completed(futures):
            row, key = futures[fut]
            done += 1
            try:
                _, _, ai, c = fut.result()
                cost += c
                if ai:
                    apply_ai(row, ai)
                    cache[key] = {**ai, "model": model, "ts": dt.datetime.now().isoformat(timespec="seconds")}
                    nb_api += 1
                else:
                    nb_fail += 1
                    print(f"    ⚠️  IA réponse invalide après 2 essais pour {row.get('nom', '?')[:40]}", flush=True)
            except Exception as e:
                nb_fail += 1
                print(f"    ⚠️  IA échec pour {row.get('nom', '?')[:40]} : {str(e)[:140]}", flush=True)
            if done % 20 == 0 or done == total_todo:
                print(f"    {done}/{total_todo} analysées ({nb_fail} échecs, {cost:.4f} $)", flush=True)
            if time.time() - last_save > 5:
                with lock:
                    save_ai_cache(cache)
                last_save = time.time()
    save_ai_cache(cache)
    return nb_api, nb_cache, cost


# ---------------------------------------------------------------------------
# Recherche web via OpenRouter (plugin "web" → Exa) : site officiel + page sociale
# ---------------------------------------------------------------------------
WEB_PROMPT_VERSION = "w1"
WEB_CACHE_FILE = ROOT / "packs" / "web_cache.json"
WEB_MIN_CONFIANCE = 70

# Annuaires, registres, annonces légales, agrégateurs : jamais un "site officiel"
WEB_EXCLUDE_DOMAINS = [
    "pappers.fr", "societe.com", "verif.com", "annuaire-entreprises.data.gouv.fr", "bodacc.fr",
    "infogreffe.fr", "pagesjaunes.fr", "manageo.fr", "bilansgratuits.fr", "societe-info.com",
    "leboncoin.fr", "mesinfos.fr", "petitesaffiches.fr", "lefigaro.fr", "actu.fr",
    "moniterritory.com", "dataprospects.fr", "rubypayeur.com", "contract-factory.com",
    "welipro.com", "registrius.com", "deedz.fr", "lelegaliste.fr", "compadex.com",
    "societeco.com", "expertsfiables.fr", "openbase.fr", "data.inpi.fr", "exa.ai",
    "societe.ninja", "dirigeant.fr", "entreprises.lefigaro.fr",
]

WEB_SYSTEM_PROMPT = """Tu cherches la présence en ligne d'une entreprise française récemment immatriculée au BODACC.
Utilise la recherche web. Réponds STRICTEMENT par un seul objet JSON, sans markdown ni texte autour :
{"site_web": "https://... ou chaîne vide", "page_sociale": "https://... ou chaîne vide", "confiance": 0-100, "preuve": "courte justification"}

Règles :
- "site_web" = site officiel de l'entreprise (son propre nom de domaine), avec concordance nom + ville/activité (ou dirigeant). Sinon "".
- "page_sociale" = page Instagram, Facebook ou LinkedIn OFFICIELLE de l'entreprise (pas un annuaire, pas un particulier), si identifiée avec certitude (nom + ville/activité concordants). Sinon "".
- Ignore annuaires, avis, annonces légales, registres. Sois STRICT : en cas de doute, renvoie "".
- "confiance" = niveau de certitude global (0-100). N'accepte un site ou une page que si tu es sûr à au moins 70 %.
- "preuve" = 1 phrase courte (domaine + indice concordant).
Réponds uniquement le JSON."""

WEB_SOCIAL_DOMAINS = ("instagram.com", "facebook.com", "linkedin.com")
WEB_JUNK_EMAIL_DOMAINS = (
    "wixpress.com", "sentry.io", "example.com", "domain.com", "email.com", "godaddy.com",
    "shopify.com", "wordpress.com", "wix.com", "squarespace.com", "jimdo.com",
)
WEB_ROLE_LOCALPARTS = ("contact", "bonjour", "hello", "info", "infos", "accueil", "direction", "cabinet",
                       "secretariat", "commercial", "admin", "administration", "devis", "rh", "recrutement")


def host_matches(host: str, domains: tuple[str, ...] | list[str]) -> bool:
    host = (host or "").lower()
    return any(host == d or host.endswith("." + d) for d in domains)


def url_host(url: str) -> str:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def is_web_target(row: dict) -> bool:
    """Recherche web pour les sociétés et les indépendants ayant un nom commercial
    (pas pour les indépendants au nom de personne : quasi aucun site)."""
    if row.get("type") == "Société":
        return True
    return norm(row.get("nom", "")) != norm(row.get("dirigeants", ""))


def web_cache_key(row: dict) -> str:
    raw = "|".join([WEB_PROMPT_VERSION, row.get("nom", ""), row.get("ville", ""), (row.get("activite") or "")[:200]])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def load_web_cache() -> dict:
    try:
        return json.loads(WEB_CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_web_cache(cache: dict) -> None:
    WEB_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    WEB_CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def fetch_site(url: str, timeout: int = 8) -> tuple[str, int, str]:
    """Récupère la page d'accueil du site (suit les redirections). Retourne (url finale, status, html)."""
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.6",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read(180000)
            final = resp.geturl()
            if "html" not in ctype and "text" not in ctype:
                return final, 0, ""
            return final, resp.status, raw.decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return url, e.code, ""
    except Exception:
        return url, 0, ""


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:(?:\+|00)33[\s.\-]?(?:\(0\)[\s.\-]?)?|0)[1-9](?:[\s.\-]?\d{2}){4}")


def fr_phone_digits(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0033"):
        digits = digits[4:]
    elif digits.startswith("33") and len(digits) == 11:
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = digits[1:]
    return digits


def phone_is_placeholder(raw: str) -> bool:
    """Filtre les faux numéros de gabarits (06 00 00 00 00, 01 23 45 67 89…)."""
    digits = fr_phone_digits(raw)
    return (len(digits) != 9 or len(set(digits)) <= 2 or "000000" in digits or "00000" in digits
            or digits in ("123456789", "987654321") or digits.startswith("0000"))


def format_fr_phone(raw: str) -> str:
    digits = fr_phone_digits(raw)
    if phone_is_placeholder(digits):
        return ""
    return "+33 " + digits[0] + " " + " ".join(digits[i:i + 2] for i in range(1, 9, 2))


# Mots trop génériques pour servir de "marque" dans une URL
BRAND_STOPWORDS = {
    "groupe", "france", "conseil", "conseils", "services", "service", "solutions", "solution",
    "holding", "assurances", "assurance", "patrimoine", "immobilier", "immobiliere", "invest",
    "investissements", "investissement", "developpement", "production", "distribution", "creation",
    "creative", "studio", "atelier", "maison", "cabinet", "societe", "entreprise", "tech", "digital",
    "group", "sante", "saint", "sainte", "marseille", "provences", "provence", "azur", "sud", "paca",
    "sas", "sarl", "sci", "selas", "selarl", "eurl", "sasu",
}


def alnum_norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", norm(s))


def brand_tokens(nom: str) -> list[str]:
    words = [alnum_norm(w) for w in re.split(r"[^A-Za-zÀ-ÿ0-9]+", nom or "")]
    return [w for w in words if len(w) >= 4 and w not in BRAND_STOPWORDS]


def url_matches_brand(url: str, nom: str) -> bool:
    """Vrai si l'URL contient au moins un mot significatif de la dénomination
    (ou si la dénomination n'a aucun mot exploitable, ex. « X'Up »)."""
    tokens = brand_tokens(nom)
    if not tokens:
        return True
    slug = alnum_norm(url.replace("https://", "").replace("http://", ""))
    return any(t in slug for t in tokens)


def social_url_ok(url: str) -> bool:
    """Accepte une vraie page/profil (pas un post, un reels ou un partage)."""
    p = urllib.parse.urlparse(url)
    host = url_host(url)
    path = (p.path or "").lower()
    seg = [s for s in path.split("/") if s]
    if host_matches(host, ("linkedin.com",)):
        return len(seg) >= 2 and seg[0] in ("company", "in", "school")
    if host_matches(host, ("instagram.com",)):
        return len(seg) >= 1 and seg[0] not in ("p", "reel", "reels", "explore", "stories", "tv")
    if host_matches(host, ("facebook.com",)):
        if any(x in path for x in ("/posts/", "/photos/", "/videos/", "/reel/", "/permalink/", "/photo")):
            return False
        return len(seg) >= 1 and seg[0] not in ("sharer", "share", "groups", "events", "search", "login")
    return False


def clean_web_urls(site: str, social: str, conf: int, row: dict) -> tuple[str, str]:
    if conf < WEB_MIN_CONFIANCE:
        return "", ""
    nom = row.get("nom", "")
    if site:
        h = url_host(site)
        if (not site.lower().startswith(("http://", "https://")) or not h or "." not in h
                or host_matches(h, WEB_EXCLUDE_DOMAINS) or host_matches(h, WEB_SOCIAL_DOMAINS)
                or (conf < 90 and not url_matches_brand(site, nom))):
            site = ""
    if social:
        if (not social.lower().startswith(("http://", "https://")) or not social_url_ok(social)
                or (conf < 90 and not url_matches_brand(social, nom))):
            social = ""
    return site, social


def extract_contacts(html: str, site_host: str) -> tuple[str, str]:
    """Extrait l'email et le téléphone professionnels publiés sur le site officiel."""
    html = html or ""
    candidates: list[str] = []
    for m in re.finditer(r"mailto:([^\"'?>\s]+)", html, re.I):
        candidates.append(urllib.parse.unquote(m.group(1)))
    candidates.extend(EMAIL_RE.findall(html))
    scored: dict[str, int] = {}
    for raw in candidates:
        email = raw.strip().strip(".,;:").lower()
        if "@" not in email or email.count("@") != 1:
            continue
        local, dom = email.split("@", 1)
        if not local or any(dom.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".woff", ".css", ".js")):
            continue
        if host_matches(dom, WEB_JUNK_EMAIL_DOMAINS):
            continue
        score = 0
        if site_host and (dom == site_host or dom.endswith("." + site_host) or site_host.endswith("." + dom)):
            score += 2
        if local in WEB_ROLE_LOCALPARTS or any(local.startswith(r + ".") or local.startswith(r + "-") or local.startswith(r + "_") for r in WEB_ROLE_LOCALPARTS):
            score += 1
        if score > 0:
            scored[email] = max(scored.get(email, 0), score)
    email = max(scored, key=lambda e: scored[e]) if scored else ""
    phone = ""
    for m in PHONE_RE.finditer(html):
        formatted = format_fr_phone(m.group(0))
        if formatted:
            phone = formatted
            break
    return email, phone


def web_sanitize(obj: dict | None, row: dict) -> dict | None:
    if not isinstance(obj, dict):
        return None
    site = clean_text(obj.get("site_web"))
    social = clean_text(obj.get("page_sociale"))
    preuve = clean_text(obj.get("preuve"))[:220]
    try:
        conf = int(round(float(obj.get("confiance"))))
    except Exception:
        conf = 0
    conf = max(0, min(100, conf))
    site, social = clean_web_urls(site, social, conf, row)
    email, phone = "", ""
    if site:
        final, status, html = fetch_site(site)
        if status and 200 <= status < 400:
            site = final or site
            email, phone = extract_contacts(html, url_host(site))
        else:
            site = ""
    return {"site_web": site, "page_sociale": social, "confiance": conf, "preuve": preuve,
            "email_public": email, "telephone_public": phone}


def web_revalidate(res: dict, row: dict) -> dict:
    """Réapplique les règles de qualité (marque, forme d'URL, faux numéros) à une
    entrée en cache — permet de durcir les règles sans relancer les recherches."""
    conf = int(res.get("confiance") or 0)
    site, social = clean_web_urls(res.get("site_web", "") or "", res.get("page_sociale", "") or "", conf, row)
    phone = res.get("telephone_public", "") or ""
    if phone and phone_is_placeholder(phone):
        phone = ""
    return {**res, "site_web": site, "page_sociale": social, "telephone_public": phone}


def apply_web(row: dict, res: dict) -> None:
    row.update({
        "site_web": res.get("site_web", ""), "page_sociale": res.get("page_sociale", ""),
        "web_confiance": res.get("confiance", 0), "email_public": res.get("email_public", ""),
        "telephone_public": res.get("telephone_public", ""),
    })


def web_prompt_for(row: dict) -> str:
    lines = [f"Entreprise : {row.get('nom', '')}"]
    if row.get("type"):
        lines.append(f"Type : {row.get('type')} — {row.get('forme_juridique', '')}")
    if row.get("resume_ia"):
        lines.append(f"Activité (résumé) : {row.get('resume_ia')}")
    if row.get("activite"):
        lines.append(f"Activité (BODACC) : {row.get('activite')[:700]}")
    lines.append(f"Ville : {row.get('ville', '')} ({row.get('code_postal', '')})")
    if row.get("dirigeants"):
        lines.append(f"Dirigeant(s) : {row.get('dirigeants')[:200]}")
    if row.get("date_immatriculation"):
        lines.append(f"Immatriculée le : {row.get('date_immatriculation')} (entreprise toute récente)")
    return "\n".join(lines)


def web_enrich_rows(rows: list[dict], *, api_key: str, model: str, workers: int = 6,
                    limit: int | None = None, force: bool = False) -> tuple[int, int, int, float]:
    """Recherche le site officiel / la page sociale via le plugin web d'OpenRouter (Exa).
    Retourne (nb recherchés via API, nb en cache, nb en échec, coût USD)."""
    cache = load_web_cache()
    todo: list[tuple[dict, str]] = []
    nb_cache = 0
    for row in rows:
        if not is_web_target(row):
            continue
        key = web_cache_key(row)
        cached = cache.get(key)
        if cached and not force:
            res = web_revalidate(cached, row)
            cache[key] = res
            apply_web(row, res)
            nb_cache += 1
            continue
        todo.append((row, key))
    if limit is not None:
        todo = todo[:max(0, limit)]

    nb_api, nb_fail, cost = 0, 0, 0.0
    last_save = time.time()
    total_todo = len(todo)
    if total_todo:
        print(f"  Web : recherche du site officiel pour {total_todo} entreprises (plugin web OpenRouter → Exa)…", flush=True)

    def work(row: dict) -> tuple[dict, dict | None, float]:
        msgs = [{"role": "system", "content": WEB_SYSTEM_PROMPT}, {"role": "user", "content": web_prompt_for(row)}]
        extra = {"plugins": [{"id": "web", "engine": "exa", "mode": "auto", "max_results": 4,
                              "exclude_domains": WEB_EXCLUDE_DOMAINS}]}
        content, usage = openrouter_chat(msgs, api_key=api_key, model=model, max_tokens=600,
                                         temperature=0.1, timeout=90, extra=extra)
        c_local = float(usage.get("cost") or 0.0)
        res = web_sanitize(parse_ai_json(content), row)
        if res is None:
            content, usage = openrouter_chat(
                msgs + [{"role": "assistant", "content": content or "(vide)"},
                        {"role": "user", "content": "Réponse invalide. Réponds uniquement par l'objet JSON demandé (site_web, page_sociale, confiance, preuve)."}],
                api_key=api_key, model=model, max_tokens=600, temperature=0.1, timeout=90, extra=extra)
            c_local += float(usage.get("cost") or 0.0)
            res = web_sanitize(parse_ai_json(content), row)
        return row, res, c_local

    if total_todo:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futures = {ex.submit(work, row): (row, key) for row, key in todo}
            done = 0
            for fut in as_completed(futures):
                row, key = futures[fut]
                done += 1
                try:
                    _, res, c = fut.result()
                    cost += c
                    if res is not None:
                        apply_web(row, res)
                        cache[key] = {**res, "model": model, "ts": dt.datetime.now().isoformat(timespec="seconds")}
                        nb_api += 1
                    else:
                        nb_fail += 1
                        print(f"    ⚠️  Web réponse invalide pour {row.get('nom', '?')[:40]}", flush=True)
                except Exception as e:
                    nb_fail += 1
                    print(f"    ⚠️  Web échec pour {row.get('nom', '?')[:40]} : {str(e)[:140]}", flush=True)
                if done % 20 == 0 or done == total_todo:
                    n_site = sum(1 for r, _ in todo if r.get("site_web"))
                    print(f"    {done}/{total_todo} recherchées ({nb_fail} échecs, {cost:.4f} $, sites trouvés: {n_site})", flush=True)
                if time.time() - last_save > 5:
                    save_web_cache(cache)
                    last_save = time.time()
    save_web_cache(cache)
    return nb_api, nb_cache, nb_fail, cost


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
                           "ostéopathe", "osteopathe", "naturopath", "pharmacie", "officine", "parapharmacie")),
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
        "resume_ia": "",
        "accroche_ia": "",
        "score_ia": None,
        "rue": rue,
        "code_postal": cp or clean_text(r.get("cp")),
        "ville": ville,
        "date_immatriculation": date_immat,
        "date_debut_activite": date_debut,
        "date_parution": clean_text(r.get("dateparution")),
        "priorite": priorite,
        "site_web": "",
        "page_sociale": "",
        "email_public": "",
        "telephone_public": "",
        "web_confiance": None,
        "url_bodacc": clean_text(r.get("url_complete")),
        "id_bodacc": clean_text(r.get("id")),
    }


def compute_priorite(row: dict) -> str:
    """Priorité de contact pour un cabinet comptable.
    Avec IA : basée sur le score de pertinence (score_ia).
    Sans IA : règles — A = société active hors SCI pure avec capital > 0,
    B = autre société, C = entreprise individuelle."""
    score = row.get("score_ia")
    if score is not None:
        if score >= AI_SCORE_A:
            return "A"
        if score >= AI_SCORE_B:
            return "B"
        return "C"
    if row.get("type") == "Société":
        forme = norm(row.get("forme_juridique", ""))
        is_sci = ("civile immobiliere" in forme) or (forme == "societe civile")
        if row.get("activite") and not is_sci and (row.get("capital") or 0) > 0:
            return "A"
        return "B"
    return "C"


def sort_rows(rows: list[dict]) -> None:
    """Trie sur place : priorité A > B > C, puis score IA (ou capital) décroissant."""
    rows.sort(key=lambda r: ({"A": 0, "B": 1, "C": 2}[r["priorite"]],
                             -(r["score_ia"] if r.get("score_ia") is not None else -1),
                             -(r["capital"] or 0)))


# ---------------------------------------------------------------------------
# Sorties
# ---------------------------------------------------------------------------
CSV_COLS = ["priorite", "score_ia", "nom", "type", "forme_juridique", "categorie", "secteur",
            "resume_ia", "activite", "accroche_ia", "dirigeants", "capital", "rue", "code_postal",
            "ville", "date_immatriculation", "date_debut_activite", "date_parution", "siren",
            "site_web", "page_sociale", "email_public", "telephone_public", "web_confiance", "url_bodacc"]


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
    ap.add_argument("--no-ai", action="store_true", help="Désactive l'enrichissement IA (mots-clés uniquement).")
    ap.add_argument("--ai-limit", type=int, default=None, help="N'enrichit par IA que les N premières entreprises (test).")
    ap.add_argument("--force-ai", action="store_true", help="Ignore le cache IA et réinterroge OpenRouter.")
    ap.add_argument("--ai-workers", type=int, default=8, help="Requêtes IA en parallèle (défaut : 8).")
    ap.add_argument("--model", default="", help="Modèle OpenRouter (défaut : OPENROUTER_MODEL ou " + DEFAULT_AI_MODEL + ").")
    ap.add_argument("--no-web", action="store_true", help="Désactive la recherche web du site officiel (plugin web OpenRouter → Exa).")
    ap.add_argument("--web-limit", type=int, default=None, help="Ne recherche le site web que pour les N premières entreprises (test).")
    ap.add_argument("--force-web", action="store_true", help="Ignore le cache web et relance les recherches.")
    ap.add_argument("--web-workers", type=int, default=6, help="Recherches web en parallèle (défaut : 6).")
    args = ap.parse_args()

    load_env()
    dept = args.dept
    end_s = args.end or latest_publication(dept)
    end = dt.date.fromisoformat(end_s)
    start = end - dt.timedelta(days=args.days - 1)

    where = (f'numerodepartement="{dept}" and familleavis="creation" '
             f'and dateparution >= date\'{start.isoformat()}\' and dateparution <= date\'{end.isoformat()}\'')
    total, recs = api_fetch(where)
    rows = [build_row(r) for r in recs]

    # ---- Enrichissement IA (OpenRouter) -----------------------------------
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    model = args.model or os.environ.get("OPENROUTER_MODEL", "").strip() or DEFAULT_AI_MODEL
    ai_enabled = bool(api_key) and not args.no_ai
    ai_new, ai_cached, ai_cost = 0, 0, 0.0
    if args.no_ai:
        print("  IA : désactivée (--no-ai) → classification par mots-clés.")
    elif not api_key:
        print("  ⚠️  IA : OPENROUTER_API_KEY absente (.env ou variable d'environnement) → mots-clés uniquement.")
    else:
        try:
            ai_new, ai_cached, ai_cost = ai_enrich_rows(
                rows, api_key=api_key, model=model, workers=args.ai_workers,
                limit=args.ai_limit, force=args.force_ai,
            )
        except Exception as e:
            print(f"  ⚠️  IA interrompue : {e}")
        for r in rows:
            r["priorite"] = compute_priorite(r)
        n_ai = sum(1 for r in rows if r.get("score_ia") is not None)
        print(f"  IA : {n_ai}/{len(rows)} entreprises enrichies ({ai_new} nouvelles, {ai_cached} en cache, coût {ai_cost:.4f} $)")

    # ---- Recherche web du site officiel (plugin web OpenRouter → Exa) -------
    web_enabled = bool(api_key) and not args.no_web
    web_new = web_cached = web_fail = 0
    web_cost = 0.0
    if args.no_web:
        print("  Web : désactivée (--no-web).")
    elif not api_key:
        pass  # déjà signalé plus haut
    else:
        try:
            web_new, web_cached, web_fail, web_cost = web_enrich_rows(
                rows, api_key=api_key, model=model, workers=args.web_workers,
                limit=args.web_limit, force=args.force_web,
            )
        except Exception as e:
            print(f"  ⚠️  Web interrompu : {e}")
        n_targets = sum(1 for r in rows if is_web_target(r))
        n_site = sum(1 for r in rows if r.get("site_web"))
        n_social = sum(1 for r in rows if r.get("page_sociale"))
        n_mail = sum(1 for r in rows if r.get("email_public"))
        n_tel = sum(1 for r in rows if r.get("telephone_public"))
        print(f"  Web : {n_targets} ciblées → {n_site} site(s) officiel(s), {n_social} page(s) sociale(s), {n_mail} email(s), {n_tel} téléphone(s) "
              f"({web_new} recherches, {web_cached} en cache, {web_fail} échecs, coût {web_cost:.4f} $)")

    sort_rows(rows)

    iso = end.isocalendar()
    edition = iso[1]
    annee = iso[0]

    societes = [r for r in rows if r["type"] == "Société"]
    societes_actives = [r for r in societes if r["categorie"] == "Société avec activité"]
    independants = [r for r in rows if r["type"] == "Indépendant"]
    date_parutions = sorted({r["date_parution"] for r in rows if r["date_parution"]})
    scores = [r["score_ia"] for r in rows if r.get("score_ia") is not None]

    # Stats secteurs (sociétés avec activité en priorité, sinon tout)
    from collections import Counter
    sec_counter = Counter(r["secteur"] for r in (societes_actives or rows) if r["secteur"] != "Autre")
    top_secteurs = [{"secteur": s, "n": n} for s, n in sec_counter.most_common(6)]

    # Échantillon : 30 lignes = 20 prioritaires + 10 indépendants (ou bas de classement)
    sample_a = [r for r in rows if r["priorite"] == "A"][:20]
    sample_c = [r for r in rows if r["priorite"] == "C" and r.get("type") == "Indépendant"][:10]
    if len(sample_c) < 10:
        sample_c += [r for r in rows if r["priorite"] == "C" and r not in sample_c][: 10 - len(sample_c)]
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

    # Données pour la landing page (échantillon d'affichage : 9 sociétés prioritaires, secteurs variés)
    display_pool = [r for r in rows if r["priorite"] == "A"][:24]
    seen: set[str] = set()
    display_rows = []
    for r in display_pool:
        if r["secteur"] not in seen:
            display_rows.append(r); seen.add(r["secteur"])
        if len(display_rows) >= 9:
            break
    for r in display_pool:
        if len(display_rows) >= 9:
            break
        if r not in display_rows:
            display_rows.append(r)

    def public_row(r: dict) -> dict:
        return {
            "nom": r["nom"], "type": r["type"], "forme": r["forme_juridique"], "secteur": r["secteur"],
            "activite": r["activite"], "resume": r.get("resume_ia", ""), "accroche": r.get("accroche_ia", ""),
            "score": r.get("score_ia"), "dirigeants": r["dirigeants"], "capital": r["capital"],
            "ville": r["ville"], "cp": r["code_postal"], "rue": r["rue"],
            "date_immat": r["date_immatriculation"], "date_parution": r["date_parution"],
            "priorite": r["priorite"], "url": r["url_bodacc"], "siren": r["siren"],
            "site": r.get("site_web", ""), "social": r.get("page_sociale", ""),
            "email": r.get("email_public", ""), "phone": r.get("telephone_public", ""),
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
        "ai": {
            "enabled": ai_enabled,
            "model": model if ai_enabled else "",
            "enriched": len(scores),
            "total": len(rows),
            "scoreMoyen": round(sum(scores) / len(scores), 1) if scores else None,
            "costUsd": round(ai_cost, 4),
        },
        "web": {
            "enabled": web_enabled,
            "targets": sum(1 for r in rows if is_web_target(r)),
            "withSite": sum(1 for r in rows if r.get("site_web")),
            "withSocial": sum(1 for r in rows if r.get("page_sociale")),
            "withEmail": sum(1 for r in rows if r.get("email_public")),
            "withPhone": sum(1 for r in rows if r.get("telephone_public")),
            "costUsd": round(web_cost, 4),
        },
        "stats": {
            "total": len(rows),
            "societes": len(societes),
            "societesActives": len(societes_actives),
            "independants": len(independants),
            "prioriteA": sum(1 for r in rows if r["priorite"] == "A"),
            "prioriteB": sum(1 for r in rows if r["priorite"] == "B"),
            "prioriteC": sum(1 for r in rows if r["priorite"] == "C"),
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
    print(f"  priorités: A={payload['stats']['prioriteA']} B={payload['stats']['prioriteB']} C={payload['stats']['prioriteC']} | jours de parution: {len(date_parutions)}")
    print(f"  top secteurs: {top_secteurs}")
    print(f"  pack complet  : {pack_csv} ({len(rows)} lignes)")
    print(f"  échantillon   : {site_data / f'echantillon_boitefraiche_{dept}.csv'} ({len(sample)} lignes)")
    print(f"  données page  : {site_data / f'pack{dept}.js'}")

    # Aperçu de l'échantillon
    print("\nÉchantillon affiché :")
    for r in payload["display"]:
        cap = f"{int(r['capital']):,}".replace(",", " ") + " €" if r["capital"] else "—"
        sc = f"score {r['score']}" if r.get("score") is not None else "score —"
        print(f"  [{r['priorite']} · {sc}] {r['nom']} | {r['secteur']} | {r['ville']} | {cap} | {r['date_immat']}")
        if r.get("resume"):
            print(f"      résumé  : {r['resume']}")
            print(f"      accroche: {r['accroche']}")


if __name__ == "__main__":
    main()
