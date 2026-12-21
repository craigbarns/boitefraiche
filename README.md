# Boîte Fraîche — boitefraiche.fr

Landing page de précommande pour un pack hebdomadaire de leads B2B français :
**les entreprises qui viennent d'être immatriculées dans les Bouches-du-Rhône (13), livrées chaque lundi matin aux experts-comptables.**

Les données de la page (chiffres, tableau, ticker, secteurs) sont **réelles** et générées depuis l'API open data du BODACC (édition n° 51, semaine du 14 au 20 décembre 2026) :

- **316** créations d'entreprises publiées
- **121** sociétés immatriculées, dont **101** avec activité
- **57** sociétés prioritaires (triées pour un cabinet comptable)
- **195** indépendants / micro-entrepreneurs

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
│   └── generate_pack.py                   ← générateur hebdomadaire (stdlib Python)
├── Dockerfile                             ← image nginx pour Railway
├── nginx.conf.template
├── railway.json
└── README.md
```

> ⚠️ `packs/` n'est **pas** déployé : c'est le fichier payant. Seul `site/` va en ligne.

## 1. Voir la page maintenant

Un serveur local tourne déjà sur **http://localhost:8787** (sinon : `cd site && python3 -m http.server 8787`).

Sans JS ou hors ligne, la page fonctionne quand même (valeurs et 4 lignes en dur dans le HTML) ; avec JS, elle affiche les 9 lignes et les chiffres réels.

## 2. Brancher le paiement et les emails (5 minutes)

Tout se passe dans `site/assets/config.js` :

```js
window.BF_CONFIG = {
  paymentLinkSolo: "",     // Payment Link Stripe — Le pack du 13 (49 €/mois)
  paymentLinkCabinet: "",  // Payment Link Stripe — Cabinet PACA (99 €/mois)
  formEndpoint: "",        // Formspree / Brevo / Tally — reçoit les emails
  contactEmail: "bonjour@boitefraiche.fr"
};
```

- **Stripe** : Dashboard → Produits → créez un abonnement mensuel 49 € HT puis « Créer un lien de paiement », et collez l'URL dans `paymentLinkSolo` (idem 99 € pour `paymentLinkCabinet`).
  Tant que le champ est vide, les boutons « Précommander » ouvrent un formulaire de liste d'attente (email) — pratique pour tester avant même d'avoir Stripe.
- **Formspree** (ou Brevo/Tally) : créez un formulaire, collez l'endpoint dans `formEndpoint`. Les emails des deux formulaires (échantillon + précommande) y arrivent avec la source et le plan.
- **Email de contact** : remplacez `bonjour@boitefraiche.fr` (et créez l'adresse).

## 3. Régénérer le pack chaque semaine

```bash
# dernière semaine publiée disponible pour le département 13
python3 scripts/generate_pack.py --dept 13

# semaine précise
python3 scripts/generate_pack.py --dept 13 --end 2026-12-20 --days 7
```

Le script :

1. interroge l'API Opendatasoft du BODACC (`annonces-commerciales`), filtre `familleavis = "creation"` et le département ;
2. nettoie les enregistrements (personnes morales et physiques) ;
3. classe un **secteur** (heuristique mots-clés) et une **priorité** :
   - `A` = société avec activité, hors SCI pure, capital > 0 → à appeler en premier
   - `B` = autre société (SCI, société sans activité…)
   - `C` = entreprise individuelle / micro-entrepreneur
4. écrit :
   - `packs/pack_<dept>_<annee>-W<semaine>.csv` : le pack complet à livrer ;
   - `site/data/echantillon_boitefraiche_<dept>.csv` : échantillon public de 30 lignes ;
   - `site/data/pack<dept>.js` + `stats<dept>.json` : données de la landing page.

Automatisation possible (cron du lundi 6h30) :

```cron
30 6 * * 1 cd /chemin/vers/BOITEFRAICHE && /usr/bin/python3 scripts/generate_pack.py --dept 13
```

(Il faudra ensuite soit redéployer, soit brancher un envoi d'email avec les CSV générés.)

## 4. Mettre en ligne (Railway)

Le site est statique et servi par nginx dans un conteneur (`Dockerfile` + `nginx.conf.template` + `railway.json` à la racine). nginx écoute sur `$PORT` (8080 par défaut).

- **Dépôt GitHub** : https://github.com/craigbarns/boitefraiche (branche `main`)
- **Déploiement Railway** (depuis ce dossier) :

```bash
railway login          # si besoin
railway init --name boitefraiche   # première fois seulement
railway up             # build Docker + déploiement
railway domain         # génère l'URL publique *.up.railway.app
```

Pour brancher le déploiement continu : dans Railway, Service → Settings → Source → connecter le repo GitHub `craigbarns/boitefraiche` (branche `main`). Chaque `git push` redéploie alors automatiquement.

> `packs/` est ignoré par git (`.gitignore`) : le pack complet payant reste en local, seul `site/` est copié dans l'image Docker.

Autres options possibles : Vercel (`cd site && vercel --prod`), Netlify Drop (glisser-déposer `site/`), GitHub Pages.

- Domaine à réserver : **boitefraiche.fr** (disponible au moment de la création — vérifier avant d'acheter ; alternatives libres : `nouvellesboites.fr`, `radarcomptable.fr`, `nouvellefournee.fr`). Une fois le domaine acheté : `railway domain boitefraiche.fr` puis ajouter les DNS indiqués chez le registrar.

## 5. Points légaux / données

- Source : BODACC, publié en open data par la DILA (licence Etalab) — https://www.data.gouv.fr/fr/datasets/bodacc/
- Les noms des dirigeants et adresses de siège sont des données publiées officiellement au BODACC.
- Le pack ne contient **aucun email ni téléphone** : ne pas promettre l'inverse tant que l'enrichissement n'est pas branché.
- La page mentionne la source, l'absence d'affiliation et le cadre RGPD (droit d'opposition, origine des données).

## 6. À faire ensuite (ordre suggéré)

1. Réserver `boitefraiche.fr` + créer `bonjour@boitefraiche.fr`.
2. Créer les 2 Payment Links Stripe et les coller dans `config.js`.
3. Créer un formulaire Formspree et coller l'endpoint.
4. Déployer `site/` (Vercel/Netlify) et mettre le lien dans une bio LinkedIn / un post / 200–300 € de Google Ads.
5. Brancher l'envoi automatique du pack du lundi (email + CSV) une fois les 3–5 premiers précommandeurs arrivés.
6. Option vague 2 : enrichissement email/téléphone (FullEnrich, Prospeo, Hunter) et ouverture des départements 83, 84, 06, 04, 30.
