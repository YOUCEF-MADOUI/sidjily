from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sidjily.export import build_ordered_table, write_xlsx

MORALE = {
    "columns": ["Numéro d'inscription", "Raison Sociale / Nom commercial", "Commune/Wilaya d'inscription", "Etat", "Details"],
    "values": ["02B0462879", "EURL SIVPRO", "BORDJ BOU ARRERIDJ/BORDJ BOU ARRERIDJ", "Actif/Conforme", "Details"],
    "detail_url": "sidjilcom-fiche:get_detailpm:02B04628790034",
    "detail": {"fields": [
        ["Informations Inscription — Numéro d'inscription", "02B0462879"],
        ["Information Société — Raison Sociale / Nom commercial", "EURL SIVPRO"],
        ["Information Société — NIS", "000234051038066"],
        ["Information Société — NIF", "000234046287950"],
        ["Information Société — Forme Juridique", "EURL"],
        ["Information Société — Régime Juridique", "SECTEUR PRIVE"],
        ["Information Société — Capital", "20 000 000 DA"],
        ["Siége Social — Adresse", "LOCAL02 LOTS159"],
        ["Siége Social — Commune/Wilaya d'inscription", "BORDJ BOU ARRERIDJ/BORDJ BOU ARRERIDJ"],
        ["Siége Social — Email", "eurlsivpro@gmail.com"],
        ["Siége Social — Télephone", "0560055679"],
        ["Local commercial — Nom commercial", "SIVPRO"],
        ["Local commercial — Adresse", "LOCAL02 LOTS159"],
        ["Activité Exercée — Code Activité", "442101 | 442102"],
        ["Associes Physiques — Nom /Prénom", "BENTERKI HAMID"],
        ["Associes Physiques — Qualité", "GERANT"],
        ["Modifications — Motif de modification", "RENOUVELLEMENT"],
    ]},
}
UNREAD = {
    "columns": MORALE["columns"],
    "values": ["02B0462889", "SARL MEKHALFIA", "BORDJ BOU ARRERIDJ/BORDJ BOU ARRERIDJ", "Actif/Conforme", "Details"],
}
PHYSIQUE = {
    "columns": ["Numéro d'inscription", "Nom", "Prénom", "Commune/Wilaya d'inscription :", "Etat", "Détail"],
    "values": ["00A0536217", "BENMABROUKA", "DJAMEL", "BOUDJEBAA EL BORDJ/SIDI BEL ABBES", "Actif/Conforme", "Détail"],
    "detail": {"fields": [
        ["Informations Commerçant — Nom", "BENMABROUKA"],
        ["Informations Commerçant — Prénom", "DJAMEL"],
        ["Informations Commerçant — NIF", "16328010052013902800"],
        ["Informations local commercial — Adresse", "IMPASSE ROUTE NATIONAL N°97"],
        ["Informations local commercial — Téléphone", "0699550957"],
        ["Informations local commercial — Commune / Wilaya d'inscription", "BOUDJEBAA EL BORDJ/SIDI BEL ABBES"],
        ["Activité Exercée — Libelle Activité", "HAMMAM, SAUNA | DOUCHES"],
    ]},
}


class OrderedExportTests(unittest.TestCase):
    def test_main_columns_come_first_in_the_requested_order(self) -> None:
        header, rows = build_ordered_table([MORALE, UNREAD])
        self.assertEqual(header[:10], [
            "Nom commercial", "Raison sociale", "Commune / Wilaya", "Téléphone", "Email", "Adresse",
            "Forme juridique", "Régime juridique", "Capital", "Associés — Nom / Prénom",
        ])
        record = dict(zip(header, rows[0]))
        self.assertEqual(record["Téléphone"], "0560055679")
        self.assertEqual(record["NIF"], "000234046287950")
        self.assertEqual(record["Activités — Codes"], "442101 | 442102")
        # Les colonnes techniques et doublons disparaissent.
        for dropped in ("Details", "Lien fiche", "Raison Sociale / Nom commercial", "Numéro d'inscription"):
            self.assertNotIn(dropped, header)
        self.assertIn("Local commercial — Adresse", header)
        # Une ligne sans fiche lue garde les informations du tableau de résultats.
        unread = dict(zip(header, rows[1]))
        self.assertEqual(unread["Raison sociale"], "SARL MEKHALFIA")
        self.assertEqual(unread["N° d'inscription"], "02B0462889")
        self.assertEqual(unread["Téléphone"], "")

    def test_natural_persons_get_nom_prenom_and_no_empty_company_columns(self) -> None:
        header, rows = build_ordered_table([PHYSIQUE])
        self.assertEqual(header[:6], ["Nom", "Prénom", "Commune / Wilaya", "Téléphone", "Adresse", "Activités — Libellés"])
        self.assertNotIn("Raison sociale", header)
        self.assertNotIn("Détail", header)
        self.assertEqual(dict(zip(header, rows[0]))["NIF"], "16328010052013902800")

    def test_xlsx_has_colored_phone_and_email_and_frozen_header(self) -> None:
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "export.xlsx"
            self.assertEqual(write_xlsx(str(path), [MORALE, UNREAD]), 2)
            sheet = load_workbook(path).active
            header = [cell.value for cell in sheet[1]]
            phone = header.index("Téléphone") + 1
            email = header.index("Email") + 1
            self.assertEqual(sheet.cell(row=2, column=phone).value, "0560055679")
            self.assertNotEqual(sheet.cell(row=2, column=phone).font.color.rgb, sheet.cell(row=2, column=email).font.color.rgb)
            self.assertTrue(sheet.cell(row=2, column=phone).font.bold)
            self.assertEqual(sheet.freeze_panes, "A2")
            self.assertIsNotNone(sheet.auto_filter.ref)


if __name__ == "__main__":
    unittest.main()
