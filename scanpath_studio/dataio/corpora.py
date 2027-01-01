"""The public corpora the app offers, in the order it lists them.

To add one, write its module (`corpus_spec` says what it holds) and list its key
in `corpus_keys.PUBLIC_CORPUS_KEYS`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from importlib import import_module
from types import MappingProxyType

from ..shared.citation import CorpusCitation
from ..shared.constants import FIXED_SOURCE_NAMES
from .corpus_keys import PUBLIC_CORPUS_KEYS
from .corpus_spec import PublicCorpus, PublicDataset


def _definition(key: str) -> PublicCorpus:
    module = import_module(f".{key}", __package__)
    corpus = getattr(module, key.upper())
    if not isinstance(corpus, PublicCorpus) or corpus.key != key:
        raise ValueError(
            f"{module.__name__} must define a PublicCorpus with key {key!r}"
        )
    return corpus


CORPORA = tuple(_definition(key) for key in PUBLIC_CORPUS_KEYS)

_DATASETS: Mapping[str, tuple[PublicCorpus, PublicDataset]] = MappingProxyType(
    {
        dataset.choice: (corpus, dataset)
        for corpus in CORPORA
        for dataset in corpus.datasets
    }
)

#: Each public dataset's stored name → the name it is shown by.
PUBLIC_DATASET_NAMES: Mapping[str, str] = MappingProxyType(
    {choice: dataset.short for choice, (_, dataset) in _DATASETS.items()}
)

#: The ``?source=`` tokens public datasets have of their own → the dataset. The
#: others travel as ``?source=corpus&corpus=<slug>``.
LINK_TOKENS: Mapping[str, str] = MappingProxyType(
    {
        dataset.link_token: choice
        for choice, (_, dataset) in _DATASETS.items()
        if dataset.link_token
    }
)

#: Every built-in data-source label, which no added dataset may take: the
#: fixed sources and every public corpus. ``app.reserved_source_names`` reads
#: the same set from the live registry; this copy is for callers that must not
#: import the app (`api.add_dataset`), and a test holds the two equal.
RESERVED_SOURCE_NAMES = FIXED_SOURCE_NAMES | frozenset(PUBLIC_DATASET_NAMES)


def find_dataset(choice: str | None) -> tuple[PublicCorpus, PublicDataset] | None:
    """The public dataset stored as ``choice`` and its corpus, else ``None``."""
    return _DATASETS.get(choice or "")


def find_corpus(key: str) -> PublicCorpus | None:
    """The corpus with this ``key``, else ``None``."""
    return next((corpus for corpus in CORPORA if corpus.key == key), None)


def __getattr__(name: str) -> PublicCorpus:
    """Keep direct imports such as ``from .corpora import MECO`` available."""
    if name.isupper() and (corpus := find_corpus(name.lower())) is not None:
        return corpus
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _citation_of(
    corpus: PublicCorpus, dataset: PublicDataset
) -> tuple[str, CorpusCitation]:
    """The paper to cite for ``dataset``, under its key in `CITATIONS`."""
    if dataset.citation is not None:
        return f"{corpus.key}_{dataset.variant}", dataset.citation
    if corpus.citation is None:
        raise ValueError(f"{corpus.short} names no paper to cite.")
    return corpus.key, corpus.citation


#: Every paper ``cite`` can add, by the name it takes: a corpus' key, with the
#: dataset's own where each has its paper.
CITATIONS: Mapping[str, CorpusCitation] = MappingProxyType(
    dict(_citation_of(*found) for found in _DATASETS.values())
)


def citation_key(source: str | None) -> str | None:
    """The `CITATIONS` key of the public corpus a data source is, else ``None``.

    ``source`` is the dataset picker's token (``data_source_choice``), matched
    exactly. The sample data is OneStop's, so it cites OneStop. A dataset the
    user added is their own, so it has none, even one named as a built-in
    source is shown. The caller rules out one named exactly as a token, and
    takes a name read from a file through `constants.builtin_token` first.
    """
    if (found := find_dataset(source)) is not None:
        return _citation_of(*found)[0]
    return next((corpus.key for corpus in CORPORA if source in corpus.also_from), None)


def in_text_citation(sources: Iterable[str]) -> str:
    """How a sentence cites ``sources`` (``Berzak et al., 2025``), each paper
    once, and ``""`` for none. The sources are tokens, as in `citation_key`."""
    keys = [key for source in sources if (key := citation_key(source)) is not None]
    return "; ".join(dict.fromkeys(CITATIONS[key].in_text() for key in keys))
