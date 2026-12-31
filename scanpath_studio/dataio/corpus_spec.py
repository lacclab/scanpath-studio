"""How a public corpus describes itself to the app.

A corpus is one `PublicCorpus`, defined in ``<key>.py`` beside its loader and
listed in `corpora.CORPORA`. The Dataset library, links, `render`, the code
snippets, Compare, annotations and citations all read it from there, so a new
corpus needs no edit in any of them.

The loader functions are found by name in the corpus' module, from its ``key``:
``load_<key>``, ``normalize_<key>``, ``<key>_raw_frames``, ``<key>_present``,
``<key>_files`` and ``download_<key>``. Each takes the folder first and the
dataset's ``options`` as keywords. ``tests/test_corpora.py`` checks every corpus
in the list for them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from ..shared.citation import CorpusCitation

if TYPE_CHECKING:
    import pandas as pd

    from ..api import ScanpathData


@dataclass(frozen=True)
class LoaderOption:
    """One option of a corpus' loader: a keyword of ``load_<key>`` and a
    ``render`` flag, ``--<key>-<flag>``."""

    keyword: str
    flag: str
    help: str
    choices: tuple[str, ...] = ()
    #: What the loader uses when the option is left out, which a snippet
    #: spells out. ``None`` writes nothing.
    default: str | tuple[str, ...] | None = None
    repeatable: bool = False


@dataclass(frozen=True)
class NamedReadings:
    """The readings a ``render`` run draws, A's and the compared ones', so a
    loader can read only their files. Empty when the run names none."""

    participants: tuple[str, ...] = ()
    trials: tuple[str, ...] = ()


@dataclass(frozen=True)
class PublicDataset:
    """One dataset of a corpus: a row of **Select dataset**, with its own link,
    settings and annotations."""

    #: The stored name. Links, settings files and annotations keep it, so it
    #: never changes once released.
    choice: str
    #: The shown name, which the ``?corpus=`` slug is made from.
    short: str
    description: str
    #: The loader's keywords for this dataset (``{"release": "l1_wave1"}``).
    options: Mapping[str, Any] = field(default_factory=dict)
    #: What tells it from the corpus' other datasets: a key and its label.
    variant: str = ""
    variant_label: str = ""
    #: A ``?source=`` token of its own, in place of ``?source=corpus``.
    link_token: str = ""
    language: str = ""
    size: str = ""
    reading_note: str = ""
    published_counts: Mapping[str, int] = field(default_factory=dict)
    published_counts_source: str = ""
    #: The recorded monitor in px, where the corpus' datasets had different
    #: ones. The corpus' ``screen`` when ``None``.
    screen: tuple[int, int] | None = None
    #: On disk once downloaded: bytes, or text where they aren't pinned.
    download_size: int | str = ""
    #: What the Download button says instead of ``download_size``.
    download_hint: str = ""
    #: What the delete dialog calls the files, where several datasets read the
    #: same ones. The dataset's own name when empty.
    download_name: str = ""
    #: The paper to cite, where the corpus' datasets don't share one.
    citation: CorpusCitation | None = None
    #: What ``cite`` calls that paper, where several datasets share it.
    #: ``<corpus>_<variant>`` when empty.
    citation_name: str = ""


@dataclass(frozen=True)
class CorpusFamily:
    """A corpus of several datasets, as the Dataset library's one row and the
    docs describe it."""

    name: str
    variant_kind: str
    language: str
    download_size: int | str
    published_counts_source: str
    #: The counts that do not add up over the datasets (participants, texts).
    published_counts: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class PublicCorpus:
    """A public corpus, as every surface of the app reads it."""

    #: Names the module, its loader functions, the ``render`` flag and the snippet
    #: source.
    key: str
    short: str
    datasets: tuple[PublicDataset, ...]
    link: str
    #: The presentation monitor in px, of every dataset that names none of its
    #: own. ``screen_assumed`` marks a canvas the data fits, for a corpus that
    #: does not record its monitor.
    screen: tuple[int, int]
    #: The default folder, ``data/<corpus>``.
    folder: str
    folder_help: str
    #: The *Expected files* note, given a dataset's ``options``.
    expected_files: Callable[..., str]
    #: The ``render --<key>`` flag's help.
    cli_help: str
    screen_assumed: bool = False
    #: The screen of a load with the given options, where datasets differ.
    screen_of: Callable[..., tuple[int, int]] | None = None
    provides: str = ""
    license: str = ""
    family: CorpusFamily | None = None
    citation: CorpusCitation | None = None
    #: Sources outside the catalogue whose data is this corpus' too.
    also_from: frozenset[str] = frozenset()
    #: Its trials are recorded over several screens.
    multipart: bool = False
    #: The words and fixations mappings, where detection would pick others.
    schemas: tuple[Mapping[str, Any], Mapping[str, Any]] | None = None
    options: tuple[LoaderOption, ...] = ()
    #: The loader keywords that read only what `NamedReadings` needs.
    narrow: Callable[[NamedReadings], dict[str, Any]] | None = None
    #: Whether ``download=True`` goes with these loader keywords.
    downloads: Callable[[Mapping[str, Any]], bool] = lambda _options: True
    #: The folder box's session key is ``<folder_key>_dir``; ``key`` when empty.
    folder_key: str = ""

    @property
    def folder_prefix(self) -> str:
        """The prefix of the folder box's session keys."""
        return self.folder_key or self.key

    def screen_for(self, options: Mapping[str, Any]) -> tuple[int, int]:
        """The screen a load with these loader keywords is drawn on."""
        if self.screen_of is None:
            return self.screen
        keywords = {option.keyword for option in self.options}
        return self.screen_of(**{k: v for k, v in options.items() if k in keywords})

    def _function(self, name: str) -> Callable[..., Any]:
        module = import_module(f"{__package__}.{self.key}")
        return cast("Callable[..., Any]", getattr(module, name))

    def load(self, root: str | Path, **options: object) -> ScanpathData:
        """``load_<key>``: the normalized tables."""
        return cast("ScanpathData", self._function(f"load_{self.key}")(root, **options))

    def raw_frames(
        self, root: str | Path, dataset: PublicDataset
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """The dataset's tables before normalization."""
        read = self._function(f"{self.key}_raw_frames")
        return cast("tuple[pd.DataFrame, pd.DataFrame]", read(root, **dataset.options))

    def normalize(
        self, words: pd.DataFrame, fixations: pd.DataFrame, *, names: str
    ) -> ScanpathData:
        """The normalized tables of `raw_frames`."""
        normalize = self._function(f"normalize_{self.key}")
        return cast("ScanpathData", normalize(words, fixations, names=names))

    def present(self, root: str | Path, dataset: PublicDataset) -> bool:
        """Whether ``root`` holds every file the dataset's load needs."""
        return bool(self._function(f"{self.key}_present")(root, **dataset.options))

    def files(self, root: str | Path, dataset: PublicDataset) -> list[Path]:
        """The dataset's files in ``root``, all that deleting it may remove."""
        found = self._function(f"{self.key}_files")(root, **dataset.options)
        return cast("list[Path]", found)

    def download(self, root: str | Path, dataset: PublicDataset) -> object:
        """Fetch the dataset's files into ``root``."""
        return self._function(f"download_{self.key}")(root, **dataset.options)
