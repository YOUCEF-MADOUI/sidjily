"""Construction du tableau exporté : colonnes des résultats puis champs des fiches lues."""

from __future__ import annotations

import csv
from typing import Any


def build_export_table(results: list[dict[str, Any]]) -> tuple[list[str], list[list[str]]]:
    if not results:
        return [], []
    base_columns = [str(column) for column in results[0].get("columns", [])]
    detail_labels: list[str] = []
    for result in results:
        detail = result.get("detail") or {}
        for label, _value in detail.get("fields", []):
            if label not in detail_labels:
                detail_labels.append(label)
    header = base_columns + [f"Fiche — {label}" for label in detail_labels]
    if any(result.get("detail_url") for result in results):
        header.append("Lien fiche")
    rows: list[list[str]] = []
    for result in results:
        values = [str(value) for value in result.get("values", [])]
        values = (values + [""] * len(base_columns))[:len(base_columns)]
        detail_values: dict[str, str] = {}
        for label, value in (result.get("detail") or {}).get("fields", []):
            # Un libellé répété sur une fiche est concaténé plutôt que perdu.
            detail_values[label] = f"{detail_values[label]} | {value}" if label in detail_values else value
        row = values + [detail_values.get(label, "") for label in detail_labels]
        if header and header[-1] == "Lien fiche":
            row.append(str(result.get("detail_url", "")))
        rows.append(row)
    return header, rows


def write_csv(path: str, results: list[dict[str, Any]]) -> int:
    header, rows = build_export_table(results)
    with open(path, "w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.writer(csv_file, delimiter=";")
        writer.writerow(header)
        writer.writerows(rows)
    return len(rows)


# --------------------------------------------------------------------------- export Excel ordonné
# (colonne exportée, libellés de fiche acceptés, colonnes du tableau de résultats acceptées).
# Une colonne n'apparaît que si au moins une ligne a une valeur (Nom/Prénom en personne physique,
# Raison sociale en personne morale…). Les libellés de fiche viennent du portail réel.
ORDERED_COLUMNS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("Nom commercial", ("Local commercial — Nom commercial", "Informations local commercial — Nom commercial"), ()),
    ("Raison sociale", ("Information Société — Raison Sociale / Nom commercial",), ("Raison Sociale / Nom commercial",)),
    ("Nom", ("Informations Commerçant — Nom",), ("Nom",)),
    ("Prénom", ("Informations Commerçant — Prénom",), ("Prénom",)),
    ("Commune / Wilaya", (
        "Siége Social — Commune/Wilaya d'inscription",
        "Informations local commercial — Commune / Wilaya d'inscription",
    ), ("Commune/Wilaya d'inscription", "Commune/Wilaya d'inscription :")),
    ("Téléphone", ("Siége Social — Télephone", "Siége Social — Téléphone", "Informations local commercial — Téléphone"), ()),
    ("Email", ("Siége Social — Email", "Informations local commercial — Email"), ()),
    ("Adresse", ("Siége Social — Adresse", "Informations local commercial — Adresse"), ()),
    ("Code postal", ("Siége Social — Code postal", "Informations local commercial — Code Postal"), ()),
    ("Forme juridique", ("Information Société — Forme Juridique",), ()),
    ("Régime juridique", ("Information Société — Régime Juridique",), ()),
    ("Capital", ("Information Société — Capital",), ()),
    ("Associés — Nom / Prénom", ("Associes Physiques — Nom /Prénom",), ()),
    ("Associés — Qualité", ("Associes Physiques — Qualité",), ()),
    ("Associés — Date de naissance", ("Associes Physiques — Date de Naiss",), ()),
    ("Associés — Lieu de naissance", ("Associes Physiques — Lieu Naiss",), ()),
    ("Associés — Nationalité", ("Associes Physiques — Nationalité",), ()),
    ("Associés — Téléphone", ("Associes Physiques — Télephone",), ()),
    ("Activités — Codes", ("Activité Exercée — Code Activité", "Activité Exercée — Code activité"), ()),
    ("Activités — Libellés", ("Activité Exercée — Activité", "Activité Exercée — Libelle Activité"), ()),
    ("NIF", ("Information Société — NIF", "Informations Commerçant — NIF"), ()),
    ("NIS", ("Information Société — NIS", "Informations Commerçant — NIS"), ()),
    ("N° d'inscription", ("Informations Inscription — Numéro d'inscription",), ("Numéro d'inscription",)),
    ("Date d'immatriculation", (
        "Informations Inscription — Date D'immatriculation", "Information Société — Date D'immatriculation",
    ), ()),
    ("État", (), ("Etat", "État")),
)
# Colonnes du tableau de résultats sans intérêt dans l'export (bouton du portail).
_DROPPED_RESULT_COLUMNS = {"details", "détail", "detail"}
COLORED_COLUMNS = {"Téléphone": "1F4E9A", "Email": "2E7D32"}


def build_ordered_table(results: list[dict[str, Any]]) -> tuple[list[str], list[list[str]]]:
    """Tableau d'export : colonnes principales dans l'ordre demandé, puis les autres champs lus."""
    if not results:
        return [], []
    consumed_labels = {label for _name, labels, _cols in ORDERED_COLUMNS for label in labels}
    consumed_columns = {column for _name, _labels, columns in ORDERED_COLUMNS for column in columns}
    records: list[dict[str, str]] = []
    extra_labels: list[str] = []
    for result in results:
        fields: dict[str, str] = {}
        for label, value in (result.get("detail") or {}).get("fields", []):
            fields[label] = f"{fields[label]} | {value}" if label in fields else str(value)
        columns = [str(column) for column in result.get("columns", [])]
        values = [str(value) for value in result.get("values", [])]
        table = {column: (values[index] if index < len(values) else "") for index, column in enumerate(columns)}
        record: dict[str, str] = {}
        for name, labels, result_columns in ORDERED_COLUMNS:
            value = next((fields[label] for label in labels if fields.get(label)), "")
            if not value:
                value = next((table[column] for column in result_columns if table.get(column)), "")
            record[name] = value
        for label, value in fields.items():
            if label in consumed_labels:
                continue
            record[label] = value
            if label not in extra_labels:
                extra_labels.append(label)
        for column, value in table.items():
            if column in consumed_columns or column.strip().casefold() in _DROPPED_RESULT_COLUMNS:
                continue
            record[column] = value
            if column not in extra_labels:
                extra_labels.append(column)
        records.append(record)
    header = [name for name, _labels, _cols in ORDERED_COLUMNS if any(record.get(name) for record in records)]
    header += [label for label in extra_labels if any(record.get(label) for record in records)]
    rows = [[record.get(name, "") for name in header] for record in records]
    return header, rows


def write_xlsx(path: str, results: list[dict[str, Any]], *, sheet_title: str = "Résultats") -> int:
    """Classeur Excel : en-tête figé et filtrable, Téléphone et Email en couleur."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    header, rows = build_ordered_table(results)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_title[:31] or "Résultats"
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    header_fill = PatternFill("solid", fgColor="B71C1C")
    for index, name in enumerate(header, start=1):
        cell = sheet.cell(row=1, column=index)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        color = COLORED_COLUMNS.get(name)
        if color:
            cell.fill = PatternFill("solid", fgColor=color)
            for row_index in range(2, len(rows) + 2):
                sheet.cell(row=row_index, column=index).font = Font(bold=True, color=color)
        width = max([len(name)] + [len(str(row[index - 1])) for row in rows[:500]])
        sheet.column_dimensions[get_column_letter(index)].width = min(max(12, width + 2), 60)
    sheet.freeze_panes = "A2"
    if header:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(header))}{len(rows) + 1}"
    sheet.row_dimensions[1].height = 32
    workbook.save(path)
    return len(rows)
