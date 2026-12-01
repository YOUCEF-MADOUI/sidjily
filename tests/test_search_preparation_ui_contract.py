from __future__ import annotations

import ast
from pathlib import Path
import unittest


APP_PATH = Path(__file__).parents[1] / "src" / "sidjily" / "ui" / "app.py"
APP_SOURCE = APP_PATH.read_text(encoding="utf-8")
APP_TREE = ast.parse(APP_SOURCE)


def class_source(class_name: str) -> tuple[ast.ClassDef, str]:
    node = next(
        item for item in APP_TREE.body
        if isinstance(item, ast.ClassDef) and item.name == class_name
    )
    return node, ast.get_source_segment(APP_SOURCE, node) or ""


def method_source(class_node: ast.ClassDef, method_name: str) -> tuple[ast.FunctionDef, str]:
    node = next(
        item for item in class_node.body
        if isinstance(item, ast.FunctionDef) and item.name == method_name
    )
    return node, ast.get_source_segment(APP_SOURCE, node) or ""


class SearchPreparationUiContractTests(unittest.TestCase):
    def test_preparation_dialog_has_no_session_or_submission_dependency(self) -> None:
        dialog_node, source = class_source("_NewSearchDialog")
        called_attributes = {
            node.func.attr
            for node in ast.walk(dialog_node)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        self.assertNotIn("session_manager", source)
        self.assertNotIn("execute_search", called_attributes)
        self.assertNotIn("prepare_autocomplete_test", called_attributes)
        self.assertNotIn("select_autocomplete_suggestion", called_attributes)
        self.assertIn("Aucune requête réseau ni soumission", source)
        self.assertIn("askyesno", source)
        self.assertIn("launch_confirmed = True", source)
        self.assertIn("Lancer cette recherche réelle maintenant ?", source)

    def test_real_search_button_requires_valid_preview_and_calls_confirmation_flow(self) -> None:
        dialog_node, _source = class_source("_NewSearchDialog")
        _init_node, init_source = method_source(dialog_node, "__init__")
        _launch_node, launch_source = method_source(dialog_node, "_launch_search")
        self.assertIn('text="Lancer la recherche"', init_source)
        self.assertIn('command=self._launch_search', init_source)
        self.assertIn('state="disabled"', init_source)
        self.assertIn("askyesno", launch_source)
        self.assertIn("if not confirmed", launch_source)
        self.assertLess(launch_source.index("if not confirmed"), launch_source.index("self.launch_confirmed = True"))
        self.assertIn("self.window.destroy()", launch_source)

    def test_main_window_launch_requires_explicit_confirmation(self) -> None:
        app_node, _source = class_source("SidjilyApp")
        _launch_node, launch_source = method_source(app_node, "_launch_inline_search")
        self.assertIn("askyesno", launch_source)
        self.assertIn("Lancer cette recherche réelle maintenant ?", launch_source)
        self.assertLess(launch_source.index("if not confirmed"), launch_source.index("_start_confirmed_controlled_search"))
        _start_node, start_source = method_source(app_node, "_start_confirmed_controlled_search")
        self.assertIn("confirmed=True", start_source)
        self.assertIn("on_pre_submit", start_source)
        self.assertIn("split_periods=True", start_source)
        _advanced_node, advanced_source = method_source(app_node, "_open_advanced_criteria")
        self.assertIn("_NewSearchDialog(self.root, launch_mode=True)", advanced_source)
        self.assertIn("dialog.launch_confirmed", advanced_source)

    def test_main_window_has_menus_and_no_developer_tools(self) -> None:
        app_node, _source = class_source("SidjilyApp")
        _ui_node, ui_source = method_source(app_node, "_build_ui")
        _menu_node, menu_source = method_source(app_node, "_build_menus")
        self.assertNotIn("Outils développeur", ui_source)
        for label in ('label="Fichier"', 'label="Édition"', 'label="Paramètres"',
                      'label="Afficher Chromium pendant les recherches"', 'label="Exporter en Excel…"'):
            self.assertIn(label, menu_source)
        for text in ('text="Personne morale"', 'text="Activité"', 'text="Commune / Wilaya"',
                     'text="Critères avancés…"', 'text="Lancer la recherche"'):
            self.assertIn(text.replace('text="Personne morale"', '"Personne morale"'), ui_source)
        self.assertIn("ttk.Progressbar", ui_source)


if __name__ == "__main__":
    unittest.main()
