"""Cycle de vie thread-safe de la session manuelle Sidjilcom."""

from __future__ import annotations

import logging
import queue
import threading
from concurrent.futures import Future
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable

from sidjily.sidjilcom.autocomplete import (
    AutocompleteObservation,
    AutocompleteResetResult,
    AutocompleteSelectionResult,
    AutocompleteTestError,
)
from sidjily.sidjilcom.browser import (
    BrowserAdapter,
    BrowserProfileInUse,
    PageDiagnostics,
    PlaywrightBrowser,
    SearchModeAnalysisError,
)
from sidjily.sidjilcom.config import SessionConfig
from sidjily.sidjilcom.selectors import PageEvidence
from sidjily.sidjilcom.criteria import SearchCriteria
from sidjily.sidjilcom.search import (
    SearchExecutionError,
    SearchObservation,
    SearchNotConfirmed,
    SearchStep,
    validate_first_controlled_search,
)


class SessionState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    WAITING_FOR_LOGIN = "waiting_for_login"
    CONNECTED = "connected"
    SESSION_EXPIRED = "session_expired"
    ERROR = "error"
    DISCONNECTING = "disconnecting"


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    state: SessionState
    message: str


@dataclass(frozen=True, slots=True)
class SessionDiagnostics:
    state: SessionState
    page: PageDiagnostics


class SessionOperationError(RuntimeError):
    """Erreur de session/navigation dont le message ne contient aucune donnée de page."""


class SessionNotConnected(SessionOperationError):
    def __init__(self) -> None:
        super().__init__("Session Sidjilcom non authentifiée. Veuillez vous connecter dans Chromium.")


class SessionExpiredError(SessionOperationError):
    def __init__(self) -> None:
        super().__init__("Votre session Sidjilcom a expiré. Veuillez vous reconnecter.")


class NavigationElementNotFound(SessionOperationError):
    def __init__(self) -> None:
        super().__init__("L'élément de navigation demandé n'a pas été identifié sur la page.")


class NavigationPageIncomplete(SessionOperationError):
    def __init__(self) -> None:
        super().__init__("La page est ouverte, mais son contenu attendu ou ses champs visibles ne sont pas détectés.")


class NavigationFailed(SessionOperationError):
    def __init__(self) -> None:
        super().__init__("Navigation impossible. Vérifiez le réseau et l'état de la page Sidjilcom.")


@dataclass(slots=True)
class _SessionCommand:
    name: str
    future: Future[Any]
    arguments: tuple[Any, ...] = ()


def classify_session(evidence: PageEvidence, *, previously_connected: bool) -> SessionState:
    """Retourne un état conservateur : aucun marqueur positif, aucun faux « connecté »."""
    if evidence.has_expired_notice or (previously_connected and evidence.has_login_form):
        return SessionState.SESSION_EXPIRED
    if (
        evidence.on_portal
        and (
            evidence.has_authenticated_marker
            or evidence.on_enterprise_search_page
            or evidence.on_dashboard_page
        )
        and not evidence.has_login_form
    ):
        return SessionState.CONNECTED
    return SessionState.WAITING_FOR_LOGIN


class SidjilcomSessionManager:
    """Ouvre un navigateur isolé et laisse l'utilisateur effectuer lui-même la connexion.

    Toute interaction Playwright est confinée à un thread dédié. Le gestionnaire ne lit
    jamais les champs de formulaire, cookies, stockage local ou mots de passe.
    """

    _MESSAGES = {
        SessionState.DISCONNECTED: "Aucune session Sidjilcom ouverte.",
        SessionState.CONNECTING: "Ouverture du navigateur SIDJILY…",
        SessionState.WAITING_FOR_LOGIN: "Connectez-vous manuellement dans la fenêtre Sidjilcom.",
        SessionState.CONNECTED: "Session Sidjilcom active.",
        SessionState.SESSION_EXPIRED: "Votre session Sidjilcom a expiré. Veuillez vous reconnecter.",
        SessionState.ERROR: "Impossible d'utiliser le navigateur Sidjilcom. Vérifiez Playwright, Chromium et votre connexion.",
        SessionState.DISCONNECTING: "Fermeture du navigateur SIDJILY…",
    }

    def __init__(
        self,
        config: SessionConfig | None = None,
        *,
        browser_factory: Callable[[], BrowserAdapter] = PlaywrightBrowser,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config or SessionConfig()
        self._browser_factory = browser_factory
        self._logger = logger or logging.getLogger("sidjily.session")
        self._lock = threading.RLock()
        self._commands: queue.Queue[str | _SessionCommand] = queue.Queue()
        self._disconnect_requested = threading.Event()
        self._thread: threading.Thread | None = None
        self._snapshot = SessionSnapshot(SessionState.DISCONNECTED, self._MESSAGES[SessionState.DISCONNECTED])
        self._previously_connected = self.config.connected_marker_path.is_file()
        self._confirmed_connected_this_run = False
        # Fenêtre Chromium : cachée hors de l'écran sauf si l'utilisateur veut la voir ou doit se connecter.
        self._show_browser = False
        self._window_shown: bool | None = None
        # Avancement de l'opération en cours : (type, actuel, total, libellé).
        self._progress: tuple[str, int, int, str] | None = None

    @property
    def snapshot(self) -> SessionSnapshot:
        with self._lock:
            return self._snapshot

    @property
    def progress(self) -> tuple[str, int, int, str] | None:
        with self._lock:
            return self._progress

    def report_progress(self, kind: str, current: int, total: int, label: str) -> None:
        with self._lock:
            self._progress = (kind, int(current), int(total), str(label))

    def clear_progress(self) -> None:
        with self._lock:
            self._progress = None

    def set_browser_visible(self, visible: bool) -> None:
        """Préférence « Afficher Chromium » : appliquée tout de suite si le navigateur est ouvert."""
        with self._lock:
            self._show_browser = bool(visible)
            if self._thread is not None and self._thread.is_alive():
                self._commands.put("window")

    def _apply_window(self, browser: BrowserAdapter) -> None:
        setter = getattr(browser, "set_window_visible", None)
        if setter is None:
            return
        state = self.snapshot.state
        # La connexion se fait toujours dans une fenêtre visible.
        wanted = self._show_browser or state in (
            SessionState.WAITING_FOR_LOGIN, SessionState.SESSION_EXPIRED, SessionState.CONNECTING,
        )
        if wanted == self._window_shown:
            return
        try:
            setter(wanted)
            self._window_shown = wanted
        except Exception as exc:
            self._logger.warning("Fenêtre Chromium non déplacée (type=%s).", type(exc).__name__)

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def connect(self) -> None:
        """Ouvre le profil dédié; une session déjà ouverte n'est jamais doublée."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if self._snapshot.state == SessionState.SESSION_EXPIRED:
                    self._commands.put("verify")
                return
            self._cancel_queued_operations()
            while True:
                try:
                    self._commands.get_nowait()
                except queue.Empty:
                    break
            self._disconnect_requested.clear()
            self._previously_connected = self.config.connected_marker_path.is_file()
            self._confirmed_connected_this_run = False
            self._set_state_locked(SessionState.CONNECTING)
            self._thread = threading.Thread(
                target=self._run_browser,
                name="sidjily-sidjilcom-session",
                daemon=True,
            )
            self._thread.start()

    def verify_session(self) -> None:
        """Demande un contrôle immédiat, sans démarrer de navigateur caché."""
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                return
            self._commands.put("verify")

    def go_home(self) -> Future[SessionDiagnostics]:
        """Revenir à l'accueil Sidjilcom dans le navigateur actif."""
        return self._submit_operation("home")

    def open_dashboard(self) -> Future[SessionDiagnostics]:
        """Ouvrir le tableau de bord des abonnés, sans lancer d'action métier."""
        return self._submit_operation("dashboard")

    def open_enterprise_search(self) -> Future[SessionDiagnostics]:
        """Ouvrir « Trouver une entreprise »; aucun formulaire n'est soumis."""
        return self._submit_operation("enterprise_search")

    def diagnose_page(self) -> Future[SessionDiagnostics]:
        """Récupérer des métadonnées non sensibles de la page courante."""
        return self._submit_operation("diagnostics")

    def diagnose_search_modes(self) -> Future[SessionDiagnostics]:
        """Analyser les deux formulaires sans saisir ni soumettre de critères."""
        return self._submit_operation("search_modes")

    def diagnose_search_results(self) -> Future[SearchObservation]:
        """Observe en lecture seule la structure du résultat affiché, sans relancer la recherche."""
        return self._submit_operation("diagnose_search_results", require_connected=True)

    def diagnose_real_search_form(self, stage: str) -> Future[SessionDiagnostics]:
        """Capturer la structure du formulaire courant, strictement en lecture seule."""
        return self._submit_operation("real_form_diagnostic", stage, require_connected=True)

    def prepare_autocomplete_test(self, field_id: str, query: str) -> Future[AutocompleteObservation]:
        """Taper une valeur de test et inspecter les suggestions; aucune recherche n'est lancée."""
        return self._submit_operation("autocomplete_prepare", field_id, query, require_connected=True)

    def execute_search(
        self,
        criteria: SearchCriteria,
        *,
        confirmed: bool,
        on_step: Any = None,
        on_pre_submit: Any = None,
        split_periods: bool = False,
    ) -> Future[SearchObservation]:
        """Exécute une recherche uniquement après confirmation UI explicite."""
        future: Future[SearchObservation] = Future()
        if confirmed is not True:
            future.set_exception(SearchNotConfirmed())
            return future
        try:
            validate_first_controlled_search(criteria)
        except SearchExecutionError as exc:
            future.set_exception(exc)
            return future
        return self._submit_operation(
            "execute_search", criteria, on_step, on_pre_submit, split_periods, require_connected=True
        )

    def select_autocomplete_suggestion(
        self, token: str, suggestion_index: int
    ) -> Future[AutocompleteSelectionResult]:
        """Sélectionner une option observée puis s'arrêter sans soumettre le formulaire."""
        return self._submit_operation("autocomplete_select", token, suggestion_index, require_connected=True)

    def collect_result_pages(self, max_pages: int = 50) -> Future[list[SearchObservation]]:
        """Parcourt les pages de résultats suivantes déjà affichées, sans nouvelle soumission."""
        return self._submit_operation("collect_result_pages", max_pages, require_connected=True)

    def read_enterprise_details(self, items: list[tuple[str, str]]) -> Future[list[dict[str, object]]]:
        """Ouvre et lit les fiches entreprise demandées (clé de résultat, lien assaini)."""
        return self._submit_operation("read_enterprise_details", list(items), require_connected=True)

    def capture_search_controls(self) -> Future[dict[str, dict[str, object]]]:
        """Relève les listes et types de contrôles des deux formulaires, sans saisie ni soumission."""
        return self._submit_operation("capture_search_controls", require_connected=True)

    def reset_autocomplete_test(self, token: str) -> Future[AutocompleteResetResult]:
        """Effacer explicitement la valeur temporaire du champ de test."""
        return self._submit_operation("autocomplete_reset", token, require_connected=True)

    def _submit_operation(self, name: str, *arguments: Any, require_connected: bool = False) -> Future[Any]:
        future: Future[Any] = Future()
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                future.set_exception(SessionOperationError("Ouvrez d'abord Sidjilcom dans le navigateur SIDJILY."))
            elif self._snapshot.state in (SessionState.DISCONNECTING, SessionState.ERROR):
                future.set_exception(SessionOperationError("Le navigateur Sidjilcom n'est pas disponible."))
            elif require_connected and self._snapshot.state != SessionState.CONNECTED:
                future.set_exception(SessionNotConnected())
            else:
                self._commands.put(_SessionCommand(name, future, tuple(arguments)))
        return future

    def disconnect(self) -> None:
        """Ferme le contexte Chromium en conservant sur disque le profil SIDJILY."""
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._set_state_locked(SessionState.DISCONNECTED)
                return
            self._disconnect_requested.set()
            self._set_state_locked(SessionState.DISCONNECTING)
            self._commands.put("disconnect")

    def close(self, timeout: float = 8.0) -> bool:
        """Demande une fermeture propre et attend au plus `timeout` secondes."""
        self.disconnect()
        with self._lock:
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(timeout, 0.0))
        return not self.is_running

    def _cancel_queued_operations(self) -> None:
        while True:
            try:
                pending = self._commands.get_nowait()
            except queue.Empty:
                return
            if isinstance(pending, _SessionCommand) and not pending.future.done():
                pending.future.set_exception(SessionOperationError("Session fermée avant la fin de l'opération."))

    def _run_browser(self) -> None:
        browser: BrowserAdapter | None = None
        failure: Exception | None = None
        try:
            browser = self._browser_factory()
            self._window_shown = None
            if hasattr(browser, "progress_callback"):
                browser.progress_callback = self.report_progress
            if hasattr(browser, "start_hidden"):
                # Déjà connecté auparavant et fenêtre non demandée : Chromium démarre hors de l'écran.
                browser.start_hidden = self._previously_connected and not self._show_browser
                if browser.start_hidden:
                    self._window_shown = False
            browser.open(self.config)
            # Vérifier automatiquement une route qui exige réellement la session: la page
            # revient sur le formulaire après connexion, ou redirige vers login si nécessaire.
            browser.probe_authenticated_route(self.config)
            self._check_page(browser)
            self._apply_window(browser)
            while not self._disconnect_requested.is_set():
                try:
                    command = self._commands.get(timeout=self.config.poll_interval_seconds)
                except queue.Empty:
                    command = "poll"
                if command == "disconnect" or self._disconnect_requested.is_set():
                    break
                if isinstance(command, _SessionCommand):
                    self._execute_command(browser, command)
                elif command in ("poll", "verify"):
                    self._check_page(browser)
                self._apply_window(browser)
        except Exception as exc:  # détails volontairement exclus des logs et de l'interface
            failure = exc
            if not self._disconnect_requested.is_set():
                if isinstance(exc, BrowserProfileInUse):
                    self._set_state(
                        SessionState.ERROR,
                        "Le navigateur SIDJILY est déjà ouvert par une autre instance de SIDJILY. "
                        "Fermez l'autre fenêtre SIDJILY (ou son Chromium) puis réessayez.",
                    )
                elif isinstance(exc, ModuleNotFoundError) and exc.name == "playwright":
                    self._set_state(SessionState.ERROR, "Playwright n'est pas installé. Réinstallez SIDJILY avec ses dépendances.")
                else:
                    self._logger.error("Échec de session navigateur (type=%s).", type(exc).__name__)
                    self._set_state(SessionState.ERROR)
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception as exc:
                    self._logger.error("Échec de fermeture du navigateur (type=%s).", type(exc).__name__)
                    if failure is None and not self._disconnect_requested.is_set():
                        self._set_state(SessionState.ERROR)
            self._cancel_queued_operations()
            with self._lock:
                if self._disconnect_requested.is_set():
                    self._previously_connected = False
                    self._confirmed_connected_this_run = False
                    self._set_state_locked(SessionState.DISCONNECTED)
                if self._thread is threading.current_thread():
                    self._thread = None

    def _execute_command(self, browser: BrowserAdapter, command: _SessionCommand) -> None:
        try:
            if command.name == "real_form_diagnostic":
                if self.snapshot.state != SessionState.CONNECTED:
                    raise SessionNotConnected()
                page = browser.diagnose_real_search_form(self.config, *command.arguments)
                evidence = browser.inspect(self.config)
                state = self._classify_evidence(evidence)
                self._record_session_state(state)
                if state == SessionState.SESSION_EXPIRED:
                    raise SessionExpiredError()
                if state != SessionState.CONNECTED:
                    raise SessionNotConnected()
                if not command.future.done():
                    command.future.set_result(SessionDiagnostics(state=state, page=page))
                return

            if command.name.startswith("autocomplete_"):
                if self.snapshot.state != SessionState.CONNECTED:
                    raise SessionNotConnected()
                if command.name == "autocomplete_prepare":
                    result = browser.prepare_autocomplete_test(self.config, *command.arguments)
                elif command.name == "autocomplete_select":
                    result = browser.select_autocomplete_suggestion(self.config, *command.arguments)
                elif command.name == "autocomplete_reset":
                    result = browser.reset_autocomplete_test(self.config, *command.arguments)
                else:
                    raise SessionOperationError("Commande autocomplete inconnue.")
                if not command.future.done():
                    command.future.set_result(result)
                return

            if command.name == "diagnose_search_results":
                if self.snapshot.state != SessionState.CONNECTED:
                    raise SessionNotConnected()
                result = browser.diagnose_search_results(self.config)
                if not command.future.done():
                    command.future.set_result(result)
                return

            if command.name == "execute_search":
                if self.snapshot.state != SessionState.CONNECTED:
                    raise SessionNotConnected()
                criteria, on_step, on_pre_submit, split_periods = command.arguments
                kwargs = {"split_periods": True} if split_periods else {}
                result = browser.execute_search(
                    self.config, criteria, confirmed=True, on_step=on_step,
                    on_pre_submit=on_pre_submit, **kwargs,
                )
                if not command.future.done():
                    command.future.set_result(result)
                return

            if command.name in ("collect_result_pages", "capture_search_controls", "read_enterprise_details"):
                if self.snapshot.state != SessionState.CONNECTED:
                    raise SessionNotConnected()
                if command.name == "collect_result_pages":
                    (max_pages,) = command.arguments
                    result = browser.collect_result_pages(self.config, max_pages)
                elif command.name == "read_enterprise_details":
                    (items,) = command.arguments
                    result = browser.read_enterprise_details(self.config, items)
                else:
                    result = browser.capture_search_controls(self.config)
                if not command.future.done():
                    command.future.set_result(result)
                return

            if command.name == "home":
                browser.go_home(self.config)
            elif command.name == "dashboard":
                browser.navigate_to_dashboard(self.config)
            elif command.name == "enterprise_search":
                browser.navigate_to_enterprise_search(self.config)
            elif command.name not in {"diagnostics", "search_modes"}:
                raise SessionOperationError("Commande de navigation inconnue.")

            evidence = browser.inspect(self.config)
            state = self._classify_evidence(evidence)
            self._record_session_state(state)
            protected_navigation = command.name in ("dashboard", "enterprise_search")
            if protected_navigation and state == SessionState.SESSION_EXPIRED:
                raise SessionExpiredError()
            if command.name == "search_modes":
                if state == SessionState.SESSION_EXPIRED:
                    raise SessionExpiredError()
                if state != SessionState.CONNECTED:
                    # Vérifier une dernière fois la route protégée au moment de l'analyse;
                    # le navigateur reste visible et toute connexion reste manuelle.
                    browser.probe_authenticated_route(self.config)
                    evidence = browser.inspect(self.config)
                    state = self._classify_evidence(evidence)
                    self._record_session_state(state)
                    if state == SessionState.SESSION_EXPIRED:
                        raise SessionExpiredError()
                    if state != SessionState.CONNECTED:
                        raise SessionNotConnected()

                page = browser.diagnostics(self.config)
                if page.section != "Trouver une entreprise":
                    browser.navigate_to_enterprise_search(self.config)
                    evidence = browser.inspect(self.config)
                    state = self._classify_evidence(evidence)
                    self._record_session_state(state)
                    if state == SessionState.SESSION_EXPIRED:
                        raise SessionExpiredError()
                    if state != SessionState.CONNECTED:
                        raise SessionNotConnected()
                    page = browser.diagnostics(self.config)
                    if page.section != "Trouver une entreprise":
                        raise NavigationElementNotFound()
                else:
                    page = None
            else:
                page = browser.diagnostics(self.config)

            expected_section = {
                "dashboard": "Tableau de bord",
                "enterprise_search": "Trouver une entreprise",
            }.get(command.name)
            if protected_navigation and state != SessionState.CONNECTED:
                if page is not None and page.section == expected_section:
                    raise NavigationPageIncomplete()
                raise SessionNotConnected()
            if protected_navigation and page is not None and page.section != expected_section:
                raise NavigationElementNotFound()
            # L'ouverture du préparateur SIDJILY dépend de la navigation et de la session,
            # pas de la détection DOM des champs du site. Les champs peuvent ne pas être
            # exposés par le diagnostic sans que la route de recherche soit inaccessible.
            if command.name == "search_modes":
                page = browser.diagnose_search_modes(self.config)
                after_state = self._classify_evidence(browser.inspect(self.config))
                self._record_session_state(after_state)
                if after_state == SessionState.SESSION_EXPIRED:
                    raise SessionExpiredError()
                if after_state != SessionState.CONNECTED:
                    raise SessionNotConnected()
                state = after_state
            if not command.future.done():
                command.future.set_result(SessionDiagnostics(state=state, page=page))
        except SearchExecutionError as exc:
            if getattr(exc, "code", "") == "session_expired":
                self._set_state(SessionState.SESSION_EXPIRED)
            if not command.future.done():
                command.future.set_exception(exc)
        except SessionOperationError as exc:
            if not command.future.done():
                command.future.set_exception(exc)
        except AutocompleteTestError as exc:
            if not command.future.done():
                command.future.set_exception(SessionOperationError(str(exc)))
        except SearchModeAnalysisError as exc:
            if not command.future.done():
                command.future.set_exception(SessionOperationError(str(exc)))
        except Exception as exc:
            # Les URL, messages de page et détails d'erreur peuvent contenir des données privées.
            self._logger.error("Échec de navigation Sidjilcom (type=%s).", type(exc).__name__)
            self._set_state(
                SessionState.ERROR,
                "Navigation impossible. Vérifiez le réseau et l'état de la page Sidjilcom.",
            )
            if not command.future.done():
                command.future.set_exception(NavigationFailed())

    def _check_page(self, browser: BrowserAdapter) -> None:
        self._record_session_state(self._classify_evidence(browser.inspect(self.config)))

    def _record_session_state(self, state: SessionState) -> None:
        newly_connected = False
        with self._lock:
            if state == SessionState.CONNECTED:
                newly_connected = not self._previously_connected
                self._previously_connected = True
        if newly_connected:
            self._persist_connected_marker()
        self._set_state(state)

    def _classify_evidence(self, evidence: PageEvidence) -> SessionState:
        with self._lock:
            state = classify_session(evidence, previously_connected=self._previously_connected)
            if state == SessionState.CONNECTED:
                self._confirmed_connected_this_run = True
            elif state == SessionState.SESSION_EXPIRED or not evidence.on_portal:
                self._confirmed_connected_this_run = False
            elif (
                state == SessionState.WAITING_FOR_LOGIN
                and self._confirmed_connected_this_run
                and not evidence.has_login_form
                and not evidence.has_expired_notice
            ):
                # Une page publique sans marqueur de menu ne doit pas annuler une confirmation
                # faite dans cette exécution; login/expiration explicites restent prioritaires.
                return SessionState.CONNECTED
            return state

    def _persist_connected_marker(self) -> None:
        marker = self.config.connected_marker_path
        try:
            marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            marker.touch(mode=0o600, exist_ok=True)
        except OSError as exc:
            self._logger.warning("Indicateur de session non persistant (type=%s).", type(exc).__name__)

    def _set_state(self, state: SessionState, message: str | None = None) -> None:
        with self._lock:
            self._set_state_locked(state, message)

    def _set_state_locked(self, state: SessionState, message: str | None = None) -> None:
        old_state = self._snapshot.state
        self._snapshot = SessionSnapshot(state, message or self._MESSAGES[state])
        if state != old_state:
            # Ne jamais journaliser l'URL, le texte de page, le profil ou les données de compte.
            self._logger.info("État de session Sidjilcom : %s", state.value)
