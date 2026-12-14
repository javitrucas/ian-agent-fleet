"""Provenance rules for the Obsidian vault: personal vs requested vs autonomous agent content.

Three origins (frontmatter ``origen``):

* ``personal`` — written by the user (in Obsidian or any editor).
* ``pedido``   — written by an agent because the user asked for it in chat. Lives in
  the user's folders and imitates the user's style.
* ``agente``   — generated autonomously (sleep cycle, gardening, Garmin sync, memory,
  MOCs). Lives in the agent zone ``_ian/`` and never rewrites user text.

Autonomous processes may only touch a personal/requested note inside a delimited,
machine-managed block (``%% ian:<id> %%`` … ``%% /ian:<id> %%`` wrapping an ``> [!ian]``
callout), so the user's prose is never rewritten.
"""

from __future__ import annotations

import contextlib
import contextvars
import re
from typing import Any, Iterator

AGENT_ZONE = "_ian"
ORIGIN_PERSONAL = "personal"
ORIGIN_REQUESTED = "pedido"
ORIGIN_AGENT = "agente"
ORIGINS = (ORIGIN_PERSONAL, ORIGIN_REQUESTED, ORIGIN_AGENT)

AGENT_DISPLAY_NAMES: dict[str, str] = {
    "orchestrator": "Ian",
    "ian": "Ian",
    "engineer": "Valencia",
    "graphics": "Natalia",
    "browser": "Elias",
    # Retired agents: their tools are Ian's packages now.
    "librarian": "Ian",
    "calendar": "Ian",
    "finance": "Ian",
    "memory": "Ian",
    "music": "Ian",
    "trainer": "Ian",
}

# Who is writing right now. Chat tool calls default to "pedido" (the user asked);
# background jobs wrap their writes in `autonomous_writer(...)`.
vault_origin_var: contextvars.ContextVar[str] = contextvars.ContextVar("vault_origin", default=ORIGIN_REQUESTED)
vault_author_var: contextvars.ContextVar[str] = contextvars.ContextVar("vault_author", default="ian")


def current_origin() -> str:
    origin = vault_origin_var.get()
    return origin if origin in ORIGINS else ORIGIN_REQUESTED


def current_author() -> str:
    return (vault_author_var.get() or "ian").strip().lower() or "ian"


def author_display(author: str) -> str:
    key = (author or "").strip().lower()
    return AGENT_DISPLAY_NAMES.get(key, author or "Ian")


@contextlib.contextmanager
def autonomous_writer(author: str) -> Iterator[None]:
    """Mark every vault write inside the block as autonomous agent content."""
    tok_o = vault_origin_var.set(ORIGIN_AGENT)
    tok_a = vault_author_var.set(author)
    try:
        yield
    finally:
        vault_origin_var.reset(tok_o)
        vault_author_var.reset(tok_a)


@contextlib.contextmanager
def requested_writer(author: str) -> Iterator[None]:
    """Mark vault writes as made by `author` on behalf of the user (chat tool calls)."""
    tok_o = vault_origin_var.set(ORIGIN_REQUESTED)
    tok_a = vault_author_var.set(author)
    try:
        yield
    finally:
        vault_origin_var.reset(tok_o)
        vault_author_var.reset(tok_a)


@contextlib.contextmanager
def personal_writer() -> Iterator[None]:
    """A direct user action from the web UI (e.g. accepting a relation): plain personal origin."""
    tok_o = vault_origin_var.set(ORIGIN_PERSONAL)
    tok_a = vault_author_var.set("usuario")
    try:
        yield
    finally:
        vault_origin_var.reset(tok_o)
        vault_author_var.reset(tok_a)


def is_agent_zone(rel_path: str) -> bool:
    clean = (rel_path or "").replace("\\", "/").lstrip("/")
    return clean == AGENT_ZONE or clean.startswith(f"{AGENT_ZONE}/")


def note_origin(meta: dict[str, Any], rel_path: str = "") -> str:
    """Origin of an existing note. Unknown notes outside `_ian/` are treated as personal."""
    raw = str(meta.get("origen") or "").strip().lower()
    if raw in ORIGINS:
        return raw
    return ORIGIN_AGENT if is_agent_zone(rel_path) else ORIGIN_PERSONAL


def stamp_new_note(
    meta: dict[str, Any],
    *,
    origin: str,
    author: str,
    confidence: float | None = None,
    sources: list[str] | None = None,
) -> dict[str, Any]:
    meta["origen"] = origin
    meta["autor"] = "yo" if origin == ORIGIN_PERSONAL else author
    if origin == ORIGIN_AGENT:
        if confidence is not None:
            meta["confianza"] = round(float(confidence), 2)
        if sources:
            meta["fuentes"] = list(dict.fromkeys(str(s) for s in sources if str(s).strip()))
    return meta


def stamp_edit(meta: dict[str, Any], *, rel_path: str, author: str) -> dict[str, Any]:
    """Keep the note's original origin; record the last agent that edited it on request."""
    if not str(meta.get("origen") or "").strip():
        meta["origen"] = note_origin(meta, rel_path)
    meta["editado_por"] = author
    return meta


# ---------------------------------------------------------------------------
# Managed `[!ian]` blocks inside human notes
# ---------------------------------------------------------------------------

_BLOCK_TITLES = {
    "enlaces": "Relaciones sugeridas por Ian",
    "registro": "Notas automáticas de Ian",
}


def _block_re(block_id: str) -> re.Pattern[str]:
    bid = re.escape(block_id)
    return re.compile(rf"\n*%% ian:{bid} %%\n.*?\n%% /ian:{bid} %%\n?", re.DOTALL)


def read_managed_block(body: str, block_id: str) -> list[str]:
    """Return the inner lines of a managed block (without the `> ` callout prefix)."""
    match = _block_re(block_id).search(body)
    if not match:
        return []
    inner: list[str] = []
    for line in match.group(0).strip("\n").splitlines()[1:-1]:
        if line.startswith("> [!ian]"):
            continue
        inner.append(line[2:] if line.startswith("> ") else line.lstrip(">"))
    return inner


_ANY_BLOCK_RE = re.compile(r"%% ian:([a-z0-9_-]+) %%\n.*?\n%% /ian:\1 %%", re.DOTALL)


def extract_managed_blocks(body: str) -> list[str]:
    """Raw text of every managed block, in order (to re-attach after rewriting human text)."""
    return [m.group(0) for m in _ANY_BLOCK_RE.finditer(body)]


def strip_managed_blocks(body: str) -> str:
    return re.sub(r"\n*%% ian:([a-z0-9_-]+) %%\n.*?\n%% /ian:\1 %%\n?", "\n", body, flags=re.DOTALL).rstrip() + "\n"


def write_managed_block(body: str, block_id: str, lines: list[str], *, collapsed: bool = True) -> str:
    """Replace (or append) a managed block. Empty `lines` removes the block entirely."""
    pattern = _block_re(block_id)
    if not lines:
        return pattern.sub("\n", body).rstrip() + "\n"
    title = _BLOCK_TITLES.get(block_id, "Ian")
    fold = "-" if collapsed else "+"
    rendered = [f"%% ian:{block_id} %%", f"> [!ian]{fold} {title}"]
    rendered.extend(f"> {ln}" if ln.strip() else ">" for ln in lines)
    rendered.append(f"%% /ian:{block_id} %%")
    block = "\n".join(rendered) + "\n"
    if pattern.search(body):
        return pattern.sub(lambda _m: "\n\n" + block, body, count=1)
    return f"{body.rstrip()}\n\n{block}"


def append_to_managed_block(body: str, block_id: str, entry_lines: list[str], *, max_entries_chars: int = 6000) -> str:
    """Append lines to a managed log block, trimming the oldest lines if it grows too large."""
    current = read_managed_block(body, block_id)
    if current and current[-1].strip():
        current.append("")
    current.extend(entry_lines)
    while sum(len(x) + 1 for x in current) > max_entries_chars and len(current) > len(entry_lines):
        current.pop(0)
    return write_managed_block(body, block_id, current)


# ---------------------------------------------------------------------------
# List-aware appends
# ---------------------------------------------------------------------------

_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)")


def _normalize_item(text: str) -> str:
    return re.sub(r"\s+", " ", _LIST_ITEM_RE.sub("", text)).strip().lower()


def _split_item(text: str) -> tuple[str, str]:
    """Return (checkbox, text) for a raw list item: `- [ ] Leche` -> ('[ ] ', 'Leche')."""
    m = re.match(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(\[[ xX]\]\s+)?(.*)$", text)
    box = "[ ] " if m and m.group(1) else ""
    return box, re.sub(r"\s+", " ", (m.group(2) if m else text)).strip()


def append_list_items(body: str, section_title: str, items: list[str]) -> tuple[str, list[str]]:
    """Insert items at the end of the list under `## section_title` (creating it if missing).

    Returns the new body and the items actually added (duplicates are skipped), so a
    shopping list or a reading list grows in place instead of getting a new dated section.
    Checkbox lists stay checkbox lists; items passed as `- [ ] x` keep their checkbox.
    """
    parsed = [_split_item(i) for i in items]
    parsed = [(box, txt) for box, txt in parsed if txt]
    lines = body.rstrip("\n").splitlines()
    heading_re = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
    target = section_title.strip().lstrip("#").strip().lower()

    start = None
    level = 2
    for idx, line in enumerate(lines):
        m = heading_re.match(line)
        if m and target and m.group(2).strip().lower() == target:
            start, level = idx, len(m.group(1))
            break

    if start is None and not target:
        # No heading given: use the last list of the note if there is one.
        last_list = max((i for i, ln in enumerate(lines) if _LIST_ITEM_RE.match(ln)), default=None)
        if last_list is not None:
            start = last_list
            while start > 0 and (_LIST_ITEM_RE.match(lines[start - 1]) or lines[start - 1].startswith("  ")):
                start -= 1
            start -= 1  # virtual heading right above the list
    if start is None:
        added_pairs = list(dict.fromkeys(parsed))
        block = [f"## {section_title.strip() or 'Lista'}", "", *(f"- {box}{txt}" for box, txt in added_pairs)]
        merged = [*lines, "", *block] if lines else block
        return "\n".join(merged).strip("\n") + "\n", [txt for _, txt in added_pairs]

    end = len(lines)
    for idx in range(start + 1, len(lines)):
        m = heading_re.match(lines[idx])
        if m and len(m.group(1)) <= level:
            end = idx
            break

    section = lines[start + 1 : end]
    existing = {_normalize_item(ln) for ln in section if _LIST_ITEM_RE.match(ln)}
    item_rows = [i for i, ln in enumerate(section) if _LIST_ITEM_RE.match(ln) or (ln.startswith("  ") and ln.strip())]
    last_item = max(item_rows, default=None)
    base, sample_box = "- ", ""
    if last_item is not None:
        sample = next((ln for ln in reversed(section[: last_item + 1]) if _LIST_ITEM_RE.match(ln)), "- ")
        m_b = re.match(r"^(\s*)([-*+]\s+|\d+[.)]\s+)(\[[ xX]\]\s+)?", sample)
        if m_b:
            base = m_b.group(1) + (m_b.group(2) if not m_b.group(2)[0].isdigit() else "- ")
            sample_box = "[ ] " if m_b.group(3) else ""
    added: list[str] = []
    new_lines: list[str] = []
    for box, txt in parsed:
        if txt.lower() in existing or txt in added:
            continue
        added.append(txt)
        new_lines.append(f"{base}{box or sample_box}{txt}")
    if last_item is not None:
        insert_at = start + 1 + last_item + 1
    else:
        # Section without a list yet: keep its paragraph, then add the list after it.
        insert_at = end
        while insert_at > start + 1 and not lines[insert_at - 1].strip():
            insert_at -= 1
        if insert_at > start + 1:
            new_lines = ["", *new_lines]
    merged = lines[:insert_at] + new_lines + lines[insert_at:]
    return "\n".join(merged).rstrip("\n") + "\n", added
