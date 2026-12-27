"""A phrase follows the same passage across readers without filtering the plot."""

import pandas as pd
from streamlit.testing.v1 import AppTest

from scanpath_studio import api
from scanpath_studio.dataio.phrases import passage_key, selected_interval


def _passage():
    return pd.DataFrame(
        {
            "participant_id": "A",
            "trial_id": "t",
            "screen_id": "page",
            "text_id": "poem",
            "word_id": [1, 2, 3],
            "text": ["עוד", "יום", "עוד"],
            "x": [100, 50, 0],
            "y": 10,
            "width": 50,
            "height": 30,
        }
    )


def test_aoi_selection_uses_word_order_even_for_repeated_words_and_rtl():
    order = (
        _passage().iloc[[2, 0, 1]].reset_index(drop=True).sort_values("word_id").index
    )
    assert selected_interval(order, [2, 0]) == (1, 2)
    assert selected_interval(order, [0]) == (2, 2)
    for rows in ([], [0, 1], [1, 99], [-1]):
        assert selected_interval(order, rows) is None


def test_marks_follow_word_keys_across_readers_and_layouts_only():
    w = _passage()
    key = passage_key(w, "book")
    assert key and passage_key(w.assign(participant_id="B", x=w.x * 2), "book") == key
    assert passage_key(w.assign(word_id=w.word_id.astype(float)), "book") == key
    assert passage_key(w.assign(word_key=["1.0", "2.0", "3.0"]), "book") != key
    assert passage_key(w, "other") != key
    for field in ["text_id", "screen_id", "text"]:
        assert passage_key(w.assign(**{field: "other"}), "book") != key
    assert passage_key(w.assign(word_id=[1, 1, 2]), "book") is None
    assert passage_key(w.assign(word_key=["one", "two", "three"]), "book") != key
    assert passage_key(w.assign(word_key=["one", "two", None]), "book") is None
    assert passage_key(w.assign(word_key=None), "book") == key


def test_ferry_mark_follows_the_same_words_on_the_same_screen():
    words, _ = api.load_example_data(names="canonical")
    keys = []
    for reader in ("p01", "p02"):

        def passage(frame, who=reader):
            return frame[
                (frame.participant_id == who)
                & (frame.trial_id == "ferry")
                & (frame.screen_id == "passage")
            ]

        w = passage(words)
        keys.append(passage_key(w, "example"))
        assert w.text.iloc[8:11].tolist() == ["Most", "passengers", "sleep"]
    assert keys[0] and keys[0] == keys[1]


def _context():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.annotations import OWNER_KEY
    from scanpath_studio.ui.phrases_ui import marked_words
    from scanpath_studio.ui.tabs import _render_paragraph_panel

    st.session_state[OWNER_KEY] = st.selectbox("Dataset", ["book", "other"])
    reader = st.selectbox("Reader", ["A", "B"])
    words = pd.DataFrame(
        {
            "participant_id": reader,
            "trial_id": "t",
            "text_id": "poem",
            "word_id": [1, 2],
            "text": ["<em>", "and"],
        }
    )
    mark = marked_words(words)
    st.session_state["marked_ids"] = [] if mark is None else mark.word_id.tolist()
    _render_paragraph_panel(words, bare=True)


def test_save_switch_readers_and_remove():
    at = AppTest.from_function(_context).run()

    at.session_state["single_fix_range"] = (10, 15)

    def button(label):
        return next(b for b in at.button if b.label == label)

    assert not at.exception
    next(b for b in at.selectbox if b.label == "First word").select(1).run()
    at.text_input[0].input("Last")
    button("Save phrase").click().run()
    assert not at.exception
    assert any("&lt;em&gt;" in m.value and ">and</u>" in m.value for m in at.markdown)
    assert at.session_state["marked_ids"] == [2]
    assert at.session_state["single_fix_range"] == (10, 15)
    at.selectbox[1].select("B").run()
    assert at.session_state["marked_ids"] == [2]
    assert any(">and</u>" in m.value for m in at.markdown)
    at.selectbox[0].select("other").run()
    assert not any(">and</u>" in m.value for m in at.markdown)
    at.selectbox[0].select("book").run()
    button("Remove mark").click().run()
    assert not at.exception
    assert not any(">and</u>" in m.value for m in at.markdown)
    assert at.session_state["marked_ids"] == []
    assert at.session_state["single_fix_range"] == (10, 15)


def test_reusing_a_removed_upload_name_does_not_revive_its_marks():
    from scanpath_studio.dataio.dataset_identity import forget_dataset_identity

    at = AppTest.from_function(_context)
    at.session_state["_datasets"] = {"book": {}}
    at.run()
    at.text_input[0].input("Beginning")
    next(b for b in at.button if b.label == "Save phrase").click().run()
    assert at.session_state["marked_ids"]
    at.session_state["_datasets"].pop("book")
    forget_dataset_identity(at.session_state, "book")
    at.session_state["_datasets"]["book"] = {}
    at.run()
    assert not at.exception
    assert at.session_state["marked_ids"] == []
    assert not any(s.label == "Saved phrase" for s in at.selectbox)


def _aoi_context():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.annotations import OWNER_KEY
    from scanpath_studio.ui.controls import _draw_phrase_rows
    from scanpath_studio.ui.data_panel import select_aois
    from scanpath_studio.ui.phrases_ui import render_aoi_phrase, render_phrase

    st.session_state[OWNER_KEY] = "book"
    st.session_state["global_highlight_column"] = "target"
    words = pd.DataFrame(
        {
            "word_id": [3, 1, 2],
            "text": ["in", "in", "between"],
            "target": [True, False, True],
        },
        index=[32, 34, 55],
    )
    _draw_phrase_rows(words, span_on=True)
    selection = st.session_state.get("data_panel_aoi_rows", {}).get("selection", {})
    render_aoi_phrase(words, selection.get("rows", []))
    render_phrase(words, select_aois)


def test_word_highlights_to_table_to_saved_phrase_and_back():
    at = AppTest.from_function(_aoi_context).run()
    at.button(key="span_select_aois").click().run()
    assert not at.exception
    assert at.session_state["data_panel_aoi_rows"]["selection"]["rows"] == [0, 2]
    assert at.text[0].value == "between in"
    at.text_input[0].input("Ending")
    next(b for b in at.button if b.label == "Save phrase").click().run()
    assert not at.exception

    def saved():
        return [s for s in at.selectbox if s.label == "Saved phrase"]

    assert [s.value for s in saved()] == ["Ending", "Ending"]
    saved()[0].select("").run()
    assert [s.value for s in saved()] == ["", ""]
    saved()[1].select("Ending").run()
    at.session_state["data_panel_aoi_rows"] = {"selection": {"rows": [0, 1]}}
    at.run()
    assert any("consecutive words" in c.value for c in at.caption)
    at.button(key="phrase_select_rail").click().run()
    assert at.session_state["data_panel_aoi_rows"]["selection"]["rows"] == [2, 0]
    at.button(key="phrase_remove_context").click().run()
    assert not saved()
    assert not at.exception
