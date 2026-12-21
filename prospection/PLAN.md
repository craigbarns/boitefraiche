# Boîte Fraîche — Plan de prospection (Bouches-du-Rhône)

**Objectif : 5 cabinets clients payants (49 €/mois HT) en 14 jours, sans appel entrant, sans démo.**

Fichiers de travail :

| Fichier | Usage |
|---|---|
| `cabinets_13.xlsx` | Classeur de pilotage : onglet **Cabinets** (100 lignes, statuts, relances), **Tableau de bord** (KPI auto), **Messages** (scripts) |
| `cabinets_13.csv` | Même liste, pour import CRM / Google Sheets |
| `cabinets_selected.json` | Sélection brute avec scores de fit |
| `cabinets_enriched.json` | Sélection + site web, LinkedIn, email (issus de la recherche web) |

## Ce qu'on a en main

- **100 cabinets** d'expertise comptable du 13, tous **hors grands réseaux** (PwC, KPMG, Fiducial, In Extenso… exclus), **un seul cabinet par marque**, **un seul expert par personne** (179 experts uniques).
- **100 % téléphone fixe** ou siège, **100 % adresse postale complète**.
- **60 sites web officiels** vérifiés accessibles.
- **59 profils LinkedIn d'experts-comptables** identifiés (nom + prénom concordants avec la fiche Ordre) — canal n°1.
- **47 emails professionnels** (28 extraits du site officiel, 19 génériques confirmés).
- Répartition : **P1 LinkedIn 64** · P2 email/site 21 · P3 téléphone 15.
- Coût total de la recherche : **~0,73 $**.

## Séquence (14 jours ouvrés)

| Jour | Action | Volume | Outil |
|---|---|---|---|
| J1 | Créer/optimiser le profil LinkedIn perso : titre « Je livre chaque lundi les nouvelles entreprises du 13 aux cabinets comptables » + bannière + lien site | 1 h | LinkedIn |
| J1 | Envoyer les **20 premières invitations** P1 (script Étape 1) | 20 | XLSX colonne LinkedIn expert |
| J2 → J5 | **20 invitations/jour** jusqu'à 100, puis messages Étape 2 aux acceptations (dans les 24 h) | 20/j | LinkedIn |
| J3 | Envoyer l'**échantillon CSV** à tous ceux qui répondent (script Étape 2) | — | Email / DM |
| J6 | **Relance J+3** aux invitations acceptées sans réponse | tous | Étape 3 |
| J7 | **Email** aux 21 cabinets P2 qui n'ont pas de LinkedIn identifié (objet + corps dans l'onglet Messages) | 21 | Email |
| J8 | Appels aux 15 P3 (script téléphone) — 5/jour max | 15 | Téléphone |
| J9 | **Relance J+7** (dernier message) | tous | Étape 4 |
| J10-J12 | Envoyer le **pack gratuit du lundi** aux réponses positives + proposer l'abonnement 49 €/mois via Stripe | — | Stripe |
| J13-J14 | Bilan : taux de réponse, taux d'acceptation, RDV, clients. Décider : continuer / changer le message / changer de cible | — | Tableau de bord |

## Règles d'exécution

1. **20 à 25 invitations LinkedIn par jour maximum** (au-delà : restriction du compte).
2. **Jamais deux messages le même jour** à la même personne.
3. Toujours **personnaliser le prénom et la ville** ; jamais de copier-coller brut visible.
4. Mettre à jour le **statut** dans le classeur **le jour même** (les relances J+3 / J+7 en dépendent).
5. Un refus = statut « Pas intéressé », plus aucun message.
6. Le pack gratuit se **livre dans les 24 h** : c'est le moment où la confiance se gagne.
7. Ne jamais promettre des emails/téléphones pour toutes les entreprises : cette semaine, seuls 47 emails et 0 téléphone « pack » existent (les téléphones du classeur sont ceux du cabinet, pas des prospects).

## Objectifs réalistes (benchmark froid B2B France)

| Étape | Taux attendu | Sur 100 |
|---|---|---|
| Invitations LinkedIn acceptées | 25–35 % | 25–35 |
| Réponses après acceptation | 15–25 % | 4–9 |
| Réponses email | 5–10 % | 1–2 |
| Décrochés au téléphone | 8–15 % | 1–2 |
| **Conversations qualifiées** | — | **6–13** |
| **Clients payants (objectif)** | 20–30 % des conversations | **2–4** |

Si à J7 tu as **0 réponse** sur 100 invitations : le problème est le message ou la cible, pas le produit. Change l'accroche (parler « 43 sociétés cette semaine » plutôt que « leads ») avant de changer de cible.

## Argumentaire en une phrase

> « Chaque lundi, vous recevez les entreprises qui viennent d'être immatriculées dans le 13 — dirigeant, activité résumée, capital, score de priorité et une phrase pour les appeler. 316 cette semaine, dont 43 sociétés actives. 49 €/mois, sans engagement. »

## Prochaines étapes après les 5 premiers clients

1. Passer à **149 €/mois** pour les nouveaux clients (prix fondateur bloqué pour les 20 premiers).
2. Ouvrir **83, 84, 06, 30** avec le même pipeline (`scripts/generate_pack.py --dept 83`).
3. Automatiser l'envoi du pack du lundi (Resend/Brevo + cron GitHub Actions).
4. Ajouter l'enrichissement email/téléphone systématique (Hunter/Prospeo) quand la demande est prouvée.