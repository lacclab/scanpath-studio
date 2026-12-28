"""A lab's optional dataset credit, shared by the dataset editor and exports."""

from __future__ import annotations

import re
from collections.abc import Mapping, MutableMapping
from typing import TYPE_CHECKING, Any, cast

from ..shared.citation import bibtex_text, cite
from ..shared.constants import DATASET_ALIASES_KEY
from ..shared.session_keys import DATA_SOURCE_CHOICE, SINGLE_COMPARE_TOGGLE
from .corpora import CITATIONS, citation_key

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

STORE_KEY = "_dataset_credits"
FIELDS = {
    "title": "Dataset title",
    "authors": "Authors or lab",
    "version": "Dataset version",
    "doi": "Dataset DOI",
    "credit": "Preferred credit",
}


def clean_credit(value: object) -> dict[str, str]:
    """Retain supplied fields only. An empty form has no citation."""
    if not isinstance(value, Mapping):
        return {}
    credit: dict[str, str] = {
        key: text.strip()
        for key in FIELDS
        if isinstance(text := value.get(key), str) and text.strip()
    }
    if doi := credit.get("doi"):
        credit["doi"] = re.sub(
            r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.IGNORECASE
        )
    return credit


def form_credit(state: Mapping[Any, Any], prefix: str) -> dict[str, str]:
    return clean_credit({key: state.get(f"{prefix}_{key}") for key in FIELDS})


def save_credit(
    state: MutableMapping[Any, Any], token: str, values: dict[str, Any]
) -> None:
    credits = dict(state.get(STORE_KEY) or {})
    if clean := clean_credit(values):
        credits[token] = clean
    else:
        credits.pop(token, None)
    state[STORE_KEY] = credits


def credit_fields(
    host: DeltaGenerator,
    state: MutableMapping[Any, Any],
    prefix: str,
    initial: dict[str, Any] | None = None,
) -> None:
    """Edit a draft; Add dataset and Save changes decide when it is committed."""
    from ..ui.widget_model import edit_model

    with host.expander("Dataset citation (optional)") as box:
        for key, label in FIELDS.items():
            widget = f"{prefix}_{key}"
            state.setdefault(widget, (initial or {}).get(key, ""))
            if key in ("authors", "credit"):
                edit_model(
                    box.text_area,
                    label,
                    key=widget,
                    height=68,
                    on_change="ignore",
                    help=(
                        "Enter one author or lab per line."
                        if key == "authors"
                        else "The wording you want a coauthor to use, including for an unpublished pilot."
                    ),
                )
            else:
                edit_model(box.text_input, label, key=widget, on_change="ignore")


def references(state: Mapping[Any, Any]) -> list[dict[str, Any]]:
    """References for the dataset shown, and B only while a second source is shown."""
    first = state.get(DATA_SOURCE_CHOICE)
    comparison = (state.get("_share_selection") or {}).get("compare") or {}
    second = comparison.get("source") if state.get(SINGLE_COMPARE_TOGGLE) else None
    credited = []
    for side, token in (("A", first), ("B", second)):
        if not token or (side == "B" and second == first):
            continue
        # A dataset the user added is theirs, even one named as a built-in's token.
        added = token in (state.get("_datasets") or {})
        corpus = None if added else citation_key(token)
        own = clean_credit((state.get(STORE_KEY) or {}).get(token))
        if not corpus and not own:
            continue
        if corpus and any(ref.get("corpus") == corpus for ref in credited):
            continue
        name = (state.get(DATASET_ALIASES_KEY) or {}).get(token, token)
        credited.append({"side": side, "name": name, "corpus": corpus, "fields": own})
    return credited


def _bib_value(value: str) -> str:
    # User-entered braces and TeX special characters are data in a BibTeX field.
    escaped = {"\\": r"\textbackslash{}", **{c: "\\" + c for c in "{}%#&_$"}}
    return bibtex_text("".join(escaped.get(c, c) for c in " ".join(value.split())))


def reference_text(ref: dict[str, Any], format: str) -> str:
    if ref.get("corpus") in CITATIONS:
        return cast("str", getattr(CITATIONS[ref["corpus"]], format)())
    fields = clean_credit(ref.get("fields"))
    title = fields.get("title") or cast("str", ref["name"])
    authors = (fields.get("authors") or "").splitlines()
    version, doi, preferred = (fields.get(key) for key in ("version", "doi", "credit"))
    if format == "bibtex":
        values = {
            "title": title,
            "author": " and ".join(authors),
            "version": version,
            "doi": doi,
            "note": preferred,
        }
        entries = [
            f"  {key} = {{{_bib_value(value)}}},"
            for key, value in values.items()
            if value
        ]
        return "\n".join(
            [f"@misc{{scanpath-dataset-{ref['side'].lower()},", *entries, "}"]
        )
    if format == "ris":
        lines = ["TY  - DATA", f"TI  - {' '.join(title.split())}"]
        lines.extend(f"AU  - {author}" for author in authors if author.strip())
        lines.extend(
            f"{key}  - {' '.join(value.split())}"
            for key, value in (("ET", version), ("DO", doi), ("N1", preferred))
            if value
        )
        return "\n".join([*lines, "ER  - "])
    if preferred:
        return preferred
    text = f"{', '.join(authors)}. {title}" if authors else title
    if version:
        text += f" (version {version})"
    if doi:
        text += f". https://doi.org/{doi}"
    return text


def cited_text(format: str, refs: list[dict[str, Any]]) -> str:
    separator = " " if format == "credit" else "\n\n"
    texts = [cite(format)]
    for ref in refs:
        text = reference_text(ref, format)
        if format == "apa" and ref.get("corpus"):
            text = text.replace("*", "")
        texts.append(text)
    return separator.join(texts)
