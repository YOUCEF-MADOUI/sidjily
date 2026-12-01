"""Réplique locale du portail Sidjilcom pour les tests de bout en bout.

Les pages sont servies par interception Playwright sous l'hôte officiel, sans réseau.
La structure suit les relevés réels documentés (formulaire POST dans le portlet
RechercheDetailleePortlet, suffixes de noms, autocomplétion YUI, liens de mode).
Les données d'entreprise sont fictives.
"""

from __future__ import annotations

import html
import os
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

from sidjily.sidjilcom.autocomplete import AutocompleteTester
from sidjily.sidjilcom.autocomplete_playwright import PlaywrightAutocompleteDriver
from sidjily.sidjilcom.browser import PlaywrightBrowser
from sidjily.sidjilcom.config import SessionConfig
from sidjily.sidjilcom.selectors import DEFAULT_ENTERPRISE_SEARCH_ROUTE, SEARCH_MODE_PORTLET_MARKER

HOST = "https://sidjilcom.cnrc.dz"
NS = f"_{SEARCH_MODE_PORTLET_MARKER}_"
PAGE_SIZE = 10

WILAYAS = ["34000 : BORDJ BOU ARRERIDJ", "34100 : RAS EL OUED", "16000 : ALGER", "31000 : ORAN"]
ACTIVITES = ["442102 : COMMERCE DE GROS DE FRUITS", "442103 : COMMERCE DE GROS DE LEGUMES"]
NATIONALITES = ["ALGERIENNE", "FRANCAISE", "TUNISIENNE"]
FORMES = ["SARL", "EURL", "SPA", "SNC"]
SECTEURS = ["Commerce", "Industrie", "Services"]


@dataclass
class Company:
    ident: int
    rc: str
    name: str
    forme: str
    wilaya: str
    activite: str
    nif: str
    adresse: str
    date_immat: str = "2010-01-01"


def _companies() -> list[Company]:
    rows = []
    for index in range(1, 24):
        rows.append(Company(
            ident=index,
            rc=f"34/00-{100000 + index:07d} B 19",
            name=f"{'AUTHENTIQUE ' if index == 1 else ''}SOCIETE {index:02d}",
            forme=FORMES[index % 2],
            wilaya=WILAYAS[0],
            activite=ACTIVITES[0],
            nif=f"0003400{index:08d}",
            adresse=f"{index} rue des Jardins, Bordj Bou Arreridj",
            # Inscriptions réparties de 1992 à 2026 pour le découpage par périodes.
            date_immat=(date(2026, 6, 1) - timedelta(days=index * 540)).isoformat(),
        ))
    rows.append(Company(99, "16/00-0999999 B 20", "AUTRE SPA", "SPA", WILAYAS[2], ACTIVITES[1],
                        "000160000000099", "Alger centre"))
    return rows


@dataclass
class PortalState:
    companies: list[Company] = field(default_factory=_companies)
    last_criteria: dict[str, str] = field(default_factory=dict)
    submissions: list[dict[str, str]] = field(default_factory=list)
    # Variante réaliste : l'option par défaut d'une liste porte une valeur non vide.
    secteur_placeholder_value: str = "0"
    date_input_type: str = "date"
    detail_links: bool = True
    # « action » : comme le portail réel, menu Details → get_detailpm('ID') ouvre la fiche dans un onglet.
    detail_style: str = "action"
    # Portail réel : get_detailpm('ID') en personne morale, get_details('ID') en personne physique.
    detail_function: str = "get_detailpm"
    session_expired: bool = False
    autocomplete_init_delay_ms: int = 0
    # Portail réel : la navigation lancée par le clic sur une carte de mode démarre après coup.
    mode_navigation_delay_ms: int = 0
    # Portail réel : après chargement, le JavaScript reconstruit encore la zone des cartes de mode.
    cards_rerender_count: int = 0
    # Portail réel : la réponse à « Rechercher » arrive en AJAX après 10 à 45 s.
    results_delay_ms: int = 0
    # Portail réel : au-delà de 300 lignes, refus « Résultat de la Recherche Trop Grand ».
    max_results: int = 300
    last_page_html: str = ""


_AUTOCOMPLETE_JS = """
// Portail réel : YUI ajoute classe et attributs d'autocomplétion après l'affichage du formulaire.
setTimeout(() => document.querySelectorAll('input[data-autocomplete]').forEach(input => {
  input.classList.add('yui3-aclist-input');
  input.setAttribute('aria-autocomplete', 'list');
  const source = JSON.parse(input.dataset.source);
  const box = document.getElementById(input.getAttribute('aria-controls'));
  const list = box.querySelector('ul');
  input.addEventListener('input', () => {
    const query = input.value.trim().toUpperCase();
    list.innerHTML = '';
    const hits = query.length < 2 ? [] : source.filter(item => item.toUpperCase().includes(query));
    hits.forEach(text => {
      const li = document.createElement('li');
      li.className = 'yui3-aclist-item';
      li.setAttribute('role', 'option');
      li.textContent = text;
      li.addEventListener('mousedown', event => {
        event.preventDefault();
        input.value = text;
        box.classList.add('yui3-aclist-hidden');
        box.style.display = 'none';
        input.setAttribute('aria-expanded', 'false');
      });
      list.appendChild(li);
    });
    const show = hits.length > 0;
    box.style.display = show ? 'block' : 'none';
    input.setAttribute('aria-expanded', show ? 'true' : 'false');
  });
}), AUTOCOMPLETE_INIT_DELAY_MS);
window.YUI = function () {};
"""


def _page(title: str, body: str, *, logged_in: bool = True) -> str:
    signout = '<a href="/c/portal/logout">Déconnexion</a>' if logged_in else ""
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:sans-serif}} .yui3-aclist{{position:absolute;background:#fff;border:1px solid #999}}
label{{display:inline-block;width:220px}} .row{{margin:4px}}</style></head>
<body><header><nav><a href="/">Accueil</a> <a href="{DEFAULT_ENTERPRISE_SEARCH_ROUTE}">Trouver une entreprise</a>
<a href="/group/sidjilcom/mon-tableau-de-bord">Nos abonnés / tableau de bord</a> {signout}</nav></header>
<main>{body}</main></body></html>"""


def _text(name: str, label: str, suffix: str) -> str:
    return (f'<div class="row"><label for="{NS}{suffix}">{label}</label>'
            f'<input type="text" id="{NS}{suffix}" name="{NS}{suffix}" value=""></div>')


def _autocomplete(label: str, suffix: str, source: list[str]) -> str:
    import json
    data = html.escape(json.dumps(source), quote=True)
    return (f'<div class="row"><label for="{NS}{suffix}">{label}</label>'
            f'<input type="text" id="{NS}{suffix}" name="{NS}{suffix}" value="" autocomplete="off" '
            f'class="field" data-autocomplete="1" aria-expanded="false" '
            f'aria-controls="{NS}{suffix}_aclist" data-source="{data}">'
            f'<div id="{NS}{suffix}_aclist" class="yui3-aclist" style="display:none">'
            f'<ul class="yui3-aclist-list" role="listbox"></ul></div></div>')


def _select(label: str, suffix: str, options: list[str], placeholder_value: str = "") -> str:
    items = f'<option value="{placeholder_value}">--Selectionnez--</option>' + "".join(
        f'<option value="{index + 1}">{html.escape(text)}</option>' for index, text in enumerate(options)
    )
    return (f'<div class="row"><label for="{NS}{suffix}">{label}</label>'
            f'<select id="{NS}{suffix}" name="{NS}{suffix}">{items}</select></div>')


def _radio(label: str, suffix: str, options: list[str]) -> str:
    items = "".join(
        f'<label><input type="radio" id="{NS}{suffix}" name="{NS}{suffix}" value="{1 - index}">'
        f'{html.escape(text)}</label>'
        for index, text in enumerate(options)
    )
    return f'<div class="row"><span>{label}</span>{items}</div>'


def _date(label: str, suffix: str, input_type: str) -> str:
    return (f'<div class="row"><label for="{NS}{suffix}">{label}</label>'
            f'<input type="{input_type}" id="{NS}{suffix}" name="{NS}{suffix}" value=""></div>')


def search_form(state: PortalState, mode: str) -> str:
    common = [
        '<fieldset><legend>Numéro d\'inscription</legend>',
        _text("", "nrc1", "nrc1"),
        _select("nrc2", "nrc2", ["A", "B"]),
        _text("", "nrc3", "nrc3"),
        _text("", "nrc4", "nrc4"),
        _select("nrc5", "nrc5", ["19", "20", "21"]),
        "</fieldset>",
        _autocomplete("Commune/Wilaya d'inscription", "wilcom", WILAYAS),
        _select("Secteur d'activité", "secteur", SECTEURS, state.secteur_placeholder_value),
        _autocomplete("Activité", "activite", ACTIVITES),
        _date("Date d'inscription du", "deb_immat", state.date_input_type),
        _date("au", "fin_immat", state.date_input_type),
        # Portail réel : boutons radio (deux <input> de même id/nom), pas des listes.
        _radio("Conformité RC", "CRCE", ["Oui", "Non"]),
        _radio("État commerçant", "etat_commercant", ["Actif", "Radié"]),
    ]
    if mode == "morale":
        specific = [
            _text("", "Raison Sociale / Nom commercial", "raison_social"),
            _select("Forme Juridique", "forme_juridi", FORMES),
            _text("", "Nom / Prénom du dirigeant", "nom_prenom_assoc"),
            _date("Date de naissance", "d_naiss", state.date_input_type),
            f'<div class="row"><label for="{NS}presume">Présumé</label>'
            f'<input type="checkbox" id="{NS}presume" name="{NS}presume"></div>',
            _autocomplete("Nationalité", "nation", NATIONALITES),
            _select("Qualité", "qualite_associe", ["Gérant", "Associé"]),
        ]
    else:
        specific = [
            _text("", "Nom", "nom"),
            _text("", "Prénom", "prenom"),
            _text("", "Nom commercial", "nom_com"),
            _date("Date de naissance", "d_naiss", state.date_input_type),
            f'<div class="row"><label for="{NS}presume">Présumé</label>'
            f'<input type="checkbox" id="{NS}presume" name="{NS}presume"></div>',
            _autocomplete("Nationalité", "nation", NATIONALITES),
        ]
    action = f"{DEFAULT_ENTERPRISE_SEARCH_ROUTE}?p_p_id={SEARCH_MODE_PORTLET_MARKER}&p_p_lifecycle=1&p_auth=ABCDEF"
    return (f'<form method="post" action="{html.escape(action)}" id="{NS}fm" name="{NS}fm">'
            f'<input type="hidden" name="{NS}mode" value="{mode}">'
            + "".join(common + specific)
            + '<div class="row"><button type="submit" class="btn btn-primary">Rechercher</button>'
              '<button type="reset" class="btn">Réinitialiser</button></div></form>')


# Bandeau d'aide du portail réel : role="alert" alors qu'il ne signale aucune erreur.
INTRO_ALERT = (
    '<div class="alert alert-info" role="alert">Cette fonctionnalité vous permet d’effectuer des recherches '
    'dans la banque de données nationale des entreprises (Commerçant personne physique et morale) au moyen '
    'de différents critères, tel que : N° RC, raison sociale, activité, commune ou wilaya d’inscription. '
    'En cas d’erreur de saisie, utilisez Nouvelle recherche.</div>'
)


def _rerender_cards_js(state: PortalState) -> str:
    """Reconstruit plusieurs fois la zone des cartes juste après le chargement (nouveau conteneur)."""
    if not state.cards_rerender_count:
        return ""
    return f"""
(() => {{
  let left = {state.cards_rerender_count};
  const rebuild = () => {{
    const nav = document.querySelector('.nav-modes');
    if (!nav || left-- <= 0) return;
    const wrap = document.createElement('div');
    wrap.className = 'nav-modes-wrap';
    nav.parentNode.insertBefore(wrap, nav);
    wrap.appendChild(nav.cloneNode(true));
    nav.remove();
    setTimeout(rebuild, 40);
  }};
  setTimeout(rebuild, 40);
}})();
"""


def _delayed_mode_js(state: PortalState) -> str:
    if not state.mode_navigation_delay_ms:
        return ""
    return f"""
document.querySelectorAll('.nav-modes a').forEach(link => link.addEventListener('click', event => {{
  event.preventDefault();
  setTimeout(() => {{ location.href = link.href; }}, {state.mode_navigation_delay_ms});
}}));
"""


def _ajax_submit_js(state: PortalState) -> str:
    """Comme le portail réel : « Rechercher » envoie un POST en AJAX puis remplace la page."""
    if not state.results_delay_ms:
        return ""
    return f"""
document.querySelectorAll('form[method=post]').forEach(form => form.addEventListener('submit', event => {{
  event.preventDefault();
  const body = new URLSearchParams(new FormData(form));
  setTimeout(() => fetch(form.action, {{method: 'POST', body}}).then(r => r.text()).then(html => {{
    document.open(); document.write(html); document.close();
  }}), {state.results_delay_ms});
}}));
"""


def search_page(state: PortalState, mode: str | None, results_html: str = "") -> str:
    # Portail réel : les cartes de mode ne s'affichent que tant qu'aucun formulaire n'est choisi.
    links = "" if mode else (
        f'<div class="nav-modes"><a href="{DEFAULT_ENTERPRISE_SEARCH_ROUTE}?{NS}mode=physique">PERSONNES PHYSIQUES</a> '
        f'<a href="{DEFAULT_ENTERPRISE_SEARCH_ROUTE}?{NS}mode=morale">PERSONNES MORALES</a></div>'
    )
    form = search_form(state, mode) if mode else "<p>Choisissez un type de personne.</p>"
    body = (f'<section id="p_p_id{NS}" class="portlet-boundary portlet-boundary{NS}">'
            f'<h2 class="portlet-title">Recherche Commerçant</h2>{INTRO_ALERT}{links}{form}{results_html}</section>'
            f'<script>{_AUTOCOMPLETE_JS.replace("AUTOCOMPLETE_INIT_DELAY_MS", str(state.autocomplete_init_delay_ms))}'
            f'{_DETAIL_ACTION_JS}{_ajax_submit_js(state)}{_delayed_mode_js(state)}{_rerender_cards_js(state)}</script>')
    return _page("Recherche Commerçant - Sidjilcom", body)


def _matches(company: Company, criteria: dict[str, str]) -> bool:
    def value(suffix: str) -> str:
        return criteria.get(f"{NS}{suffix}", "").strip()
    if value("raison_social") and value("raison_social").upper() not in company.name:
        return False
    if value("wilcom") and value("wilcom") != company.wilaya:
        return False
    if value("activite") and value("activite") != company.activite:
        return False
    if value("deb_immat") and company.date_immat < value("deb_immat"):
        return False
    if value("fin_immat") and company.date_immat > value("fin_immat"):
        return False
    forme = value("forme_juridi")
    if forme and forme.isdigit() and FORMES[int(forme) - 1] != company.forme:
        return False
    return True


def results_html(state: PortalState, page: int) -> str:
    hits = [company for company in state.companies if _matches(company, state.last_criteria)]
    if len(hits) > state.max_results:
        return ('<div class="alert alert-danger" role="alert"><strong>Erreur:</strong>'
                'Résultat de la Recherche Trop Grand ! Veuillez Affiner Votre Recherche</div>')
    if not hits:
        return ('<div class="alert alert-dismissible alert-danger" role="alert">Fin <strong>Erreur:</strong>'
                "il n'y a pas de résultat pour les critères sélectionnés.</div>"
                '<div class="alert alert-danger fade alert-dismissible show" role="alert"><strong>Erreur:</strong>'
                "Votre requête n'a pas abouti.</div>")
    pages = (len(hits) + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(1, min(page, pages))
    rows = []
    for company in hits[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]:
        if not state.detail_links:
            link = '<a href="javascript:;" onclick="void(0)">Détail</a>'
        elif state.detail_style == "action":
            link = (f'<div class="dropdown"><button class="btn btn-secondary dropdown-toggle" type="button">Details</button>'
                    f'<div class="dropdown-menu" style="display:none">'
                    f'<a class="dropdown-item" onclick="{state.detail_function}(\'{detail_id(company)}\')"><span>Details</span></a>'
                    f'<a class="dropdown-item grisee" onclick="goToAbonnement()"><span>BOAL</span></a></div></div>')
        else:
            link = f'<a href="{DEFAULT_ENTERPRISE_SEARCH_ROUTE}/-/fiche/{company.ident}?p_auth=XYZ987&jsessionid=S1">Détail</a>'
        rows.append(
            f"<tr><td>{html.escape(company.rc)}</td><td>{html.escape(company.name)}</td>"
            f"<td>{company.forme}</td><td>{html.escape(company.wilaya)}</td><td>{link}</td></tr>"
        )
    def nav(label: str, target: int, enabled: bool) -> str:
        href = f"{DEFAULT_ENTERPRISE_SEARCH_ROUTE}?{NS}cur={target}" if enabled else "javascript:;"
        return f'<li class="{"" if enabled else "disabled"}"><a href="{href}">{label}</a></li>'
    pagination = (
        f'<div class="lfr-pagination"><span class="lfr-icon-menu-text">Page {page} de {pages}</span>'
        f'<ul class="pagination">{nav("Précédent", page - 1, page > 1)}{nav("Suivant", page + 1, page < pages)}</ul></div>'
        if pages > 1 else ""
    )
    first, last = (page - 1) * PAGE_SIZE + 1, min(page * PAGE_SIZE, len(hits))
    # Compteur tel qu'affiché par le portail réel (pas de « N résultats »).
    return (f'<small class="search-results">Affichage des résultats {first} - {last} parmi {len(hits)}.</small>'
            '<table class="table"><thead><tr><th>N° RC</th><th>Raison sociale</th><th>Forme juridique</th>'
            f'<th>Wilaya</th><th>Action</th></tr></thead><tbody>{"".join(rows)}</tbody></table>{pagination}')


def detail_id(company: Company) -> str:
    return f"34B{company.ident:011d}"


_DETAIL_ACTION_JS = """
document.querySelectorAll('.dropdown-toggle').forEach(button => button.addEventListener('click', () => {
  const menu = button.parentElement.querySelector('.dropdown-menu');
  menu.style.display = menu.style.display === 'none' ? 'block' : 'none';
}));
function goToAbonnement() {}
function get_details(id) { return get_detailpm(id); }
function get_detailpm(id) {
  // Portail réel : requête AJAX puis ouverture de la fiche dans un nouvel onglet.
  setTimeout(() => window.open('""" + DEFAULT_ENTERPRISE_SEARCH_ROUTE + """/-/fiche/' + id), 800);
}
"""


def _pair(label: str, value: str) -> str:
    return (f'<div class="row"><div class="col-md-6 col-sm-12"><div class="row">'
            f'<div class="col-md-6 col-sm-12"><label>{html.escape(label)}</label></div>'
            f'<div class="col-md-6 col-sm-12"><label>{html.escape(value)}</label></div></div></div></div>')


def _tab_table(pane_id: str, headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{html.escape(header)}</th>" for header in headers)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return (f'<div id="{pane_id}" class="tab-pane" style="display:none"><table class="table">'
            f'<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')


def detail_page_real(company: Company) -> str:
    """Fiche telle que l'affiche le portail réel : onglets et colonnes libellé | valeur."""
    body = ('<h2 class="hide-accessible-x">Navigation</h2>'
            '<div class="rech-nav-container"><ul class="nav nav-tabs">'
            '<li class="nav-item"><a class="nav-link active" href="#tab_0">Société</a></li>'
            '<li class="nav-item"><a class="nav-link" href="#tab_1">Activité Exercée</a></li>'
            '<li class="nav-item"><a class="nav-link" href="#tab_2">Associes Physiques</a></li>'
            '<li class="nav-item"><a class="nav-link" href="#tab_4">Modifications</a></li></ul></div>'
            '<div class="tab-content"><div id="tab_0" class="tab-pane active"><fieldset>'
            '<div class="tecket"><span>Information Société</span></div>'
            + _pair("Numéro d'inscription", company.rc)
            + _pair("Raison Sociale / Nom commercial", company.name)
            + _pair("NIF", company.nif)
            + _pair("Forme Juridique", company.forme)
            + _pair("Adresse", company.adresse)
            + _pair("Fax", "").replace("<label></label>", "")
            + '<hr class="red-line"><div class="tecket"><span>Local commercial</span></div>'
            + _pair("Adresse", "Zone d'activité, lot 7")
            + '<div class="row"><div class="col-md-3"><label>Nom commercial</label></div>'
              f'<div class="col-md-3"><label>{html.escape(company.name)}</label></div>'
              '<div class="col-md-3"><label>Date début expoiltation :</label></div>'
              '<div class="col-md-3"><label>16/06/2002</label></div></div>'
            + '</fieldset></div>'
            # Onglets masqués tant qu'on ne clique pas dessus (comme sur le portail réel).
            + _tab_table("tab_1", ["Code Activité", "Activité", "Numéro d´Agrément"], [
                [company.activite.split(" : ")[0], company.activite.split(" : ")[-1], ""],
                ["442103", "COMMERCE DE GROS DE LEGUMES", ""],
            ])
            + _tab_table("tab_2", ["Nom /Prénom", "Date de Naiss", "Lieu Naiss", "Qualité", "Télephone", "Fax", "Nationalité"], [
                [f"GERANT {company.ident:02d}", "11/10/1961", "MANSOURA", "GERANT", "-", "-", "ALGERIENNE"],
                [f"ASSOCIE {company.ident:02d}", "02/03/1970", "ALGER", "ASSOCIE", "0550000000", "-", "ALGERIENNE"],
                ["", "", "", "", "", "", ""],
            ])
            + _tab_table("tab_4", ["Date Modification :", "Motif de modification"], [
                ["02/10/2025", "RENOUVELLEMENT DE LA DUREE DU RC -PM"],
            ])
            + '</div><script>document.querySelectorAll(".nav-tabs a").forEach(link => link.addEventListener("click", event => {'
              'event.preventDefault();'
              # Transition « fade » : pendant 600 ms l'ancien panneau reste affiché, le nouveau pas encore.
              'setTimeout(() => { document.querySelectorAll(".tab-pane").forEach(pane => pane.style.display = "none");'
              'document.querySelector(link.getAttribute("href")).style.display = "block"; }, 600); }));</script>')
    return _page("Sidjilcom - CNRC", body)


def detail_page(company: Company) -> str:
    body = (f'<section><h2>{html.escape(company.name)}</h2><dl>'
            f'<dt>N° RC</dt><dd>{html.escape(company.rc)}</dd>'
            f'<dt>NIF</dt><dd>{company.nif}</dd>'
            f'<dt>Forme juridique</dt><dd>{company.forme}</dd>'
            f'<dt>Adresse</dt><dd>{html.escape(company.adresse)}</dd></dl>'
            '<table><tr><th>Activité principale</th><td>' + html.escape(company.activite) + '</td></tr>'
            '<tr><th>Capital social</th><td>100 000 DA</td></tr></table></section>')
    return _page(company.name, body)


class MockPortal:
    def __init__(self, state: PortalState | None = None) -> None:
        self.state = state or PortalState()

    def handle(self, route) -> None:  # noqa: ANN001 - objet Route Playwright
        request = route.request
        parts = urlsplit(request.url)
        query = {key: values[-1] for key, values in parse_qs(parts.query).items()}
        path = parts.path.rstrip("/") or "/"
        state = self.state
        if path == "/web/sidjilcom/login" or state.session_expired:
            body = _page("Connexion", '<form><input type="text" name="login"><input type="password" name="pw">'
                         '<button>Se connecter</button></form>', logged_in=False)
        elif path == "/":
            body = _page("Accueil - Sidjilcom", "<h1>Bienvenue</h1>")
        elif path == DEFAULT_ENTERPRISE_SEARCH_ROUTE and request.method == "POST":
            form = {key: values[-1] for key, values in parse_qs(request.post_data or "", keep_blank_values=True).items()}
            state.last_criteria = form
            state.submissions.append(form)
            body = search_page(state, form.get(f"{NS}mode", "morale"), results_html(state, 1))
        elif path == DEFAULT_ENTERPRISE_SEARCH_ROUTE:
            mode = query.get(f"{NS}mode")
            if f"{NS}cur" in query:
                body = search_page(state, state.last_criteria.get(f"{NS}mode", "morale"),
                                   results_html(state, int(query[f"{NS}cur"])))
            else:
                body = search_page(state, mode)
        elif path.startswith(f"{DEFAULT_ENTERPRISE_SEARCH_ROUTE}/-/fiche/"):
            key = path.rsplit("/", 1)[-1]
            if key.startswith("34B"):
                company = next(item for item in state.companies if detail_id(item) == key)
                body = detail_page_real(company)
            else:
                company = next(item for item in state.companies if item.ident == int(key))
                body = detail_page(company)
        elif path == "/group/sidjilcom/mon-tableau-de-bord":
            body = _page("Tableau de bord", "<h1>Tableau de bord</h1>")
        else:
            route.fulfill(status=404, body="introuvable")
            return
        state.last_page_html = body
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)


class MockPortalBrowser(PlaywrightBrowser):
    """Navigateur SIDJILY réel (Chromium sans affichage) branché sur la réplique."""

    def __init__(self, portal: MockPortal) -> None:
        super().__init__()
        self.portal = portal
        self._chromium = None

    def open(self, config: SessionConfig) -> None:
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        executable = os.environ.get("SIDJILY_TEST_CHROMIUM") or None
        # Mêmes options anti-ralentissement que le vrai navigateur (fenêtre cachée hors de l'écran).
        self._chromium = self._playwright.chromium.launch(
            headless=True, executable_path=executable,
            args=["--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                  "--disable-background-timer-throttling"],
        )
        self._context = self._chromium.new_context()
        self._context.route(f"{HOST}/**", self.portal.handle)
        self._page = self._context.new_page()
        self._page.goto(config.url, wait_until="domcontentloaded", timeout=config.navigation_timeout_ms)
        self._autocomplete_tester = AutocompleteTester(PlaywrightAutocompleteDriver(self._page, config.url))

    def set_window_visible(self, visible: bool, pages=None) -> None:  # noqa: ANN001
        # Chromium sans affichage : pas de vraie fenêtre à déplacer; on enregistre la demande.
        self._window_hidden = not visible
        self.window_calls = getattr(self, "window_calls", []) + [visible]

    def close(self) -> None:
        super().close()
        if self._chromium is not None:
            try:
                self._chromium.close()
            except Exception:
                pass
