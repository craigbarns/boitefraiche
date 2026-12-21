# Boîte Fraîche — boitefraiche.fr

Landing page de précommande pour un pack hebdomadaire de leads B2B français :
**les entreprises qui viennent d'être immatriculées dans les Bouches-du-Rhône (13), livrées chaque lundi matin aux experts-comptables.**

Les données de la page (chiffres, tableau, ticker, secteurs) sont **réelles** et générées depuis l'API open data du BODACC (édition n° 51, semaine du 14 au 20 décembre 2026), puis **enrichies par IA** (résumé d'activité, secteur corrigé, accroche d'appel, score de pertinence) :

- **316** créations d'entreprises publiées
- **121** sociétés immatriculées, dont **101** avec activité
- **43** sociétés prioritaires (score IA ≥ 78, à appeler en premier)
- **71** en priorité B (SCI, holdings, indépendants prometteurs) et **202** en priorité C
- **195** indépendants / micro-entrepreneurs
- **316/316** entreprises analysées par IA pour ~**0,02 $** (DeepSeek V4.1 Flash via OpenRouter)
- **Recherche web (Exa via OpenRouter, ~1,59 $)** sur 224 sociétés/marques : **9 sites web officiels**, **2 pages sociales**, **3 emails** et **5 téléphones** professionnels publics identifiés (les entreprises de la semaine sont très récentes, donc peu ont déjà un site)

## Structure

```
BOITEFRAICHE/
├── site/                                  ← dossier à déployer (statique)
│   ├── index.html
│   ├── favicon.svg
│   ├── assets/
│   │   ├── styles.css
│   │   ├── app.js
│   │   └── config.js                      ← ⚙️ à remplir avant mise en ligne
│   └── data/
│       ├── pack13.js                      (généré — données de la page)
│       ├── stats13.json                   (généré — mêmes données en JSON)
│       └── echantillon_boitefraiche_13.csv (généré — 30 lignes publiques)
├── packs/
│   └── pack_13_2026-W51.csv               ← pack complet (316 lignes, à livrer au client)
├── scripts/
│   └── generate_pack.py                   ← générateur hebdomadaire + enrichissement IA (stdlib Python)
├── prospection/                           ← liste de 100 cabinets du 13 + plan de prospection
│   ├── cabinets_13.xlsx                   (livrable : suivi, tableau de bord, scripts)
│   ├── cabinets_13.csv                    (livrable : import CRM)
│   ├── PLAN.md                            (séquence 14 jours, objectifs, argumentaire)
│   └── *.py                               (scraping annuaire Ordre + enrichissement web)
├── .env                                   ← 🔑 clés API (ignoré par git — jamais commité)
├── .env.example                           ← modèle de .env
├── Dockerfile                             ← image nginx pour Railway
├── nginx.conf.template
├── railway.json
└── README.md
```

> ⚠️ `packs/` n'est **pas** déployé ni versionné : c'est le fichier payant (et ses caches `packs/ai_cache.json` + `packs/web_cache.json`). Seul `site/` va en ligne.
> ⚠️ La clé OpenRouter reste dans `.env` en local : le site est statique et public, aucune clé ne doit être mise dans `site/`.

## 1. Voir la page maintenant

Un serveur local tourne déjà sur **http://localhost:8787** (sinon : `cd site && python3 -m http.server 8787`).

Sans JS ou hors ligne, la page fonctionne quand même (valeurs et 4 lignes en dur dans le HTML) ; avec JS, elle affiche les 9 lignes et les chiffres réels.

## 2. Brancher le paiement et les emails (5 minutes)

Tout se passe dans `site/assets/config.js` :

```js
window.BF_CONFIG = {
  paymentLink: "",         // Payment Link Stripe — Le pack du 13 (49 €/mois HT)
  formEndpoint: "",        // Formspree / Brevo / Tally — reçoit les emails
  contactEmail: "bonjour@boitefraiche.fr"
};
```

- **Stripe** : Dashboard → Produits → créez **un seul** abonnement mensuel 49 € HT (« Le pack du 13 ») puis « Créer un lien de paiement », et collez l'URL dans `paymentLink`. Offre à un seul plan, sans engagement.
  Tant que le champ est vide, les boutons « Précommander » ouvrent un formulaire de liste d'attente (email) — pratique pour tester avant même d'avoir Stripe.
- **Formspree** (ou Brevo/Tally) : créez un formulaire, collez l'endpoint dans `formEndpoint`. Les emails des deux formulaires (échantillon + précommande) y arrivent avec la source et le plan.
- **Email de contact** : remplacez `bonjour@boitefraiche.fr` (et créez l'adresse).

## 3. Régénérer le pack chaque semaine (avec IA)

Le script lit `.env` (ou les variables d'environnement) : `OPENROUTER_API_KEY` et `OPENROUTER_MODEL` (défaut : `deepseek/deepseek-v4.1-flash-1017`).

```bash
# dernière semaine publiée disponible pour le département 13 (avec IA)
python3 scripts/generate_pack.py --dept 13

# semaine précise
python3 scripts/generate_pack.py --dept 13 --end 2026-12-20 --days 7

# options utiles
python3 scripts/generate_pack.py --dept 13 --no-ai          # sans IA (mots-clés uniquement)
python3 scripts/generate_pack.py --dept 13 --ai-limit 10    # tester l'IA sur 10 entreprises
python3 scripts/generate_pack.py --dept 13 --force-ai       # ignorer le cache IA
python3 scripts/generate_pack.py --dept 13 --ai-workers 12  # parallélisme (défaut 8)
python3 scripts/generate_pack.py --dept 13 --model google/gemini-2.5-flash-lite

# recherche web du site officiel (activée par défaut avec la clé OpenRouter)
python3 scripts/generate_pack.py --dept 13 --no-web         # désactiver la recherche web
python3 scripts/generate_pack.py --dept 13 --web-limit 10   # tester sur 10 entreprises
python3 scripts/generate_pack.py --dept 13 --force-web      # ignorer le cache web
python3 scripts/generate_pack.py --dept 13 --web-workers 8  # recherches en parallèle (défaut 6)
```

Le script :

1. interroge l'API Opendatasoft du BODACC (`annonces-commerciales`), filtre `familleavis = "creation"` et le département ;
2. nettoie les enregistrements (personnes morales et physiques) ;
3. **enrichit chaque entreprise via OpenRouter** (8 requêtes en parallèle, 2 essais en cas de réponse invalide, cache dans `packs/ai_cache.json`) :
   - `secteur` : choix parmi 15 secteurs (activité principale), avec précisions (pharmacie → Santé, fitness → Événementiel & loisirs, etc.) ;
   - `resume_ia` : l'activité en une phrase claire (≤ 100 caractères) ;
   - `accroche_ia` : une phrase prête à être dite au téléphone par l'expert-comptable ;
   - `score_ia` : pertinence 0–100 pour un cabinet (les cabinets comptables concurrents sont plafonnés à 20) ;
4. **recherche web du site officiel** via le plugin `web` d'OpenRouter (moteur **Exa**, pas de clé Exa séparée) sur les **sociétés (121) et les indépendants avec nom commercial (103)** = 224 cibles, cache dans `packs/web_cache.json` :
   - `site_web` : site officiel (nom de domaine propre), vérifié accessible (HTTP 200–399), domaine contenant un mot significatif de la dénomination ;
   - `page_sociale` : page Instagram / Facebook / LinkedIn officielle (pas un post ni un profil personnel non concordant) ;
   - `email_public` + `telephone_public` : email/téléphone professionnels extraits de la page d'accueil du site officiel (emails `contact@`, `bonjour@`… ou du domaine ; faux numéros type `06 00 00 00 00` filtrés) ;
   - annuaires et registres exclus (Pappers, Societe.com, annonces légales, LinkedIn posts, etc.) ;
   - coût : **0,007 $ par recherche Exa** (+ tokens) → ~1,59 $ pour 224 cibles ;
5. calcule la **priorité** à partir du score IA (si IA indisponible : règles de repli) :
   - `A` = score ≥ 78 (vraies sociétés actives) → à appeler en premier
   - `B` = score 55–77 (SCI, holdings, indépendants prometteurs)
   - `C` = score < 55 (micro-entrepreneurs, entités sans activité)
6. écrit :
   - `packs/pack_<dept>_<annee>-W<semaine>.csv` : le pack complet à livrer (colonnes `priorite, score_ia, nom, …, secteur, resume_ia, activite, accroche_ia, …, site_web, page_sociale, email_public, telephone_public, web_confiance, url_bodacc`) ;
   - `site/data/echantillon_boitefraiche_<dept>.csv` : échantillon public de 30 lignes (20 prioritaires + 10 indépendants) ;
   - `site/data/pack<dept>.js` + `stats<dept>.json` : données de la landing page (résumés, accroches, scores, sites web, stats IA & web).

Coûts constatés (édition n° 51) : **~0,021 $ pour l'IA texte** (316 entreprises, 0 échec) + **~1,59 $ pour la recherche web** (224 cibles, 9 sites, 2 pages sociales, 3 emails, 5 téléphones). En cas d'échec définitif d'une ligne, elle retombe automatiquement sur la classification par mots-clés et reste sans site web.

Automatisation possible (cron du lundi 6h30) :

```cron
30 6 * * 1 cd /chemin/vers/BOITEFRAICHE && /usr/bin/python3 scripts/generate_pack.py --dept 13
```

(Il faudra ensuite soit redéployer, soit brancher un envoi d'email avec les CSV générés.)

## 4. Mettre en ligne (Railway)

Le site est statique et servi par nginx dans un conteneur (`Dockerfile` + `nginx.conf.template` + `railway.json` à la racine). nginx écoute sur `$PORT` (8080 par défaut).

- **Dépôt GitHub** : https://github.com/craigbarns/boitefraiche (branche `main`)
- **URL live** : https://boitefraiche-production.up.railway.app (projet Railway `boitefraiche`, service `boitefraiche`, région EU West)
- Le service Railway est **déjà connecté au repo GitHub** (branche `main`) : chaque `git push` redéploie automatiquement.

Commandes utiles (depuis ce dossier) :

```bash
railway status         # état du service
railway logs           # logs de déploiement
railway up             # déploiement manuel (build Docker)
railway domain         # URL publique (déjà générée)
```

> `packs/` est ignoré par git (`.gitignore`) : le pack complet payant reste en local, seul `site/` est copié dans l'image Docker.

Autres options possibles : Vercel (`cd site && vercel --prod`), Netlify Drop (glisser-déposer `site/`), GitHub Pages.

- Domaine à réserver : **boitefraiche.fr** (disponible au moment de la création — vérifier avant d'acheter ; alternatives libres : `nouvellesboites.fr`, `radarcomptable.fr`, `nouvellefournee.fr`). Une fois le domaine acheté : `railway domain boitefraiche.fr` puis ajouter les DNS indiqués chez le registrar.

## 5. Prospection : 100 cabinets du 13

Le dossier `prospection/` contient la liste de lancement commerciale, construite automatiquement :

1. `scrape_annuaire.py` — récupère **912 cabinets** du département 13 depuis l'annuaire officiel de l'Ordre des experts-comptables (nom, adresse, téléphone, experts-comptables du cabinet).
2. `select_cabinets.py` — sélectionne **100 cabinets** : grands réseaux exclus, un seul cabinet par marque, un seul expert par personne, quotas par ville (Marseille 48, Aix 24, reste du 13), téléphone fixe privilégié.
3. `enrich_cabinets.py` — recherche web (OpenRouter → Exa) du **site officiel**, de la **page LinkedIn du cabinet**, du **profil LinkedIn de l'expert-comptable** et de l'**email public** ; ~0,73 $ pour 100 cabinets.
4. `build_deliverables.py` — génère les livrables :
   - `cabinets_13.xlsx` : onglet **Cabinets** (26 colonnes, statuts, relances, liens cliquables, filtre, volets figés), **Tableau de bord** (KPI et formules automatiques), **Messages** (scripts LinkedIn/email/téléphone) ;
   - `cabinets_13.csv` : même liste pour import CRM.

Résultat de l'édition : **60 sites web**, **59 profils LinkedIn d'experts**, **44 pages LinkedIn cabinet**, **47 emails publics** — 85 cabinets avec au moins un canal direct. Voir `prospection/PLAN.md` pour la séquence de contact sur 14 jours.

Reproduire pour un autre département :

```bash
cd prospection
# adapter l'URL du département dans scrape_annuaire.py (Bouches-du-Rhône → autre)
python3 scrape_annuaire.py && python3 select_cabinets.py && python3 enrich_cabinets.py && python3 build_deliverables.py
```

## 6. Points légaux / données

- Source : BODACC, publié en open data par la DILA (licence Etalab) — https://www.data.gouv.fr/fr/datasets/bodacc/
- Les noms des dirigeants et adresses de siège sont des données publiées officiellement au BODACC.
- **IA** : les résumés, secteurs, accroches et scores sont générés par un modèle (`deepseek/deepseek-v4.1-flash-1017` via OpenRouter) à partir de la seule donnée BODACC ; aucune entreprise n'est inventée. La page l'indique en FAQ et sous le tableau.
- **Recherche web** : le site officiel et la page sociale sont trouvés via le plugin `web` d'OpenRouter (moteur Exa), sans clé Exa supplémentaire. Les emails/téléphones du pack sont uniquement ceux **publiés par l'entreprise sur son propre site officiel** (contacts professionnels). La page l'explique en FAQ.
- **Clés** : `OPENROUTER_API_KEY` reste dans `.env` (ignoré par git, chmod 600) ou dans les variables d'environnement de la machine qui lance le script. Ne jamais la mettre dans `site/`.
- La page mentionne la source, l'absence d'affiliation et le cadre RGPD (droit d'opposition, origine des données).

## 7. À faire ensuite (ordre suggéré)

1. Réserver `boitefraiche.fr` + créer `bonjour@boitefraiche.fr`.
2. Créer le Payment Link Stripe (49 €/mois HT — un seul plan) et le coller dans `config.js`.
3. Créer un formulaire Formspree et coller l'endpoint.
4. Mettre le lien live (https://boitefraiche-production.up.railway.app puis le domaine) dans une bio LinkedIn / un post / 200–300 € de Google Ads.
5. **Lancer la prospection** avec `prospection/cabinets_13.xlsx` : 20 invitations LinkedIn/jour (script dans l'onglet Messages), suivi des statuts et relances J+3 / J+7. Objectif : 5 clients payants en 14 jours.
6. Brancher l'envoi automatique du pack du lundi (email + CSV) une fois les 3–5 premiers clients arrivés.
6. Option vague 2 : enrichissement email/téléphone complet (FullEnrich, Prospeo, Hunter — ajouter la clé dans `.env`), puis ouverture des départements 83, 84, 06, 04, 30. La recherche de site web est déjà branchée via OpenRouter (Exa), sans clé Exa séparée.
