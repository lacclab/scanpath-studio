"""Shared feedback for unreadable table uploads."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from ..dataio.data import explain_read_error
from ..dataio.r_files import ChoiceNote
from ..shared.icons import ICONS, md_literal

if TYPE_CHECKING:
    from types import ModuleType

    from streamlit.delta_generator import DeltaGenerator


def say_read_error(
    host: DeltaGenerator | ModuleType, name: str, exc: BaseException
) -> None:
    """Show the upload error and leave parser details in an expander."""
    error = explain_read_error(name, exc)
    shown = name if error.name == Path(str(name)).name else error.name
    host.error(
        error.sentence(f"**{shown}**")
        + " To remove the file, click the ✕ next to its name."
    )
    if error.detail:
        host.expander("Technical detail").code(error.detail, language=None)


def say_read_note(messages: DeltaGenerator, note: str, named: str = "") -> None:
    """One thing a read noticed (`data.pop_read_notes`), about the file
    ``named``."""
    if isinstance(note, ChoiceNote):
        messages.caption(f"{ICONS['info']} {md_literal(note)}")
    else:
        messages.warning(f"**{named}**: {note}" if named else note)
