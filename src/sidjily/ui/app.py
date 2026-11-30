"""Interface Tkinter initiale : création et suivi local des recherches."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from sidjily.export import write_xlsx
from sidjily.models import Search, Status
from sidjily.sidjilcom.criteria import (
    SIDJILCOM_CONTROL_MAP,
    ComponentType,
    CriteriaValidationError,
    SearchCriteria,
    SearchMode,
    apply_observed_controls,
    criteria_from_mapping,
    criteria_to_mapping,
    format_criteria_preview,
)
from sidjily.sidjilcom.preparation import (
    ADVANCED_FIELDS,
    CONFIRMED_AUTOCOMPLETE_FIELDS,
    FIELD_LABELS,
    PRIMARY_FIELDS,
    count_filled_criteria,
    draft_summary_record,
    format_preparation_summary,
)
from sidjily.sidjilcom.search import (
    SearchExecutionError,
    SearchObservation,
    validate_first_controlled_search,
)
from sidjily.sidjilcom.session import SessionOperationError, SessionState, SidjilcomSessionManager
from sidjily.task_manager import InvalidTransition, TaskManager


STATUS_LABELS = {
    Status.PENDING: "En attente",
    Status.RUNNING: "En cours",
    Status.COMPLETED: "Terminée",
    Status.FAILED: "Échec",
    Status.RETRY: "À réessayer",
    Status.SUSPENDED: "Suspendue",
    Status.CANCELLED: "Annulée",
}

SESSION_LABELS = {
    SessionState.DISCONNECTED: ("🔴 Non connecté", "#b42318"),
    SessionState.CONNECTING: ("🟡 Connexion en cours", "#946200"),
    SessionState.WAITING_FOR_LOGIN: ("🟡 Connexion en attente", "#946200"),
    SessionState.CONNECTED: ("🟢 Connecté", "#027a48"),
    SessionState.SESSION_EXPIRED: ("🔴 Session expirée", "#b42318"),
    SessionState.ERROR: ("🔴 Erreur", "#b42318"),
    SessionState.DISCONNECTING: ("🟡 Fermeture en cours", "#946200"),
}

CONTROLLED_STEP_LABELS = {
    "prepared": "Préparée",
    "mode_selection": "Sélection du mode",
    "form_validation": "Validation du formulaire",
    "filling_criteria": "Saisie des critères",
    "submitting": "Soumission en cours — résultat potentiellement inconnu",
    "submitted": "Soumise — observation en cours",
    "observing_results": "Observation des résultats",
    "results_detected": "Résultats détectés",
    "no_results": "Aucun résultat",
    "result_unknown": "Résultat inconnu — ne pas relancer",
    "result_too_large": "Refusée par le portail : plus de 300 résultats — affinez (années)",
    "failed": "Échec avant soumission",
}

OBSERVED_CONTROLS_SETTING = "sidjilcom_observed_controls"
SHOW_BROWSER_SETTING = "show_browser"
AUTO_DETAILS_SETTING = "auto_read_details"
MAX_RESULT_PAGES = 50

class SidjilyApp:
    def __init__(
        self,
        root: tk.Tk,
        manager: TaskManager,
        session_manager: SidjilcomSessionManager | None = None,
    ):
        self.root = root
        self.manager = manager
        self.session_manager = session_manager or SidjilcomSessionManager()
        self._pending_session_operation: Any = None
        self._pending_search_operation: Any = None
        self._pending_search_id: str | None = None
        self._pending_result_diagnostic_id: str | None = None
        self._pending_preparation_requested = False
        self._pending_preparation_draft: Search | None = None
        self._pending_navigation_action = ""
        self._pending_pages_context: tuple[str, tuple[str, ...], int] | None = None
        self._pending_details_context: tuple[str, Any] | None = None
        self._closing = False
        try:
            apply_observed_controls(self.manager.load_setting(OBSERVED_CONTROLS_SETTING, {}))
        except Exception:
            pass
        self.root.title("SIDJILY — Gestion des recherches")
        self.root.geometry("980x760")
        self.root.minsize(760, 460)
        self.selected_search_id: str | None = None
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.form_name = tk.StringVar()
        self.form_mode = tk.StringVar(value="Personne morale")
        self.form_activite = tk.StringVar()
        self.form_wilaya = tk.StringVar()
        self.show_browser = tk.BooleanVar(value=bool(self.manager.load_setting(SHOW_BROWSER_SETTING, False)))
        self.auto_details = tk.BooleanVar(value=bool(self.manager.load_setting(AUTO_DETAILS_SETTING, True)))
        self.session_manager.set_browser_visible(bool(self.show_browser.get()))
        self._fiche_progress: tuple[str, int, int] | None = None
        self._progress_finished = False
        self._auto_capture_started = False
        self._build_ui()
        self.refresh()
        self._poll_session()

    def _build_ui(self) -> None:
        self._build_menus()
        container = ttk.Frame(self.root, padding=(18, 12, 18, 12))
        container.pack(fill="both", expand=True)

        # --- En-tête et connexion -------------------------------------------------------
        header = ttk.Frame(container)
        header.pack(fill="x")
        ttk.Label(header, text="SIDJILY", font=("Segoe UI", 20, "bold")).pack(side="left")
        session_buttons = ttk.Frame(header)
        session_buttons.pack(side="right")
        self.connect_button = ttk.Button(session_buttons, text="Se connecter", command=self._connect_sidjilcom)
        self.connect_button.pack(side="left")
        self.disconnect_button = ttk.Button(session_buttons, text="Déconnecter", command=self._disconnect_sidjilcom)
        self.disconnect_button.pack(side="left", padx=(6, 0))
        session_info = ttk.Frame(header)
        session_info.pack(side="right", padx=14)
        self.session_indicator = ttk.Label(session_info, text="🔴 Non connecté", font=("Segoe UI", 10, "bold"))
        self.session_indicator.pack(anchor="e")
        self.session_message = ttk.Label(session_info, text="Aucune session Sidjilcom ouverte.", foreground="#555555")
        self.session_message.pack(anchor="e")

        # --- Formulaire de recherche ----------------------------------------------------
        form = ttk.LabelFrame(container, text="Nouvelle recherche", padding=12)
        form.pack(fill="x", pady=(12, 8))
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)
        ttk.Label(form, text="Nom").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        self.name_entry = ttk.Entry(form, textvariable=self.form_name)
        self.name_entry.grid(row=0, column=1, sticky="ew", pady=4)
        modes = ttk.Frame(form)
        modes.grid(row=0, column=2, columnspan=2, sticky="w", padx=(18, 0))
        for label in ("Personne morale", "Personne physique"):
            ttk.Radiobutton(modes, text=label, value=label, variable=self.form_mode).pack(side="left", padx=(0, 14))
        ttk.Label(form, text="Activité").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(form, textvariable=self.form_activite).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Label(form, text="Commune / Wilaya").grid(row=1, column=2, sticky="w", padx=(18, 8), pady=4)
        ttk.Entry(form, textvariable=self.form_wilaya).grid(row=1, column=3, sticky="ew", pady=4)
        ttk.Label(
            form,
            text="Code ou libellé, comme sur le portail (ex. 442102, 34000). Conformité « Oui » et état « Actif » "
                 "sont cochés par défaut; les autres critères sont dans « Critères avancés ».",
            foreground="#555555", wraplength=820,
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(2, 6))
        actions = ttk.Frame(form)
        actions.grid(row=3, column=0, columnspan=4, sticky="ew")
        ttk.Button(actions, text="Critères avancés…", command=self._open_advanced_criteria).pack(side="left")
        self.launch_button = ttk.Button(actions, text="Lancer la recherche", command=self._launch_inline_search)
        self.launch_button.pack(side="right")

        # --- Avancement -------------------------------------------------------------------
        progress = ttk.Frame(container)
        progress.pack(fill="x", pady=(0, 8))
        self.progress_bar = ttk.Progressbar(progress, maximum=100, mode="determinate")
        self.progress_bar.pack(fill="x")
        progress_text = ttk.Frame(progress)
        progress_text.pack(fill="x")
        self.diagnostic_output = ttk.Label(progress_text, text="Prêt.", foreground="#333333")
        self.diagnostic_output.pack(side="left")
        self.progress_percent = ttk.Label(progress_text, text="", font=("Segoe UI", 9, "bold"))
        self.progress_percent.pack(side="right")

        # --- Recherches -------------------------------------------------------------------
        history_toolbar = ttk.Frame(container)
        history_toolbar.pack(fill="x", pady=(4, 4))
        ttk.Label(history_toolbar, text="Mes recherches", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.export_csv_button = ttk.Button(
            history_toolbar, text="Exporter Excel", command=self._export_csv, state="disabled"
        )
        self.export_csv_button.pack(side="right")
        self.results_button = ttk.Button(
            history_toolbar, text="Résultats et fiches", command=self._open_results_window, state="disabled"
        )
        self.results_button.pack(side="right", padx=7)

        columns = ("status", "rows", "created", "criteria")
        self.table = ttk.Treeview(container, columns=columns, show="tree headings", selectmode="browse", height=8)
        self.table.heading("#0", text="Recherche")
        self.table.heading("status", text="État")
        self.table.heading("rows", text="Lignes")
        self.table.heading("created", text="Créée le")
        self.table.heading("criteria", text="Critères")
        self.table.column("#0", width=210, minwidth=140)
        self.table.column("status", width=110, anchor="center")
        self.table.column("rows", width=70, anchor="center")
        self.table.column("created", width=130)
        self.table.column("criteria", width=330)
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self._on_select)

        self.details = ttk.Label(container, text="", wraplength=900, foreground="#333333")
        self.details.pack(anchor="w", pady=(8, 0))
        report_frame = ttk.LabelFrame(container, text="Rapport", padding=(6, 4))
        report_frame.pack(fill="x", pady=(6, 0))
        self.diagnostic_text = tk.Text(report_frame, height=6, wrap="word", state="disabled", font=("Consolas", 9))
        self.diagnostic_text.pack(side="left", fill="x", expand=True)
        report_scrollbar = ttk.Scrollbar(report_frame, orient="vertical", command=self.diagnostic_text.yview)
        report_scrollbar.pack(side="right", fill="y")
        self.diagnostic_text.configure(yscrollcommand=report_scrollbar.set)
        # État des listes du portail : tenu à jour mais non affiché (capture automatique à la connexion).
        self.catalog_status = ttk.Label(container, text=self._catalog_status_text())
        self.footer = ttk.Label(container, text="", foreground="#555555")
        self.footer.pack(anchor="w")

    def _build_menus(self) -> None:
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="Nouvelle recherche", command=self._reset_search_form)
        file_menu.add_command(label="Exporter en Excel…", command=self._export_csv)
        file_menu.add_separator()
        file_menu.add_command(label="Quitter", command=self._on_close)
        menubar.add_cascade(label="Fichier", menu=file_menu)
        edit_menu = tk.Menu(menubar, tearoff=False)
        edit_menu.add_command(label="Renommer la recherche…", command=self._rename_selected_search)
        edit_menu.add_command(label="Supprimer la recherche…", command=self._delete_selected_search)
        menubar.add_cascade(label="Édition", menu=edit_menu)
        settings_menu = tk.Menu(menubar, tearoff=False)
        settings_menu.add_checkbutton(
            label="Afficher Chromium pendant les recherches", variable=self.show_browser,
            command=self._on_show_browser_changed,
        )
        settings_menu.add_checkbutton(
            label="Lire automatiquement toutes les fiches après la recherche", variable=self.auto_details,
            command=lambda: self.manager.save_setting(AUTO_DETAILS_SETTING, bool(self.auto_details.get())),
        )
        menubar.add_cascade(label="Paramètres", menu=settings_menu)
        self.root.configure(menu=menubar)

    # --- Paramètres, menus ------------------------------------------------------------------
    def _on_show_browser_changed(self) -> None:
        visible = bool(self.show_browser.get())
        self.manager.save_setting(SHOW_BROWSER_SETTING, visible)
        self.session_manager.set_browser_visible(visible)

    def _reset_search_form(self) -> None:
        self.form_name.set("")
        self.form_activite.set("")
        self.form_wilaya.set("")
        self.form_mode.set("Personne morale")
        self.name_entry.focus_set()

    def _rename_selected_search(self) -> None:
        search = self._selected_search()
        if search is None:
            return
        from tkinter import simpledialog

        name = simpledialog.askstring("Renommer la recherche", "Nouveau nom :", initialvalue=search.name, parent=self.root)
        if not name:
            return
        try:
            self.manager.rename_search(search.id, name)
        except ValueError as exc:
            messagebox.showwarning("Renommer", str(exc), parent=self.root)
            return
        self.refresh()

    def _delete_selected_search(self) -> None:
        search = self._selected_search()
        if search is None:
            return
        count = self.manager.get_search_result_count(search.id)
        if not messagebox.askyesno(
            "Supprimer la recherche",
            f"Supprimer « {search.name} » et ses {count} ligne(s) de résultats et fiches lues ?\n\n"
            "Cette suppression est définitive.",
            parent=self.root,
        ):
            return
        try:
            self.manager.delete_search(search.id)
        except (InvalidTransition, KeyError) as exc:
            messagebox.showwarning("Supprimer", str(exc), parent=self.root)
            return
        self.selected_search_id = None
        self.refresh()

    # --- Lancement depuis la page principale ------------------------------------------------
    def _inline_payload(self) -> dict[str, Any]:
        mode = SearchMode.PERSONNE_PHYSIQUE if self.form_mode.get() == "Personne physique" else SearchMode.PERSONNE_MORALE
        payload: dict[str, Any] = {"mode": mode.value, "conformite_rc": "Oui", "etat_commercant": "Actif"}
        if self.form_activite.get().strip():
            payload["activite"] = self.form_activite.get().strip()
        if self.form_wilaya.get().strip():
            payload["commune_wilaya"] = self.form_wilaya.get().strip()
        return payload

    def _inline_name(self) -> str:
        parts = [self.form_activite.get().strip(), self.form_wilaya.get().strip()]
        default = " ".join(part for part in parts if part) or "Recherche"
        return self.form_name.get().strip() or f"{'PP' if self.form_mode.get() == 'Personne physique' else 'PM'} {default}"

    def _launch_inline_search(self) -> None:
        if self._pending_search_id is not None or (
            self._pending_search_operation is not None and not self._pending_search_operation.done()
        ):
            messagebox.showinfo("Recherche en cours", "Une recherche est déjà en cours.", parent=self.root)
            return
        try:
            criteria = criteria_from_mapping(self._inline_payload())
            validate_first_controlled_search(criteria)
            summary = format_criteria_preview(criteria)
        except (CriteriaValidationError, SearchExecutionError) as exc:
            messagebox.showwarning("Recherche impossible", str(exc), parent=self.root)
            return
        if self.session_manager.snapshot.state != SessionState.CONNECTED:
            messagebox.showinfo(
                "Connexion requise",
                "Cliquez d'abord sur « Se connecter » et connectez-vous à Sidjilcom dans la fenêtre Chromium.",
                parent=self.root,
            )
            return
        fiches = " puis lire toutes les fiches" if self.auto_details.get() else ""
        confirmed = messagebox.askyesno(
            "Lancer la recherche",
            f"{self._inline_name()}\n\n{summary}\n\n"
            f"SIDJILY va lancer cette recherche sur Sidjilcom, collecter toutes les pages{fiches}.\n\n"
            "Lancer cette recherche réelle maintenant ?",
            parent=self.root,
        )
        if not confirmed:
            return
        self._start_confirmed_controlled_search(self._inline_name(), criteria)

    def _open_advanced_criteria(self) -> None:
        """Formulaire complet (forme juridique, dates, conformité…) prérempli avec la page principale."""
        if self._pending_search_id is not None:
            messagebox.showinfo("Recherche en cours", "Une recherche est déjà en cours.", parent=self.root)
            return
        dialog = _NewSearchDialog(self.root, launch_mode=True)
        dialog.name.set(self._inline_name())
        dialog.mode.set(self.form_mode.get())
        self.root.update_idletasks()
        for key, variable in (("activite", self.form_activite), ("commune_wilaya", self.form_wilaya)):
            if key in dialog._variables:
                dialog._variables[key].set(variable.get().strip())
        self.root.wait_window(dialog.window)
        if dialog.result is not None and dialog.launch_confirmed:
            name, criteria = dialog.result
            self._start_confirmed_controlled_search(name, criteria, draft_id=dialog.draft_id)

    # --- Barre de progression ---------------------------------------------------------------
    def _update_progress(self) -> None:
        info = self.session_manager.progress
        auto = bool(self.auto_details.get())
        value: float | None = None
        label = ""
        if self._pending_search_id is not None:
            if info and info[0] == "period":
                label = f"Recherche découpée par périodes — {info[3]}"
            else:
                label = (info[3] if info and info[0] == "search" else "Recherche en cours sur Sidjilcom…")
            value = 5.0
        elif self._pending_pages_context is not None:
            current, total = (info[1], info[2]) if info and info[0] == "pages" else (0, 0)
            span = 25.0 if auto else 95.0
            value = 5.0 + (span * current / total if total else 0.0)
            label = f"Collecte des pages — page {current + 1}" + (f"/{total + 1}" if total else "")
        elif self._pending_details_context is not None and self._fiche_progress is not None:
            _search_id, done_before, total = self._fiche_progress
            current = info[1] if info and info[0] == "fiches" else 0
            done = min(total, done_before + current)
            value = 30.0 + 70.0 * done / total if total else 30.0
            label = f"Lecture des fiches — {done}/{total}"
        if value is None:
            if self._progress_finished:
                self.progress_bar.configure(value=100)
                self.progress_percent.configure(text="100 %")
            else:
                self.progress_bar.configure(value=0)
                self.progress_percent.configure(text="")
            return
        self._progress_finished = False
        self.progress_bar.configure(value=value)
        self.progress_percent.configure(text=f"{int(value)} %")
        self.diagnostic_output.configure(text=label)

    def refresh(self) -> None:
        for item in self.table.get_children():
            self.table.delete(item)
        searches = self.manager.list_searches()
        for search in searches:
            criteria = self._format_criteria(search.criteria)
            self.table.insert(
                "", "end", iid=search.id,
                text=search.name,
                values=(
                    STATUS_LABELS[search.status], self.manager.get_search_result_count(search.id),
                    search.created_at[:16].replace("T", " "), criteria,
                ),
            )
        if self.selected_search_id and self.selected_search_id in self.table.get_children():
            self.table.selection_set(self.selected_search_id)
            self._show_events(self.selected_search_id)
        else:
            self.selected_search_id = None
            self.details.configure(text="Sélectionnez une recherche pour afficher son journal.")
        self._refresh_result_buttons()

    def new_search(self) -> None:
        """Ouvre directement le formulaire local, sans navigation Sidjilcom."""
        self._open_preparation_dialog()

    def _begin_preparation(self, draft: Search | None = None) -> None:
        snapshot = self.session_manager.snapshot
        if self._pending_session_operation is not None and not self._pending_session_operation.done():
            messagebox.showinfo("Opération en cours", "Patientez pendant l'opération Sidjilcom en cours.", parent=self.root)
            return
        self._pending_preparation_draft = draft
        if snapshot.state == SessionState.CONNECTED and self.session_manager.is_running:
            self._open_enterprise_search()
            return
        self._pending_preparation_requested = True
        if not self.session_manager.is_running:
            self.session_manager.connect()
            self._refresh_session_status()
        messagebox.showinfo(
            "Vérification de la session",
            "SIDJILY ouvre ou vérifie son Chromium dédié. Connectez-vous manuellement dans cette fenêtre; "
            "une fois la session reconnue, SIDJILY ouvrira la recherche et affichera les critères. "
            "Aucune recherche ne sera envoyée.",
            parent=self.root,
        )

    def _open_preparation_dialog(self, draft: Search | None = None) -> None:
        try:
            dialog = _NewSearchDialog(self.root, initial_search=draft)
            self.root.wait_window(dialog.window)
            if dialog.result is None:
                return
            name, criteria = dialog.result
            if dialog.launch_confirmed:
                self._start_confirmed_controlled_search(name, criteria, draft_id=dialog.draft_id)
                return
            criteria_mapping = criteria_to_mapping(criteria)
            summary = draft_summary_record(criteria)
            if dialog.draft_id and self.manager.is_draft(dialog.draft_id):
                saved_search = self.manager.update_draft(dialog.draft_id, name, criteria_mapping, summary)
                saved_message = "Brouillon mis à jour localement. Aucun envoi à Sidjilcom n'a été effectué."
            elif dialog.draft_id and self.manager.is_prepared_controlled_search(dialog.draft_id):
                saved_search = self.manager.update_prepared_controlled_search(
                    dialog.draft_id, name, criteria_mapping, summary
                )
                saved_message = "Recherche préparée mise à jour localement. Aucune soumission n'a été effectuée."
            else:
                saved_search = self.manager.create_draft(name, criteria_mapping, summary)
                saved_message = "Brouillon enregistré localement. Aucune recherche n'a été envoyée à Sidjilcom."
            self.selected_search_id = saved_search.id
            self.refresh()
            self.footer.configure(text=saved_message)
        except Exception:
            messagebox.showerror(
                "Préparateur indisponible",
                "SIDJILY n'a pas pu ouvrir ou enregistrer le formulaire de préparation. "
                "Aucune recherche réelle n'a été envoyée.",
                parent=self.root,
            )

    def new_real_search(self) -> None:
        """Parcours réel de compatibilité; reste soumis au même dialogue de confirmation."""
        if self._pending_search_id is not None or (
            self._pending_search_operation is not None and not self._pending_search_operation.done()
        ):
            messagebox.showinfo("Recherche en cours", "Une recherche contrôlée est déjà en cours.", parent=self.root)
            return
        dialog = _NewSearchDialog(self.root, launch_mode=True)
        self.root.wait_window(dialog.window)
        if dialog.result is not None and dialog.launch_confirmed:
            name, criteria = dialog.result
            self._start_confirmed_controlled_search(name, criteria, draft_id=dialog.draft_id)

    def _start_confirmed_controlled_search(
        self, name: str, criteria: SearchCriteria, *, draft_id: str | None = None
    ) -> None:
        if self.session_manager.snapshot.state != SessionState.CONNECTED or not self.session_manager.is_running:
            messagebox.showinfo(
                "Session requise",
                "Connectez-vous manuellement dans Chromium SIDJILY et ouvrez « Trouver une entreprise ». "
                "La confirmation n'a pas déclenché de soumission.",
                parent=self.root,
            )
            return
        if self._pending_search_id is not None or (
            self._pending_search_operation is not None and not self._pending_search_operation.done()
        ):
            messagebox.showinfo("Recherche en cours", "Une recherche contrôlée est déjà en cours.", parent=self.root)
            return
        try:
            state = self.manager.controlled_submission_state()
            if state == "reserved":
                raise InvalidTransition("Une recherche contrôlée est déjà réservée et en cours.")
            validate_first_controlled_search(criteria)
            mapping = criteria_to_mapping(criteria)
            if draft_id and self.manager.is_draft(draft_id):
                search = self.manager.promote_draft_to_controlled_search(draft_id, name, mapping)
            elif draft_id and self.manager.is_prepared_controlled_search(draft_id):
                search = self.manager.update_prepared_controlled_search(draft_id, name, mapping)
            else:
                search = self.manager.create_controlled_search(name, mapping)
            self.manager.start_controlled_search(search.id)
            self.session_manager.clear_progress()
            self._progress_finished = False

            def on_step(step: Any, search_id: str = search.id) -> None:
                self.manager.update_controlled_search_step(search_id, step)
                value = str(getattr(step, "value", step))
                self.session_manager.report_progress("search", 0, 0, CONTROLLED_STEP_LABELS.get(value, value))

            future = self.session_manager.execute_search(
                criteria,
                confirmed=True,
                on_step=on_step,
                on_pre_submit=lambda diagnostic: self.manager.update_controlled_search_pre_submit_diagnostic(
                    search.id, diagnostic
                ),
                # « Trop Grand » (> 300) : découpage automatique par périodes d'inscription.
                split_periods=True,
            )
        except (ValueError, SessionOperationError, SearchExecutionError) as exc:
            messagebox.showerror("Recherche non lancée", str(exc), parent=self.root)
            return
        self.selected_search_id = search.id
        self._pending_search_id = search.id
        self._pending_search_operation = future
        self.footer.configure(
            text="Recherche contrôlée en cours. Un seul clic Rechercher est autorisé; les résultats seront collectés après soumission."
        )
        self.refresh()
        self._refresh_session_status()

    def resume_selected(self) -> None:
        selected = self._selected_search(required=False)
        draft = None
        if selected is not None and (
            self.manager.is_draft(selected.id)
            or self.manager.is_prepared_controlled_search(selected.id)
        ):
            draft = selected
        else:
            candidates = [
                *self.manager.list_drafts(limit=1),
                *self.manager.list_prepared_controlled_searches(limit=1),
            ]
            draft = max(candidates, key=lambda item: item.updated_at) if candidates else None
        if draft is None:
            messagebox.showinfo(
                "Aucune recherche préparée à continuer",
                "Sélectionnez un brouillon ou une recherche préparée, ou créez une nouvelle recherche préparatoire.",
                parent=self.root,
            )
            return
        self._open_preparation_dialog(draft)

    def pause_selected(self) -> None:
        search = self._selected_search()
        if search is None:
            return
        try:
            self.manager.pause_search(search.id)
        except InvalidTransition as exc:
            messagebox.showinfo("Suspension impossible", str(exc), parent=self.root)
            return
        self.refresh()

    def _selected_search(self, *, required: bool = True) -> Search | None:
        selected = self.table.selection()
        if not selected:
            if required:
                messagebox.showinfo("Aucune sélection", "Sélectionnez d'abord une recherche.", parent=self.root)
            return None
        return self.manager.get_search(selected[0])

    def _on_select(self, _event: Any) -> None:
        selected = self.table.selection()
        self.selected_search_id = selected[0] if selected else None
        if self.selected_search_id:
            self._show_events(self.selected_search_id)
        self._refresh_result_buttons()

    def _show_events(self, search_id: str) -> None:
        search = self.manager.get_search(search_id)
        results = self.manager.get_search_results(search_id)
        read = sum(1 for result in results if result.get("detail"))
        created = f"{search.created_at[8:10]}/{search.created_at[5:7]}/{search.created_at[:4]} {search.created_at[11:16]}"
        step = CONTROLLED_STEP_LABELS.get(search.step, "")
        parts = [STATUS_LABELS.get(search.status, str(search.status))]
        if step and step not in parts:
            parts.append(step)
        parts += [f"{len(results)} ligne(s)", f"{read} fiche(s) lue(s)", f"créée le {created}"]
        if search.last_error:
            parts.append(search.last_error)
        self.details.configure(text=" · ".join(parts))
    @staticmethod
    def _format_criteria(criteria: dict[str, Any]) -> str:
        """Résumé lisible : PM/PP, activité, lieu, puis les autres critères non implicites."""
        mode = criteria.get("mode")
        parts = ["PP" if mode == "PERSONNE_PHYSIQUE" else "PM" if mode == "PERSONNE_MORALE" else ""]
        parts += [str(criteria[key]) for key in ("activite", "commune_wilaya") if criteria.get(key)]
        defaults = {"conformite_rc": "Oui", "etat_commercant": "Actif"}
        for key, value in criteria.items():
            if not value or key in ("mode", "activite", "commune_wilaya") or defaults.get(key) == value:
                continue
            if isinstance(value, dict):
                value = " ".join(str(item) for item in value.values() if item)
            parts.append(f"{FIELD_LABELS.get(key, key)} : {value}")
        return " · ".join(part for part in parts if part) or "—"

    def _connect_sidjilcom(self) -> None:
        self.session_manager.connect()
        self._refresh_session_status()

    def _disconnect_sidjilcom(self) -> None:
        self._pending_preparation_requested = False
        self._pending_preparation_draft = None
        self.session_manager.disconnect()
        self._refresh_session_status()

    def _open_enterprise_search(self) -> None:
        if self.session_manager.snapshot.state != SessionState.CONNECTED or not self.session_manager.is_running:
            self._begin_preparation()
            return
        if self._pending_session_operation is not None and not self._pending_session_operation.done():
            return
        self._pending_navigation_action = "prepare"
        self._request_session_operation(
            self.session_manager.open_enterprise_search(),
            "Ouverture de la recherche Sidjilcom (aucune soumission)",
        )

    @staticmethod
    def _catalog_status_text() -> str:
        enabled = [
            mapping.label for mapping in SIDJILCOM_CONTROL_MAP.values()
            if mapping.component_type is ComponentType.SELECT and mapping.options
        ]
        if not enabled:
            return ("Listes déroulantes : non capturées. Ouvrez « Trouver une entreprise » puis "
                    "« Capturer les listes du portail » pour les activer.")
        return f"Listes déroulantes actives ({len(enabled)}) : " + ", ".join(sorted(set(enabled)))

    def _capture_search_controls(self) -> None:
        if self.session_manager.snapshot.state != SessionState.CONNECTED:
            messagebox.showinfo(
                "Session requise",
                "Connectez-vous dans Chromium SIDJILY et ouvrez « Trouver une entreprise » avant la capture. "
                "La capture lit seulement les listes du formulaire; aucune recherche n'est lancée.",
                parent=self.root,
            )
            return
        if self._pending_session_operation is not None and not self._pending_session_operation.done():
            return
        self._pending_navigation_action = "capture_controls"
        self._request_session_operation(
            self.session_manager.capture_search_controls(),
            "Capture des listes du formulaire (aucune recherche ne sera soumise)",
        )

    def _finish_controls_capture(self, future: Any) -> None:
        try:
            observed = future.result()
        except Exception as exc:
            message = str(exc) if isinstance(exc, (SessionOperationError, SearchExecutionError)) else ""
            self._notify("Capture impossible; ouvrez « Trouver une entreprise » puis réessayez. " + message)
            self._refresh_session_status()
            return
        updated = apply_observed_controls(observed)
        self.manager.save_setting(OBSERVED_CONTROLS_SETTING, observed)
        lines = ["CAPTURE DES LISTES DU FORMULAIRE SIDJILCOM", "Aucun critère saisi, aucune recherche soumise.", ""]
        for criterion in sorted(observed):
            info = observed[criterion]
            mapping = SIDJILCOM_CONTROL_MAP.get(criterion)
            label = mapping.label if mapping else criterion
            state = "activé" if criterion in updated else "inchangé"
            options = info.get("options") or []
            detail = f"{len(options)} option(s)" if info.get("tag") == "select" else f"{info.get('tag')}/{info.get('type')}"
            lines.append(f"- {label} : {detail} · {state}")
        self._set_diagnostic_report("\n".join(lines))
        self.catalog_status.configure(text=self._catalog_status_text())
        self._notify(f"Listes du portail chargées ({len(updated)} champ(s)). Vous pouvez lancer une recherche.")
        self._refresh_session_status()

    def _finish_page_collection(self, future: Any) -> None:
        context = self._pending_pages_context
        self._pending_pages_context = None
        if context is None:
            return
        search_id, columns, total = context
        pages_read = 1
        interrupted = False
        try:
            pages = future.result()
        except Exception:
            pages = []
            interrupted = True
        for offset, page in enumerate(pages, start=2):
            total += self.manager.store_search_results(
                search_id, columns, page.rows, page=offset, links=page.row_links,
            )
            pages_read = offset
        self.session_manager.clear_progress()
        if not self.auto_details.get():
            self._progress_finished = True
        suffix = " Pagination interrompue; les lignes déjà lues sont conservées." if interrupted else ""
        self._notify(f"Recherche terminée; {total} ligne(s) collectée(s) sur {pages_read} page(s).{suffix}")
        self.root.after(200, lambda: self._start_auto_details(search_id))
        if self._diagnostic_report:
            self._set_diagnostic_report(
                self._diagnostic_report + f"\nTotal collecté : {total} ligne(s) sur {pages_read} page(s).{suffix}"
            )
        self.refresh()
        self._refresh_session_status()

    def _open_results_window(self) -> None:
        if not self.selected_search_id or self.manager.get_search_result_count(self.selected_search_id) == 0:
            messagebox.showinfo("Résultats", "Aucun résultat collecté pour cette recherche.", parent=self.root)
            return
        _ResultsWindow(self, self.selected_search_id)

    AUTO_DETAILS_BATCH = 50

    def _start_auto_details(self, search_id: str) -> None:
        """Ouvre une à une les fiches pas encore lues (Société, Activité Exercée, Associés
        Physiques, Modifications), par lots, jusqu'à la dernière ligne de la recherche."""
        if not self.auto_details.get() or self._closing:
            return
        if self.session_manager.snapshot.state != SessionState.CONNECTED:
            self._notify("Lecture automatique des fiches interrompue : session Sidjilcom non connectée.")
            return
        if self._pending_session_operation is not None and not self._pending_session_operation.done():
            self.root.after(1_000, lambda: self._start_auto_details(search_id))
            return
        results = self.manager.get_search_results(search_id)
        missing = [
            (result["key"], str(result["detail_url"]))
            for result in results
            if result.get("detail_url") and not result.get("detail")
        ]
        done = sum(1 for result in results if result.get("detail"))
        if not missing:
            self._fiche_progress = None
            self._progress_finished = True
            if done:
                self._notify(f"Terminé : {done}/{len(results)} fiche(s) lue(s). « Exporter Excel » pour le fichier.")
            return
        batch = missing[: self.AUTO_DETAILS_BATCH]
        self.session_manager.clear_progress()
        self._fiche_progress = (search_id, done, len(results))
        self._pending_details_context = (search_id, None, True)
        self._pending_navigation_action = "read_details"
        self._pending_session_operation = self.session_manager.read_enterprise_details(batch)
        self._notify(f"Lecture automatique des fiches : {done}/{len(results)} lues, lot de {len(batch)} en cours…")
        self._refresh_session_status()

    def _request_enterprise_details(self, search_id: str, items: list[tuple[str, str]], window: Any) -> bool:
        if self.session_manager.snapshot.state != SessionState.CONNECTED:
            messagebox.showinfo(
                "Session requise",
                "Connectez-vous dans Chromium SIDJILY pour lire les fiches entreprise.",
                parent=window.window,
            )
            return False
        if self._pending_session_operation is not None and not self._pending_session_operation.done():
            messagebox.showinfo("Opération en cours", "Attendez la fin de l'opération Sidjilcom en cours.", parent=window.window)
            return False
        self._pending_details_context = (search_id, window, False)
        self._pending_navigation_action = "read_details"
        self._pending_session_operation = self.session_manager.read_enterprise_details(items)
        self._notify(f"Lecture de {len(items)} fiche(s) entreprise en cours…")
        self._refresh_session_status()
        return True

    def _finish_enterprise_details(self, future: Any) -> None:
        context = self._pending_details_context
        self._pending_details_context = None
        if context is None:
            return
        search_id, window, automatic = context
        try:
            details = future.result()
        except Exception as exc:
            details = []
            message = str(exc) if isinstance(exc, (SessionOperationError, SearchExecutionError)) else ""
            self._notify("Lecture des fiches impossible. " + message)
        stored = self.manager.store_result_details(search_id, details)
        failures = [detail for detail in details if detail.get("error")]
        empty = sum(1 for detail in details if not detail.get("error") and not detail.get("fields"))
        if details:
            text = f"{stored} fiche(s) enregistrée(s)"
            if empty:
                text += f", dont {empty} sans champ reconnu"
            if failures:
                text += f"; {len(failures)} échec(s) : {str(failures[-1].get('error', '')).rstrip('.')}"
            self._notify(text + ".")
        try:
            if window is not None and window.window.winfo_exists():
                window.reload()
                window.set_busy(False)
        except tk.TclError:
            pass
        expired = any("Session expirée" in str(detail.get("error", "")) for detail in details)
        progressed = any(detail.get("fields") for detail in details)
        if automatic and progressed and not expired:
            # Commerçant suivant : lot suivant des fiches manquantes.
            self.root.after(500, lambda: self._start_auto_details(search_id))
        elif automatic and details:
            self._notify("Lecture automatique des fiches arrêtée"
                         + (" : session expirée; reconnectez-vous puis « Lire les fiches manquantes »." if expired
                            else " : aucune fiche lisible dans ce lot."))
        self._refresh_session_status()

    def _start_page_collection(self, search_id: str, columns: tuple[str, ...], rows_so_far: int) -> bool:
        if self._pending_session_operation is not None and not self._pending_session_operation.done():
            return False
        self._pending_pages_context = (search_id, columns, rows_so_far)
        self._pending_navigation_action = "collect_pages"
        self._pending_session_operation = self.session_manager.collect_result_pages(MAX_RESULT_PAGES - 1)
        self._refresh_session_status()
        return True

    def _diagnose_current_search_results(self) -> None:
        search = self._selected_search(required=False)
        if search is None or search.step != "result_unknown":
            messagebox.showinfo(
                "Résultat non marqué comme inconnu",
                "Sélectionnez une recherche contrôlée dont l'étape est « result_unknown ». "
                "Ce diagnostic ne lance jamais de recherche.",
                parent=self.root,
            )
            return
        if self.session_manager.snapshot.state != SessionState.CONNECTED:
            messagebox.showinfo(
                "Session requise",
                "Reconnectez-vous manuellement et laissez ouverte la page Sidjilcom à diagnostiquer. "
                "Cette action est une lecture structurelle, sans nouvelle soumission.",
                parent=self.root,
            )
            return
        self._pending_result_diagnostic_id = search.id
        self._pending_navigation_action = "result_diagnostic"
        self._request_session_operation(
            self.session_manager.diagnose_search_results(),
            "Diagnostic structurel du résultat en lecture seule",
        )

    def _set_diagnostic_report(self, report: str) -> None:
        self._diagnostic_report = report
        self.diagnostic_text.configure(state="normal")
        self.diagnostic_text.delete("1.0", "end")
        if report:
            self.diagnostic_text.insert("1.0", report)
        else:
            self.diagnostic_text.insert("1.0", "Aucun rapport de diagnostic disponible.")
        self.diagnostic_text.configure(state="disabled")
        self._refresh_result_buttons()

    def _refresh_result_buttons(self) -> None:
        state = "disabled"
        if self.selected_search_id:
            try:
                state = "normal" if self.manager.get_search_result_count(self.selected_search_id) > 0 else "disabled"
            except Exception:
                pass
        self.export_csv_button.configure(state=state)
        self.results_button.configure(state=state)

    def _notify(self, text: str) -> None:
        self.diagnostic_output.configure(text=text)
        self.footer.configure(text=text)

    def _export_csv(self) -> None:
        if not self.selected_search_id:
            return
        self._export_search_csv(self.selected_search_id, self.root)

    def _export_search_csv(self, search_id: str, parent: tk.Misc) -> None:
        results = self.manager.get_search_results(search_id)
        if not results:
            messagebox.showinfo("Export CSV", "Aucun résultat collecté pour cette recherche.", parent=parent)
            return
        search = self.manager.get_search(search_id)
        safe_name = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in search.name).strip() or "recherche"
        destination = filedialog.asksaveasfilename(
            parent=parent,
            title="Exporter les résultats en Excel",
            defaultextension=".xlsx",
            initialfile=f"SIDJILY - {safe_name}.xlsx",
            filetypes=(("Classeur Excel", "*.xlsx"), ("Tous les fichiers", "*.*")),
        )
        if not destination:
            return
        try:
            count = write_xlsx(destination, results, sheet_title=search.name)
        except OSError as exc:
            messagebox.showerror(
                "Export impossible", f"{exc}\n\nLe fichier est peut-être ouvert dans Excel.", parent=parent
            )
            return
        self._notify(f"Excel exporté ({count} lignes) : {destination}")

    def _request_session_operation(self, future: Any, label: str) -> None:
        if self._pending_session_operation is not None and not self._pending_session_operation.done():
            return
        self._pending_session_operation = future
        if self._pending_navigation_action != "prepare":
            self._set_diagnostic_report("")
            self.diagnostic_output.configure(text=f"{label}…")
        else:
            self.footer.configure(text=f"{label}… aucune recherche ne sera envoyée.")
        self._refresh_session_status()

    def _consume_session_operation(self) -> None:
        future = self._pending_session_operation
        if future is None or not future.done():
            return
        self._pending_session_operation = None
        navigation_action = self._pending_navigation_action
        self._pending_navigation_action = ""
        if navigation_action == "capture_controls":
            self._finish_controls_capture(future)
            return
        if navigation_action == "collect_pages":
            self._finish_page_collection(future)
            return
        if navigation_action == "read_details":
            self._finish_enterprise_details(future)
            return
        try:
            result = future.result()
        except SessionOperationError as exc:
            message = str(exc)
            if navigation_action == "result_diagnostic":
                self._pending_result_diagnostic_id = None
            if navigation_action == "prepare":
                self._pending_preparation_draft = None
                self.footer.configure(text=f"Navigation impossible; aucune recherche envoyée. {message}")
                messagebox.showwarning(
                    "Recherche Sidjilcom non confirmée",
                    f"La page de recherche n'a pas pu être confirmée. {message}\n\n"
                    "Vérifiez la session puis réessayez. Aucune recherche n'a été envoyée.",
                    parent=self.root,
                )
            elif "DIAGNOSTIC DE DÉTECTION DES MODES" in message:
                self._set_diagnostic_report(message)
                self.diagnostic_output.configure(
                    text="Détection des modes incomplète; le rapport de candidats est affiché ci-dessous."
                )
            else:
                self._set_diagnostic_report("")
                self.diagnostic_output.configure(text=message)
        except Exception:
            if navigation_action == "result_diagnostic":
                self._pending_result_diagnostic_id = None
            if navigation_action == "prepare":
                self._pending_preparation_draft = None
                self.footer.configure(text="Navigation impossible; aucune recherche Sidjilcom n'a été envoyée.")
            else:
                self._set_diagnostic_report("")
                self.diagnostic_output.configure(text="Diagnostic impossible; consultez l'état du navigateur et du réseau.")
        else:
            if navigation_action == "prepare":
                draft = self._pending_preparation_draft
                self._pending_preparation_draft = None
                self.footer.configure(text="Recherche Sidjilcom ouverte dans Chromium SIDJILY; formulaire prêt pour préparation locale.")
                self._open_preparation_dialog(draft)
                self._refresh_session_status()
                return
            if navigation_action == "result_diagnostic":
                search_id = self._pending_result_diagnostic_id
                self._pending_result_diagnostic_id = None
                observation: SearchObservation = result
                summary = observation.to_mapping()
                if search_id:
                    self.manager.store_unknown_search_diagnostic(search_id, summary)
                report = [
                    "DIAGNOSTIC STRUCTUREL ULTÉRIEUR — LECTURE SEULE",
                    f"ID : {search_id or 'non associé'}",
                    f"Titre : {observation.title or '—'}",
                    f"URL assainie : {observation.sanitized_url}",
                    f"Compteur éventuel : {observation.result_count if observation.result_count is not None else 'non détecté'}",
                    f"Zone de résultat sémantique : {'oui' if observation.result_zone_found else 'non'}"
                    f"{f' ({observation.result_zone_tag})' if observation.result_zone_tag else ''}",
                    f"Tableaux visibles : {observation.table_count}",
                    f"Lignes structurelles : {observation.row_count}",
                    "Colonnes : " + (" · ".join(observation.columns) if observation.columns else "aucune détectée"),
                    f"Pagination visible : {'oui' if observation.pagination_visible else 'non'}",
                    f"Aucun résultat : {'oui' if observation.no_results else 'non'}",
                    "Erreurs : " + (" · ".join(observation.errors) if observation.errors else "aucune détectée"),
                    "Observation de la page actuellement ouverte; son rattachement au résultat initial n'est pas prouvé. "
                    "Aucune nouvelle recherche soumise, aucune cellule d'entreprise lue, aucun détail ouvert.",
                ]
                self._set_diagnostic_report("\n".join(report))
                self.diagnostic_output.configure(text="Diagnostic ultérieur enregistré sans nouvelle soumission.")
                self.refresh()
                self._refresh_session_status()
                return
            page = result.page
            state_label = SESSION_LABELS[result.state][0]
            nav = ", ".join(f"{item.label}: {item.url}" for item in page.navigation_items) or "aucun lien reconnu"
            fields = ", ".join(page.visible_fields[:24]) or "aucun champ visible identifié"
            self._set_diagnostic_report(page.report)
            if page.report.startswith("DIAGNOSTIC STRUCTUREL RÉEL"):
                summary = (
                    f"État : {state_label} · Capture en lecture seule terminée. "
                    "Aucune navigation, valeur de champ ni suggestion n'a été affichée ou modifiée."
                )
            else:
                summary = (
                    f"État : {state_label} · "
                    f"Section : {page.section}\nURL : {page.url}\nTitre : {page.title or '—'}\n"
                    f"Navigation reconnue : {nav}\nChamps visibles (libellés uniquement) : {fields}"
                )
            self.diagnostic_output.configure(text=summary)
        self._refresh_session_status()

    def _consume_controlled_search(self) -> None:
        future = self._pending_search_operation
        search_id = self._pending_search_id
        if future is None or search_id is None or not future.done():
            return
        self._pending_search_operation = None
        self._pending_search_id = None
        try:
            observation: SearchObservation = future.result()
        except (SearchExecutionError, SessionOperationError) as exc:
            error = str(exc)
            structural = getattr(exc, "diagnostic", None)
            if isinstance(structural, dict):
                try:
                    self.manager.store_controlled_search_failure_diagnostic(search_id, structural)
                except Exception:
                    pass
            self.manager.fail_controlled_search(
                search_id, error, portal_refused=getattr(exc, "code", "") == "result_too_large"
            )
            search = self.manager.get_search(search_id)
            self.selected_search_id = search_id
            unknown = search.step == "result_unknown"
            if search.step == "result_too_large":
                status_line = (
                    "Le portail a refusé d'afficher plus de 300 résultats. Créez une nouvelle recherche plus "
                    "précise, par exemple avec la période d'inscription (Du/Au) découpée par années."
                )
            elif unknown:
                status_line = (
                    "SOUMISSION POSSIBLE — résultat inconnu. Ne relancez pas la recherche. "
                    "Utilisez ensuite « Diagnostiquer le résultat (lecture seule) » si la page est toujours ouverte."
                )
            else:
                status_line = "Échec avant le clic Rechercher; aucune nouvelle tentative n'a été lancée."
            failure_diagnostic = (
                search.result_summary.get("controlled_search_failure_diagnostic", {})
                if search.result_summary else {}
            )
            detail_lines = self._format_controlled_search_failure_diagnostic(failure_diagnostic)
            self._set_diagnostic_report(
                "RECHERCHE SIDJILCOM CONTRÔLÉE — arrêtée sans nouvelle tentative\n"
                f"ID : {search_id}\nÉtape : {search.step}\n{status_line}\n"
                f"Erreur : {error}\n"
                + ("\n" + "\n".join(detail_lines) if detail_lines else "")
            )
            self._notify(f"{status_line} {error}")
            messagebox.showwarning("Recherche arrêtée", f"{status_line}\n\n{error}", parent=self.root)
        except Exception:
            error = "Erreur interne; détails techniques omis pour protéger la session et les critères."
            self.manager.fail_controlled_search(search_id, error)
            search = self.manager.get_search(search_id)
            self.selected_search_id = search_id
            unknown = search.step == "result_unknown"
            status_line = (
                "SOUMISSION POSSIBLE — résultat inconnu; ne relancez pas. Un diagnostic structurel en lecture seule est disponible."
                if unknown else "Échec avant soumission; aucune nouvelle tentative automatique."
            )
            self._set_diagnostic_report(
                "RECHERCHE SIDJILCOM CONTRÔLÉE — arrêtée sans nouvelle tentative\n"
                f"ID : {search_id}\nÉtape : {search.step}\n{status_line}\n"
                f"Erreur : {error}"
            )
            self._notify(f"{status_line} {error}")
            messagebox.showwarning("Recherche arrêtée", f"{status_line}\n\n{error}", parent=self.root)
        else:
            summary = observation.to_mapping()
            self.manager.complete_controlled_search(search_id, summary)
            self.selected_search_id = search_id
            rows_stored = 0
            columns = observation.columns
            if observation.rows and columns:
                rows_stored = self.manager.store_search_results(
                    search_id, columns, observation.rows, page=1, links=observation.row_links,
                )
            more_announced = observation.result_count is not None and observation.result_count > rows_stored
            collecting_more = (
                (observation.pagination_visible or more_announced) and rows_stored > 0
                and self._start_page_collection(search_id, columns, rows_stored)
            )
            report = [
                "RAPPORT — RECHERCHE SIDJILCOM",
                f"ID : {search_id}",
                f"Étape : {self.manager.get_search(search_id).step}",
                f"Titre : {observation.title or '—'}",
                f"URL assainie : {observation.sanitized_url}",
                f"Nombre de résultats affiché : {observation.result_count if observation.result_count is not None else 'non détecté'}",
                f"Zone de résultat sémantique : {'oui' if observation.result_zone_found else 'non'}"
                f"{f' ({observation.result_zone_tag})' if observation.result_zone_tag else ''}",
                *(
                    [f"Lignes collectées (toutes périodes, toutes pages) : {rows_stored}"]
                    if observation.period_report else [
                        f"Tableaux visibles : {observation.table_count}",
                        f"Lignes du premier tableau : {observation.row_count}",
                        f"Lignes collectées (page 1) : {rows_stored}",
                        f"Pagination visible : {'oui' if observation.pagination_visible else 'non'}",
                    ]
                ),
                "Colonnes : " + (" · ".join(columns) if columns else "aucune détectée"),
                f"Message aucun résultat : {'oui' if observation.no_results else 'non'}",
                "Erreurs : " + (" · ".join(observation.errors) if observation.errors else "aucune détectée"),
            ]
            if observation.period_report:
                report.append(
                    "Plus de 300 résultats : recherche découpée par période d'inscription "
                    "(10 ans, puis 5, 2, 1 an, 6 mois pour les périodes encore trop grandes) :"
                )
                report.extend(f"  · {line}" for line in observation.period_report)
            self._set_diagnostic_report("\n".join(report))
            if collecting_more:
                status_text = f"Page 1 : {rows_stored} ligne(s) collectée(s); parcours des pages suivantes en cours…"
            elif rows_stored:
                status_text = f"Recherche terminée; {rows_stored} ligne(s) collectée(s)."
            else:
                status_text = "Recherche terminée; aucune ligne collectée."
            self._notify(status_text)
            if rows_stored and not collecting_more:
                self.root.after(200, lambda: self._start_auto_details(search_id))
            if not collecting_more and not (rows_stored and self.auto_details.get()):
                self._progress_finished = True
        self.refresh()
        self._refresh_session_status()

    @staticmethod
    def _format_controlled_search_failure_diagnostic(diagnostic: object) -> list[str]:
        if not isinstance(diagnostic, dict):
            return []
        lines = [
            "DIAGNOSTIC STRUCTUREL (aucune valeur DOM, donnée d'entreprise ou secret conservé)",
            f"Étape de blocage : {diagnostic.get('stage') or 'inconnue'}",
            f"Raison exacte : {diagnostic.get('reason_code') or 'inconnue'}",
        ]
        page = diagnostic.get("page")
        if isinstance(page, dict):
            lines.append(
                f"Page : {page.get('section') or 'inconnue'} · {page.get('title') or 'sans titre'} · "
                f"URL : {page.get('url') or 'non reconnue'}"
            )
        def append_fields(fields: object) -> None:
            for field in fields if isinstance(fields, list) else []:
                if not isinstance(field, dict):
                    continue
                status = (
                    "valeur conforme" if field.get("value_matches_criterion") is True else
                    "valeur non conforme" if field.get("value_matches_criterion") is False else
                    "valeur non vérifiée"
                )
                lines.append(
                    f"Champ {field.get('criterion') or field.get('suffix') or 'inconnu'}: "
                    f"name={field.get('name') or '—'} · id={field.get('id') or '—'} · "
                    f"label={field.get('label') or '—'} · role={field.get('role') or '—'} · "
                    f"type={field.get('tag') or '—'}/{field.get('type') or '—'} · "
                    f"class={field.get('class') or '—'} · visible={field.get('visible', 'inconnu')} · "
                    f"disabled={field.get('disabled', 'inconnu')} · {status}"
                )

        def append_button(button: object) -> None:
            if isinstance(button, dict) and button:
                lines.append(
                    "Bouton Rechercher : "
                    f"candidats={button.get('candidate_count', 'inconnu')} · "
                    f"visible={button.get('visible', False)} · enabled={button.get('enabled', False)} · "
                    f"formulaire associé={button.get('associated', False)} · "
                    f"id={button.get('id') or '—'} · role={button.get('role') or '—'} · "
                    f"type={button.get('type') or '—'} · class={button.get('class') or '—'}"
                )

        candidate_forms = diagnostic.get("candidate_forms", [])
        if isinstance(candidate_forms, list) and candidate_forms:
            lines.append(f"Formulaires candidats observés : {len(candidate_forms)}")
            for index, candidate in enumerate(candidate_forms, start=1):
                if not isinstance(candidate, dict):
                    continue
                lines.append(
                    f"Formulaire candidat {index} : id={candidate.get('id') or '—'} · "
                    f"name={candidate.get('name') or '—'} · role={candidate.get('role') or '—'} · "
                    f"method={candidate.get('method') or '—'} · action={candidate.get('action') or '—'} · "
                    f"parent Recherche Commerçant={'oui' if candidate.get('parent_portlet_confirmed') else 'non'}"
                )
                append_fields(candidate.get("fields", []))
                append_button(candidate.get("button", {}))
                invalid_candidate = candidate.get("required_invalid_controls", [])
                if isinstance(invalid_candidate, list) and invalid_candidate:
                    lines.append("Champs obligatoires invalides : " + " · ".join(str(item) for item in invalid_candidate))
        else:
            form = diagnostic.get("form")
            if isinstance(form, dict) and form:
                lines.append(
                    "Formulaire : "
                    f"id={form.get('id') or '—'} · name={form.get('name') or '—'} · "
                    f"role={form.get('role') or '—'} · method={form.get('method') or '—'} · "
                    f"action={form.get('action') or '—'} · parent Recherche Commerçant="
                    f"{'oui' if form.get('parent_portlet_confirmed') else 'non'}"
                )
            append_fields(diagnostic.get("fields", []))
            append_button(diagnostic.get("button", {}))

        autocomplete = diagnostic.get("autocomplete")
        if isinstance(autocomplete, dict):
            lines.append(
                f"Autocomplete {autocomplete.get('field') or 'inconnu'} ({autocomplete.get('suffix') or '—'}): "
                f"{autocomplete.get('suggestion_count', 0)} suggestion(s), "
                f"{autocomplete.get('exact_code_match_count', 0)} correspondance(s) exacte(s) au code demandé."
            )
        invalid = diagnostic.get("required_invalid_controls", [])
        if isinstance(invalid, list) and invalid:
            lines.append("Champs obligatoires invalides : " + " · ".join(str(item) for item in invalid))
        return lines

    def _refresh_session_status(self) -> None:
        snapshot = self.session_manager.snapshot
        label, color = SESSION_LABELS[snapshot.state]
        self.session_indicator.configure(text=label, foreground=color)
        self.session_message.configure(text=snapshot.message)
        running = self.session_manager.is_running
        busy = snapshot.state in (SessionState.CONNECTING, SessionState.DISCONNECTING)
        self.connect_button.configure(
            state="disabled" if busy or snapshot.state == SessionState.CONNECTED else "normal"
        )
        self.disconnect_button.configure(state="normal" if running and not busy else "disabled")
        operation_pending = (
            (self._pending_session_operation is not None and not self._pending_session_operation.done())
            or self._pending_search_id is not None
            or (self._pending_search_operation is not None and not self._pending_search_operation.done())
        )
        self.launch_button.configure(state="disabled" if operation_pending or busy else "normal")

    def _poll_session(self) -> None:
        self._refresh_session_status()
        self._consume_session_operation()
        self._update_progress()
        if (
            not self._auto_capture_started
            and self.session_manager.snapshot.state == SessionState.CONNECTED
            and self.session_manager.is_running
            and (self._pending_session_operation is None or self._pending_session_operation.done())
            and self._pending_search_id is None
        ):
            # Listes du portail (forme juridique, secteur…) relues une fois par lancement, sans bouton.
            self._auto_capture_started = True
            self._capture_search_controls()
        if (
            self._pending_preparation_requested
            and self.session_manager.snapshot.state == SessionState.CONNECTED
            and self.session_manager.is_running
            and (self._pending_session_operation is None or self._pending_session_operation.done())
        ):
            self._pending_preparation_requested = False
            self._open_enterprise_search()
        elif self._pending_preparation_requested and self.session_manager.snapshot.state in (
            SessionState.ERROR, SessionState.SESSION_EXPIRED,
        ):
            self._pending_preparation_requested = False
            self.footer.configure(text="Session non vérifiée. Réessayez après avoir ouvert Sidjilcom et vérifié la session.")
        self._consume_controlled_search()
        if not self._closing:
            self.root.after(500, self._poll_session)

    def _on_close(self) -> None:
        self._closing = True
        self.session_manager.disconnect()
        self._finish_close_after_session()

    def _finish_close_after_session(self) -> None:
        if self.session_manager.is_running:
            self.root.after(100, self._finish_close_after_session)
        else:
            self.root.destroy()


class _ResultsWindow:
    """Liste des lignes collectées; lecture et affichage des fiches entreprise."""

    MAX_BATCH = 100

    def __init__(self, app: SidjilyApp, search_id: str) -> None:
        self.app = app
        self.search_id = search_id
        self._results: dict[str, dict[str, Any]] = {}
        self.window = tk.Toplevel(app.root)
        self.window.title("Résultats et fiches entreprise")
        self.window.geometry("1100x700")
        self.window.minsize(760, 480)
        frame = ttk.Frame(self.window, padding=10)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=3)
        frame.rowconfigure(3, weight=2)
        self.summary = ttk.Label(frame, text="", wraplength=1050)
        self.summary.grid(row=0, column=0, sticky="w", pady=(0, 6))

        table_frame = ttk.Frame(frame)
        table_frame.grid(row=1, column=0, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(table_frame, show="headings", selectmode="extended")
        self.table.grid(row=0, column=0, sticky="nsew")
        y_scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll = ttk.Scrollbar(table_frame, orient="horizontal", command=self.table.xview)
        x_scroll.grid(row=1, column=0, sticky="ew")
        self.table.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.table.bind("<<TreeviewSelect>>", lambda _event: self._show_detail())

        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, sticky="ew", pady=6)
        self.read_selected_button = ttk.Button(
            buttons, text="Lire les fiches sélectionnées", command=self._read_selected
        )
        self.read_selected_button.pack(side="left")
        self.read_missing_button = ttk.Button(
            buttons, text=f"Lire les fiches manquantes (max {self.MAX_BATCH})", command=self._read_missing
        )
        self.read_missing_button.pack(side="left", padx=8)
        ttk.Button(
            buttons, text="Exporter Excel", command=lambda: app._export_search_csv(search_id, self.window)
        ).pack(side="left")
        ttk.Button(buttons, text="Fermer", command=self.window.destroy).pack(side="right")
        ttk.Label(
            frame,
            text="La lecture des fiches ouvre chaque page de détail dans Chromium SIDJILY (une fiche toutes les ~1,5 s).",
            foreground="#555555",
        ).grid(row=4, column=0, sticky="w", pady=(4, 0))

        detail_frame = ttk.Frame(frame)
        detail_frame.grid(row=3, column=0, sticky="nsew")
        detail_frame.columnconfigure(0, weight=1)
        detail_frame.rowconfigure(0, weight=1)
        self.detail_text = tk.Text(detail_frame, height=10, wrap="word", state="disabled", font=("Consolas", 9))
        self.detail_text.grid(row=0, column=0, sticky="nsew")
        detail_scroll = ttk.Scrollbar(detail_frame, orient="vertical", command=self.detail_text.yview)
        detail_scroll.grid(row=0, column=1, sticky="ns")
        self.detail_text.configure(yscrollcommand=detail_scroll.set)
        self.reload()

    @staticmethod
    def _detail_state(result: dict[str, Any]) -> str:
        detail = result.get("detail")
        if detail:
            return "lue" if detail.get("fields") else "lue (aucun champ reconnu)"
        return "à lire" if result.get("detail_url") else "pas de lien"

    def reload(self) -> None:
        results = self.app.manager.get_search_results(self.search_id)
        self._results = {result["key"]: result for result in results}
        columns = [str(column) for column in (results[0].get("columns", []) if results else [])] + ["Fiche"]
        identifiers = [f"c{index}" for index in range(len(columns))]
        selected = set(self.table.selection())
        self.table.delete(*self.table.get_children())
        self.table.configure(columns=identifiers)
        for identifier, label in zip(identifiers, columns):
            self.table.heading(identifier, text=label)
            self.table.column(identifier, width=110 if label == "Fiche" else 160, stretch=True)
        for result in results:
            values = [str(value) for value in result.get("values", [])]
            values = (values + [""] * (len(columns) - 1))[: len(columns) - 1]
            self.table.insert("", "end", iid=result["key"], values=(*values, self._detail_state(result)))
        restore = [key for key in selected if key in self._results]
        if restore:
            self.table.selection_set(restore)
        read = sum(1 for result in results if result.get("detail"))
        linked = sum(1 for result in results if result.get("detail_url"))
        self.summary.configure(
            text=f"{len(results)} ligne(s) collectée(s) · {linked} avec lien de fiche · {read} fiche(s) lue(s)."
            + ("" if linked else " Le portail n'expose pas de lien de fiche exploitable dans le tableau.")
        )
        self._show_detail()

    def set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.read_selected_button.configure(state=state)
        self.read_missing_button.configure(state=state)

    def _show_detail(self) -> None:
        selection = self.table.selection()
        lines: list[str] = []
        if len(selection) == 1 and selection[0] in self._results:
            result = self._results[selection[0]]
            detail = result.get("detail")
            if detail:
                lines.append(detail.get("title") or "Fiche entreprise")
                lines.append(f"Lue le {detail.get('read_at', '')[:19]} (UTC)")
                lines.append("")
                width = max((len(label) for label, _value in detail.get("fields", [])), default=0)
                lines.extend(f"{label.ljust(width)} : {value}" for label, value in detail.get("fields", []))
                if not detail.get("fields"):
                    lines.append("Aucune paire libellé/valeur reconnue sur la page de détail.")
            elif result.get("detail_url"):
                lines.append("Fiche non lue. Cliquez sur « Lire les fiches sélectionnées ».")
            else:
                lines.append("Aucun lien de fiche n'a été trouvé sur cette ligne du tableau de résultats.")
        elif len(selection) > 1:
            lines.append(f"{len(selection)} lignes sélectionnées.")
        else:
            lines.append("Sélectionnez une ligne pour afficher sa fiche.")
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", "\n".join(lines))
        self.detail_text.configure(state="disabled")

    def _request(self, keys: list[str]) -> None:
        items = [
            (key, str(self._results[key]["detail_url"]))
            for key in keys
            if key in self._results and self._results[key].get("detail_url")
        ][: self.MAX_BATCH]
        if not items:
            messagebox.showinfo("Fiches", "Aucune ligne avec un lien de fiche à lire.", parent=self.window)
            return
        if self.app._request_enterprise_details(self.search_id, items, self):
            self.set_busy(True)
            self.summary.configure(text=f"Lecture de {len(items)} fiche(s) en cours…")

    def _read_selected(self) -> None:
        self._request(list(self.table.selection()))

    def _read_missing(self) -> None:
        self._request([key for key, result in self._results.items() if not result.get("detail")])


class _NewSearchDialog:
    """Formulaire de préparation locale; aucune action réseau pendant la saisie."""

    _COMMON_KEYS = (
        "commune_wilaya", "activite", "secteur_activite", "date_inscription_du",
        "date_inscription_au", "conformite_rc", "etat_commercant",
    )
    _SPECIFIC_KEYS = {
        "Personne physique": (
            "nom", "prenom", "nationalite", "nom_commercial", "date_naissance", "presume",
        ),
        "Personne morale": (
            "raison_sociale", "forme_juridique", "nom_prenom_dirigeant",
            "date_naissance_dirigeant", "nationalite", "presume", "qualite",
        ),
    }
    _MODE_BY_LABEL = {
        "Personne physique": SearchMode.PERSONNE_PHYSIQUE,
        "Personne morale": SearchMode.PERSONNE_MORALE,
    }
    _DATE_FIELDS = frozenset({
        "date_inscription_du", "date_inscription_au", "date_naissance", "date_naissance_dirigeant",
    })

    def __init__(
        self,
        parent: tk.Tk,
        *,
        launch_mode: bool = False,
        initial_search: Search | None = None,
    ):
        self.launch_mode = launch_mode
        self.initial_search = initial_search
        self.draft_id = initial_search.id if initial_search is not None else None
        self.result: tuple[str, SearchCriteria] | None = None
        self.launch_confirmed = False
        self.window = tk.Toplevel(parent)
        self.window.title(
            "Recherche réelle — confirmation requise"
            if launch_mode else "Préparer une recherche"
        )
        self.window.transient(parent)
        self.window.grab_set()
        self.window.geometry("980x790")
        self.window.minsize(770, 610)

        self.name = tk.StringVar(
            value=(
                initial_search.name if initial_search is not None
                else "Recherche contrôlée" if launch_mode
                else "Nouvelle recherche"
            )
        )
        self.mode = tk.StringVar(value="Personne morale" if launch_mode else "")
        self._variables = {
            key: tk.StringVar()
            for key in set(self._COMMON_KEYS).union(*map(set, self._SPECIFIC_KEYS.values()))
        }
        self._number_variables = {f"nrc{index}": tk.StringVar() for index in range(1, 6)}
        if initial_search is None:
            # Par défaut, chaque recherche cible les commerçants conformes et actifs.
            self._variables["conformite_rc"].set("Oui")
            self._variables["etat_commercant"].set("Actif")
        self._watched: set[str] = set()
        self._advanced_visible = False
        self._restoring = False

        frame = ttk.Frame(self.window, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(3, weight=1)
        ttk.Label(frame, text="Préparer une recherche", font=("Segoe UI", 16, "bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 3)
        )
        ttk.Label(
            frame,
            text=(
                "Choisissez obligatoirement une personne physique ou morale. "
                "Wilaya et Commune utilisent le critère conjoint Sidjilcom confirmé; aucun endpoint ni liste séparée n'est supposé. "
                "Dates au format AAAA-MM-JJ; les listes non encore capturées depuis le portail restent grisées."
            ),
            wraplength=930,
            justify="left",
        ).grid(row=1, column=0, sticky="ew", pady=(0, 9))

        identity = ttk.Frame(frame)
        identity.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        identity.columnconfigure(1, weight=1)
        ttk.Label(identity, text="Nom du brouillon").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(identity, textvariable=self.name, width=38).grid(
            row=0, column=1, sticky="ew", padx=(0, 18)
        )
        ttk.Label(identity, text="Type de recherche (obligatoire)").grid(row=0, column=2, sticky="w", padx=(0, 8))
        self.mode_box = ttk.Combobox(
            identity,
            textvariable=self.mode,
            values=("Personne physique", "Personne morale"),
            state="readonly",
            width=22,
        )
        self.mode_box.grid(row=0, column=3, sticky="w")

        criteria_area = ttk.Frame(frame)
        criteria_area.grid(row=3, column=0, sticky="nsew", pady=(0, 8))
        criteria_area.columnconfigure(0, weight=1)
        criteria_area.rowconfigure(0, weight=1)
        self.primary_frame = ttk.LabelFrame(criteria_area, text="Critères principaux", padding=9)
        self.primary_frame.grid(row=0, column=0, sticky="new")
        for column in (1, 3):
            self.primary_frame.columnconfigure(column, weight=1)
        self.mode_hint = ttk.Label(
            self.primary_frame,
            text="Choisissez Personne physique ou Personne morale pour afficher les critères prioritaires.",
            wraplength=900,
        )
        self.mode_hint.grid(row=0, column=0, columnspan=4, sticky="w")

        self.advanced_toggle = ttk.Button(
            criteria_area,
            text="Critères avancés  ▸",
            command=self._toggle_advanced,
            state="disabled",
        )
        self.advanced_toggle.grid(row=1, column=0, sticky="w", pady=(6, 4))
        self.advanced_frame = ttk.LabelFrame(criteria_area, text="Critères avancés", padding=9)
        self.advanced_frame.columnconfigure(1, weight=1)
        self.advanced_frame.columnconfigure(3, weight=1)

        summary_frame = ttk.LabelFrame(
            frame,
            text="Récapitulatif — préparation locale uniquement",
            padding=8,
        )
        summary_frame.grid(row=4, column=0, sticky="ew", pady=(0, 7))
        summary_frame.columnconfigure(0, weight=1)
        self.count_label = ttk.Label(summary_frame, text="Critères renseignés : 0")
        self.count_label.pack(anchor="w", pady=(0, 4))
        self.preview = tk.Text(
            summary_frame, height=6, wrap="word", state="disabled", font=("Consolas", 9)
        )
        self.preview.pack(fill="both", expand=True)
        self.status = ttk.Label(
            frame,
            text="Choisissez un mode, saisissez vos critères puis préparez le récapitulatif.",
            wraplength=930,
        )
        self.status.grid(row=5, column=0, sticky="w", pady=(0, 6))

        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, sticky="e")
        ttk.Button(buttons, text="Annuler", command=self.window.destroy).pack(side="right")
        self.save_button = ttk.Button(
            buttons,
            text="Lancer la recherche" if launch_mode else "Enregistrer le brouillon",
            command=self._launch_search if launch_mode else self._save_draft,
            state="disabled",
        )
        self.save_button.pack(side="right", padx=8)
        self.launch_button: ttk.Button | None = None
        if not launch_mode:
            self.launch_button = ttk.Button(
                buttons, text="Lancer la recherche", command=self._launch_search, state="disabled"
            )
            self.launch_button.pack(side="left")
        ttk.Button(
            buttons,
            text="Préparer le récapitulatif",
            command=self._prepare_preview,
        ).pack(side="right")

        for variable in (*self._variables.values(), *self._number_variables.values(), self.name):
            self._watch(variable)
        self.mode.trace_add("write", self._on_mode_change)
        self._load_initial_values(initial_search)
        if launch_mode and initial_search is None:
            pass
        if self.mode.get():
            self._render_mode_fields()
        self.window.bind("<Return>", lambda _event: self._prepare_preview())
        self.window.bind("<Escape>", lambda _event: self.window.destroy())
        if initial_search is not None:
            self._prepare_preview(show_errors=False)
            self.status.configure(
                text=(
                    f"Préparation restaurée — créée le {initial_search.created_at} · "
                    f"état : {initial_search.status.value}. Modifiez les critères puis enregistrez ou confirmez explicitement le lancement."
                )
            )

    def _load_initial_values(self, search: Search | None) -> None:
        if search is None:
            return
        mapping = search.criteria
        raw_mode = mapping.get("mode")
        mode = next((label for label, value in self._MODE_BY_LABEL.items() if value.value == raw_mode), "")
        if not mode:
            return
        self._restoring = True
        self.mode.set(mode)
        for key in self._COMMON_KEYS:
            value = mapping.get(key)
            if isinstance(value, str):
                self._variables[key].set(value)
        number = mapping.get("numero_inscription", {})
        if isinstance(number, dict):
            for key, variable in self._number_variables.items():
                value = number.get(key)
                if isinstance(value, str):
                    variable.set(value)
        for key in self._SPECIFIC_KEYS[mode]:
            value = mapping.get(key)
            if isinstance(value, str):
                self._variables[key].set(value)
        self._restoring = False

    def _watch(self, variable: tk.StringVar) -> None:
        key = str(variable)
        if key not in self._watched:
            variable.trace_add("write", self._invalidate_preview)
            self._watched.add(key)

    def _on_mode_change(self, *_args: object) -> None:
        self._render_mode_fields()
        self._invalidate_preview()

    def _render_mode_fields(self) -> None:
        for child in self.primary_frame.winfo_children():
            child.destroy()
        self._advanced_visible = False
        self.advanced_frame.grid_remove()
        self.advanced_toggle.configure(text="Critères avancés  ▸")
        mode = self._MODE_BY_LABEL.get(self.mode.get())
        if mode is None:
            self.mode_hint = ttk.Label(
                self.primary_frame,
                text="Choisissez Personne physique ou Personne morale pour afficher les critères prioritaires.",
                wraplength=900,
            )
            self.mode_hint.grid(row=0, column=0, columnspan=4, sticky="w")
            self.advanced_toggle.configure(state="disabled")
            return
        self.advanced_toggle.configure(state="normal")
        self.mode_hint = ttk.Label(
            self.primary_frame,
            text=(
                "Champs prioritaires — saisie locale. Les suggestions confirmées (Activité, Wilaya/Commune, "
                "Nationalité) ne sont ni interrogées ni sélectionnées ici."
            ),
            wraplength=900,
        )
        self.mode_hint.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 4))
        keys = PRIMARY_FIELDS[mode]
        for index, key in enumerate(keys):
            self._add_field(self.primary_frame, key, row=1 + index // 2, column=(index % 2) * 2)
        for child in self.advanced_frame.winfo_children():
            child.destroy()
        advanced_keys = ADVANCED_FIELDS[mode]
        field_index = 0
        for key in advanced_keys:
            if key == "numero_inscription":
                self._add_number_components(self.advanced_frame, (field_index + 1) // 2)
                continue
            self._add_field(
                self.advanced_frame,
                key,
                row=field_index // 2,
                column=(field_index % 2) * 2,
            )
            field_index += 1

    def _criterion_path(self, key: str) -> str:
        if key in self._COMMON_KEYS:
            return key
        mode = self._MODE_BY_LABEL.get(self.mode.get())
        prefix = "physique" if mode is SearchMode.PERSONNE_PHYSIQUE else "morale"
        return f"{prefix}.{key}"

    @staticmethod
    def _mapping_kind(path: str) -> str:
        mapping = SIDJILCOM_CONTROL_MAP.get(path)
        if mapping is None:
            return "text"
        if mapping.component_type in (ComponentType.SELECT, ComponentType.RADIO):
            return "select" if mapping.options and mapping.input_semantics_confirmed else "select_unknown"
        if mapping.component_type is ComponentType.UNCONFIRMED or not mapping.input_semantics_confirmed:
            return "unconfirmed"
        return "text"

    def _field_kind(self, key: str) -> str:
        if key in self._DATE_FIELDS:
            return "date"
        if key in CONFIRMED_AUTOCOMPLETE_FIELDS or key in {"activite", "commune_wilaya", "nationalite"}:
            return "autocomplete"
        return self._mapping_kind(self._criterion_path(key))

    @staticmethod
    def _input_widget(parent: tk.Misc, variable: tk.StringVar, kind: str, path: str, width: int) -> tk.Widget:
        if kind == "select":
            options = SIDJILCOM_CONTROL_MAP[path].options
            return ttk.Combobox(parent, textvariable=variable, values=("", *options), state="readonly", width=width)
        if kind in ("select_unknown", "unconfirmed"):
            return ttk.Entry(parent, textvariable=variable, width=width, state="disabled")
        return ttk.Entry(parent, textvariable=variable, width=width)

    def _add_field(self, parent: ttk.LabelFrame, key: str, *, row: int, column: int) -> None:
        label = FIELD_LABELS.get(key, key.replace("_", " ").capitalize())
        kind = self._field_kind(key)
        if kind == "autocomplete":
            label += " · saisie locale"
        elif kind == "select_unknown":
            label += " · liste à capturer"
        elif kind == "unconfirmed":
            label += " · non confirmé"
        ttk.Label(parent, text=label).grid(
            row=row, column=column, sticky="w", padx=(2, 7), pady=4
        )
        widget = self._input_widget(parent, self._variables[key], kind, self._criterion_path(key), 40)
        widget.grid(row=row, column=column + 1, sticky="ew", padx=(0, 14), pady=4)

    def _add_number_components(self, parent: ttk.LabelFrame, row: int) -> None:
        box = ttk.LabelFrame(parent, text=FIELD_LABELS["numero_inscription"], padding=6)
        box.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(5, 3))
        disabled = 0
        for index in range(1, 6):
            key = f"nrc{index}"
            path = f"numero_inscription.{key}"
            kind = self._mapping_kind(path)
            disabled += kind in ("select_unknown", "unconfirmed")
            ttk.Label(box, text=key).grid(row=0, column=(index - 1) * 2, padx=(2, 3), sticky="e")
            self._input_widget(box, self._number_variables[key], kind, path, 12).grid(
                row=0, column=(index - 1) * 2 + 1, padx=(0, 8), sticky="ew"
            )
        note = "Saisissez chaque composant tel qu'il apparaît sur le portail."
        if disabled:
            note = ("Composants grisés : type non encore observé sur le portail. "
                    "Utilisez « Capturer les listes du portail » pour les activer.")
        ttk.Label(box, text=note, wraplength=850, foreground="#555555").grid(
            row=1, column=0, columnspan=10, sticky="w", pady=(5, 0)
        )

    def _toggle_advanced(self) -> None:
        if self._advanced_visible:
            self.advanced_frame.grid_remove()
            self.advanced_toggle.configure(text="Critères avancés  ▸")
        else:
            self.advanced_frame.grid(row=2, column=0, sticky="ew", pady=(0, 4))
            self.advanced_toggle.configure(text="Critères avancés  ▾")
        self._advanced_visible = not self._advanced_visible

    def _invalidate_preview(self, *_args: object) -> None:
        if self._restoring:
            return
        if hasattr(self, "save_button"):
            self.save_button.configure(state="disabled")
            if self.launch_button is not None:
                self.launch_button.configure(state="disabled")
            self.status.configure(text="Les critères ont changé; préparez à nouveau le récapitulatif.")
            self._set_preview("")
            self.count_label.configure(text="Critères renseignés : —")

    def _build_criteria(self) -> SearchCriteria:
        mode = self._MODE_BY_LABEL.get(self.mode.get())
        if mode is None:
            raise CriteriaValidationError("Le mode de recherche est obligatoire.")
        payload: dict[str, Any] = {"mode": mode.value}
        for key in self._COMMON_KEYS:
            value = self._variables[key].get().strip()
            if value:
                payload[key] = value
        number = {
            key: variable.get().strip()
            for key, variable in self._number_variables.items()
            if variable.get().strip()
        }
        if number:
            payload["numero_inscription"] = number
        for key in self._SPECIFIC_KEYS[self.mode.get()]:
            value = self._variables[key].get().strip()
            if value:
                payload[key] = value
        return criteria_from_mapping(payload)

    def _prepare_preview(self, *, show_errors: bool = True) -> None:
        if not self.name.get().strip():
            if show_errors:
                messagebox.showwarning("Nom requis", "Saisissez un nom pour ce brouillon.", parent=self.window)
            self.save_button.configure(state="disabled")
            if self.launch_button is not None:
                self.launch_button.configure(state="disabled")
            self.status.configure(text="Le nom du brouillon est obligatoire.")
            return
        try:
            criteria = self._build_criteria()
            preview_text = format_preparation_summary(criteria)
        except CriteriaValidationError as exc:
            self.save_button.configure(state="disabled")
            if self.launch_button is not None:
                self.launch_button.configure(state="disabled")
            self.status.configure(text="Les critères ne sont pas valides.")
            if show_errors:
                messagebox.showwarning("Critères invalides", str(exc), parent=self.window)
            return
        launch_allowed = True
        launch_hint = ""
        try:
            validate_first_controlled_search(criteria)
        except SearchExecutionError as exc:
            launch_allowed = False
            launch_hint = str(exc)
        if launch_allowed:
            preview_text += (
                "\n\nLancement réel autorisé. "
                "Toute soumission exige une confirmation explicite."
            )
        else:
            preview_text += (
                f"\n\nLancement non autorisé : {launch_hint}"
            )
        self.count_label.configure(text=f"Critères renseignés : {count_filled_criteria(criteria)}")
        self._set_preview(preview_text)
        if self.launch_mode and not launch_allowed:
            self.status.configure(text="Récapitulatif prêt, mais cette combinaison n'est pas autorisée pour ce flux réel.")
            self.save_button.configure(state="disabled")
        else:
            self.status.configure(
                text="Récapitulatif prêt. Aucune requête réseau ni soumission n'a été déclenchée."
            )
            self.save_button.configure(state="normal")
        if self.launch_button is not None:
            self.launch_button.configure(state="normal" if launch_allowed else "disabled")

    def _set_preview(self, text: str) -> None:
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        if text:
            self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")

    def _save_draft(self) -> None:
        name = self.name.get().strip()
        if not name:
            messagebox.showwarning("Nom requis", "Saisissez un nom pour ce brouillon.", parent=self.window)
            return
        if str(self.save_button.cget("state")) == "disabled":
            messagebox.showinfo(
                "Récapitulatif requis",
                "Préparez d'abord le récapitulatif; aucun critère n'est enregistré avant sa validation locale.",
                parent=self.window,
            )
            return
        try:
            criteria = self._build_criteria()
        except CriteriaValidationError as exc:
            self.save_button.configure(state="disabled")
            messagebox.showwarning("Critères invalides", str(exc), parent=self.window)
            return
        self.result = name, criteria
        self.window.destroy()

    def _launch_search(self) -> None:
        """Demande une confirmation explicite avant de retourner l'ordre de lancement."""
        name = self.name.get().strip()
        launch_control = self.save_button if self.launch_mode else self.launch_button
        if launch_control is None or str(launch_control.cget("state")) == "disabled":
            messagebox.showinfo(
                "Récapitulatif requis",
                "Préparez d'abord un récapitulatif valide pour le périmètre autorisé. Aucune recherche n'a été soumise.",
                parent=self.window,
            )
            return
        if not name:
            messagebox.showwarning("Nom requis", "Saisissez un nom pour cette recherche.", parent=self.window)
            return
        try:
            criteria = self._build_criteria()
            validate_first_controlled_search(criteria)
            summary = format_criteria_preview(criteria)
        except (CriteriaValidationError, SearchExecutionError) as exc:
            self.save_button.configure(state="disabled")
            messagebox.showwarning("Recherche non autorisée", str(exc), parent=self.window)
            return
        confirmed = messagebox.askyesno(
            "Confirmation explicite avant recherche réelle",
            "RÉCAPITULATIF\n\n"
            f"Nom : {name}\n{summary}\n\n"
            "En choisissant Oui, vous autorisez SIDJILY à utiliser le formulaire visible, "
            "à sélectionner les suggestions exactes puis à cliquer une seule fois sur le vrai bouton Rechercher. "
            "Les résultats structurels seront collectés et pourront être exportés.\n\n"
            "Lancer cette recherche réelle maintenant ?",
            parent=self.window,
        )
        if not confirmed:
            return
        self.result = name, criteria
        self.launch_confirmed = True
        self.window.destroy()


