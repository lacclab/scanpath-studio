"""A corpus' declared typeface must not outlive the corpus.

A dataset can carry its stimulus font size + family on its words
(`stimulus_font_px` / `stimulus_font_family`), and `app.seed_canvas_state`
snaps the font controls to them so the reading text matches the stimulus
exactly. A one-way snap — gated on the *new* source declaring a font — would
let a source that declares none (PoTeC, most uploads)
silently inherit the previous corpus' answer: PoTeC → a font-declaring corpus
→ PoTeC would come back with that corpus' CJK stack, so PoTeC's
reading text would render in the wrong font with nothing on screen saying why.

The general shape is worth pinning, not just the symptom: a source-switch snap
writes *session*-scoped state to express a *source*-scoped fact, and that only
stays consistent if leaving the source undoes it.
"""

from __future__ import annotations

import pandas as pd
import pytest

streamlit_testing = pytest.importorskip("streamlit.testing.v1")

_WORDS = pd.DataFrame(
    {
        "participant_id": ["p1"],
        "trial_id": ["t1"],
        "x": [0.0],
        "y": [0.0],
        "width": [10.0],
        "height": [10.0],
        "text": ["a"],
        "word_id": [0],
    }
)
_FIXATIONS = pd.DataFrame(
    {
        "participant_id": ["p1"],
        "trial_id": ["t1"],
        "x": [1.0],
        "y": [1.0],
        "duration_ms": [100],
    }
)
#: A source that declares its stimulus typeface, and its words on the way in.
_FONT_CORPUS = "A font-declaring corpus"
_WORDS_WITH_FONT = _WORDS.assign(
    stimulus_font_px=[22.0],
    stimulus_font_family=["'Noto Sans Mono CJK SC', monospace"],
)

_FONT_STATE = (
    "global_base_font_size",
    "global_font_family",
    "global_scale_text_to_boxes",
)


@pytest.fixture
def session(monkeypatch):
    """A bare `st.session_state`, cleared between tests."""
    import streamlit as st

    st.session_state.clear()
    yield st.session_state
    st.session_state.clear()


def _seed(choice, words):
    import streamlit as st

    from scanpath_studio.ui import app

    st.session_state["data_source_choice"] = choice
    st.session_state["public_dataset_choice"] = choice
    app.seed_canvas_state(words, _FIXATIONS, data_choice=choice)


def _font(session):
    return tuple(session.get(key) for key in _FONT_STATE)


class TestTheRoundTrip:
    def test_a_declared_font_is_snapped_to(self, session):
        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)

        size, family, scale = _font(session)
        # The base size is the axis and legend text; the labels take the
        # declared px itself under scale-to-boxes.
        assert size == 16
        assert "Noto Sans Mono CJK SC" in family
        assert scale is True

    def test_leaving_that_corpus_puts_the_controls_back(self, session):
        """Without the restore this comes back as (22, CJK, False)."""
        _seed("PoTeC", _WORDS)
        before = _font(session)

        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)
        assert _font(session) != before

        _seed("PoTeC", _WORDS)
        assert _font(session) == before

    def test_a_hand_tuned_font_survives_the_detour(self, session):
        """Restoring the stashed values rather than the factory defaults is what
        makes "look at that corpus and come back" non-destructive."""
        _seed("PoTeC", _WORDS)
        session["global_base_font_size"] = 29
        tuned = _font(session)

        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)
        _seed("PoTeC", _WORDS)

        assert _font(session) == tuned

    def test_two_font_declaring_corpora_in_a_row_restore_the_original(self, session):
        """The stash is taken on the *first* snap of a run of them, so the third
        source gets the state before the first corpus and not the first's."""
        _seed("PoTeC", _WORDS)
        before = _font(session)

        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)
        _seed(
            "Another corpus",
            _WORDS.assign(stimulus_font_px=[31.0], stimulus_font_family=["serif"]),
        )
        assert _font(session)[1] == "serif"

        _seed("PoTeC", _WORDS)
        assert _font(session) == before

    def test_staying_on_one_source_does_not_re_snap(self, session):
        """Manual edits within a source stick — the key is unchanged, so the
        snap must not re-fire over them."""
        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)
        session["global_font_family"] = "Georgia, serif"

        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)

        assert session["global_font_family"] == "Georgia, serif"

    def test_a_base_size_set_on_a_font_declaring_corpus_survives_leaving_it(
        self, session
    ):
        """The base size is the axis, legend and hover text — the user's, not
        the corpus': the snap neither writes nor restores it."""
        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)
        session["global_base_font_size"] = 20

        _seed("PoTeC", _WORDS)

        assert session["global_base_font_size"] == 20

    def test_a_relaunch_from_the_recovery_cache_does_not_re_snap(self, session):
        """The cache keeps which source the font was decided for, as JSON — a
        list — and a font the user changed must survive the relaunch."""
        from scanpath_studio.dataio import persistence

        assert {"_font_seeded_for", "_font_snap_restore"} <= persistence._SESSION_KEYS
        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)
        seeded = list(session["_font_seeded_for"])
        session["global_font_family"] = "Georgia, serif"
        session["_font_seeded_for"] = seeded

        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)

        assert session["global_font_family"] == "Georgia, serif"


class TestWhatMustNotBeTouched:
    def test_a_deep_link_on_a_font_less_source_is_left_alone(self, session):
        """Nothing overwrote these, so there is nothing to undo — the restore
        must not fire on a source that was never snapped away from."""
        session["global_base_font_size"] = 27
        session["global_font_family"] = "Georgia, serif"
        session["global_scale_text_to_boxes"] = False
        linked = _font(session)

        _seed("PoTeC", _WORDS)

        assert _font(session) == linked

    def test_a_key_absent_before_the_snap_returns_to_its_factory_value(self, session):
        """Popping it lets the `defaults` pin restore the factory value in the
        same run, rather than freezing whatever the last corpus left."""
        _seed(_FONT_CORPUS, _WORDS_WITH_FONT)
        _seed("PoTeC", _WORDS)

        assert session["global_base_font_size"] == 16
        assert session["global_scale_text_to_boxes"] is True


class TestTheSnapIsWireFormat:
    def test_every_key_the_snap_writes_is_a_saved_setting(self):
        """All three keys ride the share link and the saved config, so a leaked
        font would outlive the session that caused it."""
        from scanpath_studio.shared import session_keys as sk
        from scanpath_studio.ui.dataset_setup import FONT_SNAP_KEYS

        wire = set(sk.SHARE_PARAMS.values()) | set(sk.PLOT_CONFIG_STATE_KEYS)
        assert set(FONT_SNAP_KEYS) <= wire, set(FONT_SNAP_KEYS) - wire

    def test_the_stash_key_is_not(self):
        """It is bookkeeping about a snap, not a setting — it must never travel."""
        from scanpath_studio.shared import session_keys as sk
        from scanpath_studio.ui.dataset_setup import FONT_SNAP_RESTORE_KEY

        assert FONT_SNAP_RESTORE_KEY.startswith("_")
        assert FONT_SNAP_RESTORE_KEY not in set(sk.SHARE_PARAMS.values())
        assert FONT_SNAP_RESTORE_KEY not in set(sk.PLOT_CONFIG_STATE_KEYS)


class TestAnAddedDatasetsFont:
    """The add and edit screens' *Font* answer belongs to that dataset: opening
    another dataset must not draw it in the first one's font."""

    @staticmethod
    def _add(session, name, font):
        setup = {"font_family": font} if font else {}
        session.setdefault("_datasets", {})[name] = {"setup": setup}

    def test_each_added_dataset_draws_its_own_font(self, session):
        self._add(session, "Mine A", "'Courier New', monospace")
        self._add(session, "Mine B", "'Consolas', monospace")
        _seed("Mine A", _WORDS)
        assert session["global_font_family"] == "'Courier New', monospace"
        _seed("Mine B", _WORDS)
        assert session["global_font_family"] == "'Consolas', monospace"
        _seed("Mine A", _WORDS)
        assert session["global_font_family"] == "'Courier New', monospace"

    def test_leaving_it_puts_the_previous_font_back(self, session):
        from scanpath_studio.figures.figure_style import FONT_FAMILY
        from scanpath_studio.shared.constants import DEMO_CHOICE

        self._add(session, "Mine", "'Courier New', monospace")
        _seed(DEMO_CHOICE, _WORDS)
        assert session["global_font_family"] == FONT_FAMILY
        _seed("Mine", _WORDS)
        assert session["global_font_family"] == "'Courier New', monospace"
        _seed(DEMO_CHOICE, _WORDS)
        assert session["global_font_family"] == FONT_FAMILY

    def test_one_with_no_font_answer_draws_the_default(self, session):
        from scanpath_studio.figures.figure_style import FONT_FAMILY

        self._add(session, "Mine A", "'Courier New', monospace")
        self._add(session, "Old", None)
        _seed("Mine A", _WORDS)
        _seed("Old", _WORDS)
        assert session["global_font_family"] == FONT_FAMILY
