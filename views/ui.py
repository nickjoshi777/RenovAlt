# Shared UI building blocks
"""
Small helpers that render the RenovAIte design system (see assets/style.css):
page headers, badges, stat cards, tables, key/value grids and banners.
All text passed in is HTML-escaped unless it is explicitly marked as HTML.
"""

import html
from contextlib import contextmanager
from typing import Iterable, Iterator, List, Optional, Sequence, Tuple

import streamlit as st

from services.i18n import t

Cell = object  # str, or Html(...) for pre-built markup


# The RenovAIte house mark, used by the loading overlay and the chat "thinking" indicator.
LOGO_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="#B4532A" stroke-width="1.9" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9v11h14V9"/>'
    '<path d="M10 20v-6h4v6"/></svg>'
)


class Html(str):
    """Marks a string as trusted HTML so helpers don't escape it."""


def esc(value) -> str:
    if isinstance(value, Html):
        return str(value)
    return html.escape("" if value is None else str(value))


def badge(text: str, tone: str = "neutral") -> Html:
    """tone: ok | warn | bad | info | neutral | accent"""
    return Html(f'<span class="rv-badge {tone}">{esc(text)}</span>')


def two_line(main, sub: str = "", bold: bool = True) -> Html:
    cls = ' class="b"' if bold else ""
    sub_html = f'<span class="s">{esc(sub)}</span>' if sub else ""
    return Html(f"<span{cls}>{esc(main)}</span>{sub_html}")


def eur(value: float, cents: bool = False) -> str:
    """€2,070 in English, 2.070 € in German."""
    from services.i18n import is_german, num
    amount = num(value, ",.2f" if cents else ",.0f")
    return f"{amount} €" if is_german() else f"€{amount}"


def eur_range(lo: float, hi: float) -> str:
    if round(lo) == round(hi):
        return eur(lo)
    return f"{eur(lo)} – {eur(hi)}"


def page_header(title: str, subtitle: str = "", actions: int = 0):
    """
    Renders the page title. Returns a list of `actions` columns on the right
    for header buttons (empty list when actions == 0).
    """
    if actions:
        left, right = st.columns([0.62, 0.38], vertical_alignment="top")
    else:
        left, right = st.container(), None
    with left:
        sub = f'<p class="rv-sub">{esc(subtitle)}</p>' if subtitle else ""
        st.markdown(f'<h1 class="rv-title">{esc(title)}</h1>{sub}', unsafe_allow_html=True)
    cols: List = []
    if right is not None:
        with right:
            with st.container(key="rv-head-actions"):
                cols = list(st.columns(actions))
    st.write("")
    return cols


def section(title: str, subtitle: str = ""):
    sub = f'<p class="rv-section-sub">{esc(subtitle)}</p>' if subtitle else ""
    st.markdown(f'<p class="rv-section">{esc(title)}</p>{sub}', unsafe_allow_html=True)


def stat_cards(items: Sequence[Tuple[str, str, str]], dark_last: bool = False):
    """items: (label, value, note)."""
    cols = st.columns(len(items))
    for i, (col, (label, value, note)) in enumerate(zip(cols, items)):
        dark = " dark" if dark_last and i == len(items) - 1 else ""
        note_html = f'<div class="rv-stat-note">{esc(note)}</div>' if note else ""
        col.markdown(
            f'<div class="rv-stat{dark}"><div class="rv-stat-label">{esc(label)}</div>'
            f'<div class="rv-stat-value">{esc(value)}</div>{note_html}</div>',
            unsafe_allow_html=True,
        )


def table(headers: Sequence[str], rows: Iterable[Sequence[Cell]], footer: str = ""):
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>" for row in rows)
    foot = f'<div class="rv-section-sub" style="margin:10px 12px 0">{esc(footer)}</div>' if footer else ""
    st.markdown(
        f'<div class="rv-table-wrap"><table class="rv-table"><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>{foot}",
        unsafe_allow_html=True,
    )


def kv_grid(items: Sequence[Tuple[str, str]]):
    cells = "".join(
        f'<div class="rv-kv"><div class="k">{esc(k)}</div><div class="v">{esc(v or "—")}</div></div>'
        for k, v in items
    )
    st.markdown(f'<div class="rv-kv-grid">{cells}</div>', unsafe_allow_html=True)


def rows(items: Sequence[Tuple[str, str]], total: Optional[Tuple[str, str]] = None):
    """Label/value rows aligned left/right, with an optional bold total line."""
    body = "".join(f'<div class="r"><span class="k">{esc(k)}</span><span class="v">{esc(v)}</span></div>' for k, v in items)
    if total:
        body += f'<div class="r total"><span>{esc(total[0])}</span><span class="v">{esc(total[1])}</span></div>'
    st.markdown(f'<div class="rv-rows">{body}</div>', unsafe_allow_html=True)


def banner(text, tone: str = "warn", icon: str = "⚠"):
    st.markdown(
        f'<div class="rv-banner {tone}"><span>{esc(icon)}</span><div>{esc(text)}</div></div>',
        unsafe_allow_html=True,
    )


def note(text):
    st.markdown(f'<div class="rv-note">⚠ {esc(text)}</div>', unsafe_allow_html=True)


def go_to(page: str, prompt: str = ""):
    """Switches the project workspace page (and optionally queues a chat prompt)."""
    if prompt:
        st.session_state.pending_prompt = prompt
    st.session_state.project_workspace_tab = page
    st.session_state.goto_page = page  # the workspace switches to it on the next run
    st.rerun()


@contextmanager
def busy(message: str = "", cover: bool = False) -> Iterator[None]:
    """
    Shows the RenovAIte logo in the middle of the screen while the block runs.
    It fades in after a short delay, so quick operations don't flash it.
    cover=True hides the page behind it at once, for switching between pages (e.g. after signing in).
    """
    message = message or t("Working on it...")
    placeholder = st.empty()
    placeholder.markdown(
        f'<div class="rv-busy{" cover" if cover else ""}" role="status" aria-live="polite"><div class="rv-busy-card">'
        f'<div class="rv-busy-logo">{LOGO_SVG}</div><div class="rv-busy-text">{esc(message)}</div>'
        f"</div></div>",
        unsafe_allow_html=True,
    )
    try:
        yield
    finally:
        placeholder.empty()


def thinking_html(message: str = "") -> str:
    """Inline logo indicator for a chat reply that hasn't started yet."""
    message = message or t("Thinking...")
    return (f'<div class="rv-thinking" role="status" aria-live="polite">'
            f'<span class="rv-busy-logo">{LOGO_SVG}</span><span>{esc(message)}</span></div>')


def language_switch() -> None:
    """EN | DE switch in the top-right corner of every page (see .st-key-rv-lang in style.css)."""
    from services.i18n import LANGUAGES, current

    def changed() -> None:
        picked = st.session_state.get("rv_lang_pick")
        if picked in LANGUAGES:
            st.session_state["lang"] = picked

    lang = current()
    if st.session_state.get("rv_lang_pick") is None:  # never leave both unselected
        st.session_state["rv_lang_pick"] = lang
    with st.container(key="rv-lang"):
        st.segmented_control("Language", list(LANGUAGES), format_func=LANGUAGES.get, key="rv_lang_pick",
                             on_change=changed, label_visibility="collapsed")
