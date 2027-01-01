"""Every public corpus the app offers, held to what its surfaces need of it.

The tests run over `corpora.CORPORA`, so a corpus added there is covered with
no edit here. What is particular to one corpus (its files, its quirks) is
tested in that corpus' own test file.
"""

from __future__ import annotations

import ast
import shlex
from dataclasses import replace
from itertools import pairwise

import pytest

import scanpath_studio as sps
from scanpath_studio import api, cli
from scanpath_studio.dataio import corpora
from scanpath_studio.dataio.corpora import CORPORA
from scanpath_studio.dataio.corpus_spec import (
    NamedReadings,
    PublicCorpus,
    PublicDataset,
)
from scanpath_studio.dataio.experimental_setup import Provenance
from scanpath_studio.figures import code_snippet, view_links
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.shared.citation import FORMATS, cite
from scanpath_studio.ui import dataset_registry
from scanpath_studio.ui.dataset_setup import (
    declared_screen_provenance,
    resolve_source_monitor,
)

EVERY_CORPUS = pytest.mark.parametrize("corpus", CORPORA, ids=lambda c: c.key)
EVERY_DATASET = pytest.mark.parametrize(
    ("corpus", "dataset"),
    [
        pytest.param(corpus, dataset, id=dataset.short)
        for corpus in CORPORA
        for dataset in corpus.datasets
    ],
)


class _Loaded(Exception):
    """Stops a run once its loader was called."""


@pytest.fixture
def loader_calls(monkeypatch):
    """Runs ``render`` up to its corpus loader; returns the loader's keywords."""

    def run(corpus: PublicCorpus, *argv: str) -> dict:
        calls = []

        def load(self, root, **options):
            assert self is corpus
            calls.append(options)
            raise _Loaded

        monkeypatch.setattr(PublicCorpus, "load", load)
        with pytest.raises(_Loaded):
            cli.main(["render", f"--{corpus.key}", "folder", *argv, "-o", "out.html"])
        return calls[0]

    return run


def test_no_two_corpora_or_datasets_share_a_name():
    datasets = [dataset for corpus in CORPORA for dataset in corpus.datasets]
    for names in (
        [corpus.key for corpus in CORPORA],
        [corpus.folder_prefix for corpus in CORPORA],
        [dataset.choice for dataset in datasets],
        [dataset.short for dataset in datasets],
        [dataset.link_token for dataset in datasets if dataset.link_token],
    ):
        assert len(set(names)) == len(names), names


@EVERY_CORPUS
def test_corpus_definitions_are_importable_by_name(corpus):
    assert getattr(corpora, corpus.key.upper()) is corpus


@EVERY_CORPUS
def test_the_package_exports_the_loader(corpus):
    """A printed Python snippet calls ``sps.load_<key>``."""
    assert callable(getattr(sps, f"load_{corpus.key}"))
    assert f"load_{corpus.key}" in sps.__all__


@EVERY_CORPUS
def test_a_corpus_of_several_datasets_says_what_tells_them_apart(corpus):
    assert (len(corpus.datasets) > 1) == (corpus.family is not None)
    variants = {(dataset.variant, dataset.variant_label) for dataset in corpus.datasets}
    assert len(variants) == len(corpus.datasets)
    if corpus.family is not None:
        assert all(map(all, variants))


@EVERY_DATASET
def test_an_empty_folder_holds_none_of_it(corpus, dataset, tmp_path):
    assert corpus.present(tmp_path, dataset) is False
    assert [path for path in corpus.files(tmp_path, dataset) if path.exists()] == []


@EVERY_DATASET
def test_the_library_describes_it(corpus: PublicCorpus, dataset: PublicDataset):
    about = dataset_registry.dataset_about(
        dataset.choice, dataset_registry.public_dataset_registry()
    )
    for fact in ("description", "link", "language", "published_counts"):
        assert about.get(fact), fact
    assert corpus.expected_files(**dataset.options).startswith("**Expected ")


@EVERY_DATASET
def test_it_is_drawn_on_the_screen_it_declares(corpus, dataset):
    width, height, authoritative = resolve_source_monitor(
        dataset.choice, None, None, own_setup=False
    )
    assert ((width, height), authoritative) == (corpus.screen, True)
    assert code_snippet.source_canvas(corpus.key) == corpus.screen


@EVERY_DATASET
def test_its_stored_name_is_reserved_and_linkable(corpus, dataset):
    slugs = view_links.corpus_slugs(dataset_registry.public_dataset_registry())
    assert dataset.choice in corpora.RESERVED_SOURCE_NAMES
    assert slugs[dataset.choice]
    assert "source=" in sps.app_link(dataset.choice)


@EVERY_DATASET
@pytest.mark.parametrize("fmt", FORMATS)
def test_it_can_be_cited(corpus, dataset, fmt):
    key = corpora.citation_key(dataset.choice)
    assert key is not None
    cited = cite(fmt, corpus=key)
    paper = corpora.CITATIONS[key]
    assert (paper.name if fmt == "credit" else paper.doi) in cited


@EVERY_DATASET
def test_its_snippets_load_the_same_dataset(corpus, dataset, loader_calls):
    source = code_snippet.SnippetSource(
        kind=corpus.key, options={"root": "folder", **dataset.options}
    )
    view = code_snippet.ViewRequest(
        mode=Mode.from_builder("static", second_reading=False),
        settings=api.figure_options("static"),
        participant="p1",
        trial="t1",
    )
    code = code_snippet.reproduction_code(source, view)
    (python,) = (
        node
        for node in ast.walk(ast.parse(code.python))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == f"load_{corpus.key}"
    )
    stated = {word.arg: ast.literal_eval(word.value) for word in python.keywords}
    argv = shlex.split(code.cli.replace("\\\n", " "))
    ours = argv[argv.index(f"--{corpus.key}") + 2 :]
    loaded = loader_calls(corpus, *_corpus_argv(corpus, ours))
    assert stated.get("download", False) is corpus.downloads(dataset.options)
    assert loaded.get("download") == stated.get("download")
    for keyword, value in dataset.options.items():
        assert stated[keyword] == value
        assert loaded[keyword] == value


def _corpus_argv(corpus: PublicCorpus, argv: list[str]) -> list[str]:
    """The corpus' own option flags in ``argv``, each with its value."""
    flags = {f"--{corpus.key}-{option.flag}" for option in corpus.options}
    return [
        word
        for flag, value in pairwise(argv)
        if flag in flags
        for word in (flag, value)
    ]


@pytest.mark.parametrize(
    "corpus", [c for c in CORPORA if c.narrow], ids=lambda corpus: corpus.key
)
def test_a_run_that_names_no_reading_reads_every_one(corpus, loader_calls):
    unnarrowed = corpus.narrow(NamedReadings())
    assert not any(unnarrowed.values())
    assert unnarrowed.items() <= loader_calls(corpus).items()


def test_a_compared_reader_and_text_are_loaded_too(loader_calls):
    """B, C and D come from the same load as A."""
    options = loader_calls(
        corpora.POTEC,
        *("-p", "0", "-t", "0_b0"),
        *("--compare-participant", "1", "--compare-trial", "1_p2"),
        *("--compare-extra", "3:3_b4"),
    )
    assert options["readers"] == ["0", "1", "3"]
    assert options["texts"] == ["b0", "b4", "p2"]


def test_a_reading_from_tables_of_its_own_does_not_widen_the_load(
    loader_calls, tmp_path
):
    table = tmp_path / "b.csv"
    table.write_text("participant_id,trial_id,x,y,duration\nx_1,t1,1,1,100\n")
    options = loader_calls(
        corpora.POTEC,
        *("-p", "0", "-t", "0_b0"),
        *("--compare-participant", "x_1", "--compare-trial", "t1"),
        *("--compare-fixations", str(table)),
    )
    assert options["readers"] == ["0"]
    assert options["texts"] == ["b0"]


def test_without_a_participant_every_reader_is_read(loader_calls):
    options = loader_calls(corpora.POTEC, "-t", "0_b0")
    assert options["readers"] is None
    assert options["texts"] == ["b0"]


# What a corpus may say that none in the list says yet.


def test_a_screen_the_corpus_does_not_record_reads_as_assumed(monkeypatch):
    """A canvas its data fits is not a recorded monitor, so an overlay on it is
    cautioned like any assumed screen."""
    dataset = corpora.POTEC.datasets[0]
    assert declared_screen_provenance(dataset.choice) is Provenance.MEASURED
    unrecorded = replace(corpora.POTEC, screen_assumed=True)
    monkeypatch.setitem(
        dataset_registry.PUBLIC_DATASET_REGISTRY,
        dataset.choice,
        dataset_registry._registry_entry(unrecorded, dataset),
    )
    assert declared_screen_provenance(dataset.choice) is Provenance.ASSUMED


def test_a_dataset_with_a_paper_of_its_own_is_cited_by_it():
    paper = corpora.CITATIONS["potec"]
    dataset = replace(corpora.ONESTOP.datasets[0], citation=paper)
    key, cited = corpora._citation_of(corpora.ONESTOP, dataset)
    assert (key, cited) == (f"onestop_{dataset.variant}", paper)


def test_a_paper_of_many_authors_and_pages_is_written_as_apa_asks():
    """APA 7 names the first 19 of more than 20 authors, then the last."""
    paper = replace(
        corpora.CITATIONS["potec"],
        authors=tuple(("A.", f"Author{number}") for number in range(1, 23)),
        pages="10--20",
    )
    apa = paper.apa()
    assert "Author19, A., . . . Author22, A." in apa
    assert "Author20" not in apa
    assert "10–20" in apa
    assert "{10--20}" in paper.bibtex()
