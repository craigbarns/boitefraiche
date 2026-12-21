#!/usr/bin/env python3
"""
Boîte Fraîche — Prospection : génère les livrables finaux à partir de cabinets_enriched.json
  - cabinets_13.csv  (UTF-8 BOM, import Excel/Google Sheets)
  - cabinets_13.xlsx (classeur suivi : Cabinets + Tableau de bord + Messages)
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parent

HEADERS = [
    ("priorite_contact", "Priorité", 16),
    ("rank", "Rang", 7),
    ("cabinet", "Cabinet", 40),
    ("type", "Type", 26),
    ("city", "Ville", 20),
    ("postal_code", "CP", 8),
    ("street", "Adresse", 36),
    ("phone", "Téléphone", 15),
    ("contact_1", "Contact 1 (expert-comptable)", 26),
    ("contact_2", "Contact 2", 24),
    ("all_experts", "Tous les experts", 42),
    ("nb_experts", "Nb experts", 9),
    ("site_web", "Site web", 40),
    ("email_public", "Email public", 32),
    ("linkedin_expert", "LinkedIn expert", 46),
    ("expert_linkedin_nom", "Expert sur LinkedIn", 24),
    ("linkedin_cabinet", "LinkedIn cabinet", 42),
    ("confiance", "Confiance web", 10),
    ("fit_score", "Score fit", 9),
    ("fiche_url", "Fiche Ordre (source)", 50),
    ("statut", "Statut", 18),
    ("date_contact", "Date 1er contact", 14),
    ("derniere_relance", "Dernière relance", 14),
    ("prochaine_relance", "Prochaine relance", 14),
    ("reponse", "Réponse", 22),
    ("notes", "Notes", 34),
]

STATUTS = ["À contacter", "Contact envoyé", "Relance J+3", "Relance J+7", "Réponse reçue", "RDV obtenu", "Client", "Pas intéressé"]


ANNUAIRE_BASE = "https://annuaire.experts-comptables.org"


def full_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        return ""
    if u.startswith("/"):
        return ANNUAIRE_BASE + u
    if u.startswith("//"):
        return "https:" + u
    if not u.startswith(("http://", "https://")):
        return "https://" + u
    return u


def priority_of(r: dict) -> str:
    if r.get("linkedin_expert") or r.get("linkedin_cabinet"):
        return "P1 — LinkedIn"
    if r.get("site_web") or r.get("email_public"):
        return "P2 — Email / site"
    return "P3 — Téléphone"


def build_rows() -> list[dict]:
    cabs = json.loads((ROOT / "cabinets_enriched.json").read_text(encoding="utf-8"))
    rows = []
    for r in cabs:
        rows.append({
            "priorite_contact": priority_of(r),
            "rank": r["rank"],
            "cabinet": r["cabinet"],
            "type": r.get("type", ""),
            "city": r.get("city", ""),
            "postal_code": r.get("postal_code", ""),
            "street": r.get("street", ""),
            "phone": r.get("phone", ""),
            "contact_1": r.get("contact_1", ""),
            "contact_2": r.get("contact_2", ""),
            "all_experts": r.get("all_experts", ""),
            "nb_experts": r.get("nb_experts", ""),
            "site_web": full_url(r.get("site_web", "")),
            "email_public": r.get("email_public", ""),
            "linkedin_expert": full_url(r.get("linkedin_expert", "")),
            "expert_linkedin_nom": r.get("expert_linkedin_nom", ""),
            "linkedin_cabinet": full_url(r.get("linkedin_cabinet", "")),
            "confiance": r.get("confiance", ""),
            "fit_score": r.get("fit_score", ""),
            "fiche_url": full_url(r.get("fiche_url", "")),
            "statut": "À contacter",
            "date_contact": "",
            "derniere_relance": "",
            "prochaine_relance": "",
            "reponse": "",
            "notes": "",
        })
    # tri : priorité puis rang d'origine, puis renumérotation 1..N dans l'ordre d'affichage
    order = {"P1 — LinkedIn": 0, "P2 — Email / site": 1, "P3 — Téléphone": 2}
    rows.sort(key=lambda x: (order[x["priorite_contact"]], x["rank"]))
    for i, r in enumerate(rows, start=1):
        r["rank"] = i
    return rows


def write_csv(rows: list[dict]) -> None:
    path = ROOT / "cabinets_13.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=[h[0] for h in HEADERS])
        w.writeheader()
        w.writerows(rows)
    print("CSV:", path, len(rows), "lignes")


def write_xlsx(rows: list[dict]) -> None:
    INK = "0E1A3A"
    ROYAL = "2340C7"
    PAPER = "F4F1E8"
    YELLOW = "FFD43B"
    thin = Side(style="thin", color="D9D6CC")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    wb = Workbook()
    ws = wb.active
    ws.title = "Cabinets"

    # --- En-têtes ---
    for ci, (key, label, width) in enumerate(HEADERS, start=1):
        c = ws.cell(row=1, column=ci, value=label)
        c.font = Font(name="Arial", bold=True, color="FFFFFF", size=10)
        c.fill = PatternFill("solid", fgColor=INK)
        c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c.border = border
        ws.column_dimensions[get_column_letter(ci)].width = width
    ws.row_dimensions[1].height = 32

    # --- Données ---
    link_cols = {"site_web", "linkedin_expert", "linkedin_cabinet", "fiche_url"}
    tracking_cols = {"statut", "date_contact", "derniere_relance", "prochaine_relance", "reponse", "notes"}
    key_to_idx = {key: i + 1 for i, (key, _, _) in enumerate(HEADERS)}
    for ri, row in enumerate(rows, start=2):
        for ci, (key, _, _) in enumerate(HEADERS, start=1):
            val = row.get(key, "")
            c = ws.cell(row=ri, column=ci, value=val)
            c.font = Font(name="Arial", size=10, color=INK)
            c.border = border
            c.alignment = Alignment(vertical="center", wrap_text=key in ("cabinet", "all_experts", "street"))
            if ri % 2 == 0:
                c.fill = PatternFill("solid", fgColor="FBFAF5")
            if key in link_cols and val:
                c.hyperlink = val
                c.font = Font(name="Arial", size=10, color=ROYAL, underline="single")
            if key == "priorite_contact":
                if val.startswith("P1"):
                    c.fill = PatternFill("solid", fgColor="DDE4FF")
                elif val.startswith("P2"):
                    c.fill = PatternFill("solid", fgColor="FFF1BF")
                else:
                    c.fill = PatternFill("solid", fgColor="ECE9E0")
                c.font = Font(name="Arial", size=10, bold=True, color=INK)
            if key == "statut":
                c.fill = PatternFill("solid", fgColor=PAPER)
                c.font = Font(name="Arial", size=10, bold=True, color=INK)
            if key in tracking_cols and key != "statut":
                c.fill = PatternFill("solid", fgColor="FFFDF6")

    last = len(rows) + 1
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{last}"

    # --- Validation statut ---
    dv = DataValidation(type="list", formula1='"' + ",".join(STATUTS) + '"', allow_blank=False, showDropDown=False)
    dv.error = "Choisissez un statut dans la liste."
    dv.errorTitle = "Statut invalide"
    dv.prompt = "Sélectionnez le statut de la relation."
    dv.promptTitle = "Suivi"
    ws.add_data_validation(dv)
    statut_col = get_column_letter(key_to_idx["statut"])
    dv.add(f"{statut_col}2:{statut_col}{last}")

    # --- Mise en forme conditionnelle sur le statut ---
    rng = f"{statut_col}2:{statut_col}{last}"
    green = PatternFill("solid", fgColor="C8E6C9")
    lime = PatternFill("solid", fgColor="E2F0CB")
    blue = PatternFill("solid", fgColor="D6E4FF")
    grey = PatternFill("solid", fgColor="E0E0E0")
    yellow = PatternFill("solid", fgColor="FFE58A")
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Client"'], fill=green, font=Font(bold=True, color="1B5E20")))
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"RDV obtenu"'], fill=lime, font=Font(bold=True, color="33691E")))
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Réponse reçue"'], fill=blue))
    ws.conditional_formatting.add(rng, FormulaRule(formula=[f'OR({statut_col}2="Contact envoyé",{statut_col}2="Relance J+3",{statut_col}2="Relance J+7")'], fill=yellow))
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Pas intéressé"'], fill=grey, font=Font(color="666666")))

    # =====================================================================
    # Tableau de bord
    # =====================================================================
    dash = wb.create_sheet("Tableau de bord")
    dash.sheet_view.showGridLines = False
    dash.column_dimensions["A"].width = 3
    dash.column_dimensions["B"].width = 34
    dash.column_dimensions["C"].width = 14
    dash.column_dimensions["D"].width = 14
    dash.column_dimensions["E"].width = 3
    dash.column_dimensions["F"].width = 34
    dash.column_dimensions["G"].width = 14

    def title(cell, text, size=16):
        dash[cell] = text
        dash[cell].font = Font(name="Arial", bold=True, size=size, color=INK)

    def section(cell, text):
        dash[cell] = text
        dash[cell].font = Font(name="Arial", bold=True, size=10, color="FFFFFF")
        r = dash[cell].row
        for col in ("B", "C", "D"):
            dash[f"{col}{r}"].fill = PatternFill("solid", fgColor=INK)

    title("B2", "Boîte Fraîche — Prospection cabinets d'expertise comptable (13)", 16)
    dash["B3"] = "100 cabinets · Bouches-du-Rhône · annuaire officiel de l'Ordre + recherche web (Exa/OpenRouter)"
    dash["B3"].font = Font(name="Arial", size=9, italic=True, color="555555")

    section("B5", "Suivi commercial")
    dash["B6"] = "Statut"; dash["C6"] = "Nb"; dash["D6"] = "%"
    for c in ("B6", "C6", "D6"):
        dash[c].font = Font(name="Arial", bold=True, size=9, color="555555")
    for i, st in enumerate(STATUTS):
        r = 7 + i
        dash[f"B{r}"] = st
        dash[f"C{r}"] = f'=COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},B{r})'
        dash[f"D{r}"] = f"=IFERROR(C{r}/COUNTA(Cabinets!C2:C{last}),0)"
        dash[f"D{r}"].number_format = "0%"
    r0 = 7 + len(STATUTS)
    dash[f"B{r0}"] = "TOTAL"
    dash[f"C{r0}"] = f"=SUM(C7:C{r0 - 1})"
    dash[f"D{r0}"] = f"=SUM(D7:D{r0 - 1})"
    dash[f"D{r0}"].number_format = "0%"
    for c in ("B", "C", "D"):
        dash[f"{c}{r0}"].font = Font(name="Arial", bold=True, color=INK)
        dash[f"{c}{r0}"].border = Border(top=Side(style="thin", color=INK))

    # KPI simples
    kcol = 6  # colonne F/G
    section("F5", "Indicateurs")
    kpis = [
        ("Cabinets dans la liste", f"=COUNTA(Cabinets!C2:C{last})", "0"),
        ("Contactés (hors « À contacter »)", f'=COUNTA(Cabinets!C2:C{last})-COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"À contacter")', "0"),
        ("Réponses positives (RDV + clients)", f'=COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"RDV obtenu")+COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"Client")', "0"),
        ("Clients signés", f'=COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"Client")', "0"),
        ("Taux de réponse (réponse reçue ou +)", f'=IFERROR((COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"Réponse reçue")+COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"RDV obtenu")+COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"Client")+COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"Pas intéressé"))/MAX(1,COUNTA(Cabinets!C2:C{last})-COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"À contacter")),0)', "0%"),
        ("MRR signé (49 €/mois HT)", f'=COUNTIF(Cabinets!{statut_col}2:{statut_col}{last},"Client")*49', '0 "€"'),
    ]
    for i, (lab, formula, fmt) in enumerate(kpis):
        r = 7 + i
        dash[f"F{r}"] = lab
        dash[f"F{r}"].font = Font(name="Arial", size=10, color=INK)
        dash[f"G{r}"] = formula
        dash[f"G{r}"].number_format = fmt
        dash[f"G{r}"].font = Font(name="Arial", size=11, bold=True, color=ROYAL)
        dash[f"G{r}"].alignment = Alignment(horizontal="right")

    # Canaux disponibles
    section("B19", "Canaux de contact disponibles")
    dash["B20"] = "Canal"; dash["C20"] = "Nb"; dash["D20"] = "%"
    for c in ("B20", "C20", "D20"):
        dash[c].font = Font(name="Arial", bold=True, size=9, color="555555")
    chans = [
        ("Téléphone", key_to_idx["phone"]),
        ("Site web officiel", key_to_idx["site_web"]),
        ("Email public", key_to_idx["email_public"]),
        ("LinkedIn expert-comptable", key_to_idx["linkedin_expert"]),
        ("LinkedIn cabinet", key_to_idx["linkedin_cabinet"]),
    ]
    for i, (lab, idx) in enumerate(chans):
        r = 21 + i
        col = get_column_letter(idx)
        dash[f"B{r}"] = lab
        dash[f"C{r}"] = f"=COUNTA(Cabinets!{col}2:{col}{last})"
        dash[f"D{r}"] = f"=IFERROR(C{r}/COUNTA(Cabinets!C2:C{last}),0)"
        dash[f"D{r}"].number_format = "0%"

    # Canaux (suite colonne F)
    section("F19", "Priorités de contact")
    dash["F20"] = "Priorité"; dash["G20"] = "Nb"
    for c in ("F20", "G20"):
        dash[c].font = Font(name="Arial", bold=True, size=9, color="555555")
    pcol = get_column_letter(key_to_idx["priorite_contact"])
    for i, lab in enumerate(["P1 — LinkedIn", "P2 — Email / site", "P3 — Téléphone"]):
        r = 21 + i
        dash[f"F{r}"] = lab
        dash[f"G{r}"] = f'=COUNTIF(Cabinets!{pcol}2:{pcol}{last},F{r})'
        dash[f"G{r}"].alignment = Alignment(horizontal="right")

    # Répartition par ville
    section("B28", "Répartition par ville (top 8)")
    dash["B29"] = "Ville"; dash["C29"] = "Nb"
    for c in ("B29", "C29"):
        dash[c].font = Font(name="Arial", bold=True, size=9, color="555555")
    from collections import Counter
    top_cities = [c for c, _ in Counter(r["city"] for r in rows).most_common(8)]
    vcol = get_column_letter(key_to_idx["city"])
    for i, city in enumerate(top_cities):
        r = 30 + i
        dash[f"B{r}"] = city
        dash[f"C{r}"] = f'=COUNTIF(Cabinets!{vcol}2:{vcol}{last},B{r})'

    # Mise en forme des bordures légères
    for r in range(6, 30 + len(top_cities)):
        for col in ("B", "C", "D", "F", "G"):
            cell = dash[f"{col}{r}"]
            if cell.value is not None and cell.fill.fgColor.rgb not in ("FF000000", "00000000"):
                pass

    # =====================================================================
    # Messages
    # =====================================================================
    msg = wb.create_sheet("Messages")
    msg.sheet_view.showGridLines = False
    msg.column_dimensions["A"].width = 3
    msg.column_dimensions["B"].width = 30
    msg.column_dimensions["C"].width = 110
    msg["B2"] = "Scripts de prospection LinkedIn & email"
    msg["B2"].font = Font(name="Arial", bold=True, size=16, color=INK)
    msg["B3"] = "Remplacez {Prénom}, {Cabinet}, {Ville} et signez avec votre prénom. 20–25 messages LinkedIn par jour maximum."
    msg["B3"].font = Font(name="Arial", size=9, italic=True, color="555555")

    blocks = [
        ("ÉTAPE 1 — Invitation LinkedIn (≤ 300 caractères)",
         "Bonjour {Prénom}, je développe Boîte Fraîche : chaque lundi, la liste des entreprises qui viennent d'être immatriculées dans le 13 (dirigeant, activité, capital, accroche prête à dire). Puis-je vous envoyer l'échantillon gratuit de cette semaine pour avoir votre avis ?"),
        ("ÉTAPE 2 — Message après acceptation (J+0 ou J+1)",
         "Merci d'avoir accepté, {Prénom} !\n\nPour être concret : cette semaine, 316 entreprises ont été créées dans les Bouches-du-Rhône, dont 43 sociétés actives (BTP, restauration, santé, immobilier…). On les a lues, notées et résumées pour un cabinet comptable : dirigeant, activité en clair, capital, et une phrase d'accroche prête à dire au téléphone.\n\nJe vous envoie l'échantillon de 30 lignes (CSV) pour que vous jugiez ? Aucun engagement."),
        ("ÉTAPE 3 — Relance J+3",
         "Je me permets un petit rappel, {Prénom} : l'échantillon du 13 est prêt (30 lignes de cette semaine). Dites-moi simplement « oui » et je vous l'envoie ici ou par email.\n\nSi ce n'est pas le bon moment, aucun souci."),
        ("ÉTAPE 4 — Relance J+7 (dernière)",
         "Dernier message, {Prénom} : si les nouvelles immatriculations du 13 sont utiles à {Cabinet}, je peux vous envoyer gratuitement le pack de lundi prochain pour tester. Sinon, je ne vous relance plus.\n\nBonne semaine !"),
        ("VARIANTE EMAIL — Objet",
         "Les 43 sociétés créées cette semaine dans le 13 (échantillon pour {Cabinet})"),
        ("VARIANTE EMAIL — Corps",
         "Bonjour {Prénom},\n\nChaque lundi, Boîte Fraîche livre aux cabinets d'expertise comptable les entreprises qui viennent d'être immatriculées dans les Bouches-du-Rhône : dirigeant, activité résumée en clair, capital, adresse, score de priorité et accroche prête à dire au téléphone.\n\nCette semaine : 316 créations, dont 43 sociétés actives à contacter en priorité.\n\nJe vous envoie l'échantillon gratuit (30 lignes, CSV) ? Répondez simplement « oui ».\n\n{Signature}\nhttps://boitefraiche-production.up.railway.app\n\nSi vous ne souhaitez plus être contacté, répondez « STOP »."),
        ("TÉLÉPHONE (optionnel) — Accroche",
         "Bonjour, {Prénom} {NOM} ? Je suis {Votre prénom}, je lance Boîte Fraîche. Chaque lundi on envoie aux cabinets du 13 la liste des entreprises qui viennent d'être immatriculées : 316 cette semaine, dont 43 sociétés actives, avec le dirigeant, l'activité et une phrase pour les appeler. Est-ce que je peux vous envoyer l'échantillon par email pour que vous regardiez ?"),
    ]
    r = 5
    for step, text in blocks:
        msg[f"B{r}"] = step
        msg[f"B{r}"].font = Font(name="Arial", bold=True, size=10, color="FFFFFF")
        msg[f"B{r}"].fill = PatternFill("solid", fgColor=INK)
        msg[f"B{r}"].alignment = Alignment(vertical="top", wrap_text=True)
        msg[f"C{r}"] = text
        msg[f"C{r}"].font = Font(name="Arial", size=10, color=INK)
        msg[f"C{r}"].alignment = Alignment(vertical="top", wrap_text=True)
        msg.row_dimensions[r].height = max(30, 15 * (text.count("\n") + 1 + len(text) // 105))
        r += 1

    out = ROOT / "cabinets_13.xlsx"
    wb.save(out)
    print("XLSX:", out)


if __name__ == "__main__":
    rows = build_rows()
    write_csv(rows)
    write_xlsx(rows)
    from collections import Counter
    print("Priorités:", Counter(r["priorite_contact"] for r in rows))
