"""Session state that belongs to a dataset: one implementation of the swap.

The metadata tables and the trial annotations both belong to a dataset. The
session keys every reader uses hold the *selected* dataset's; every other
dataset's waits in a per-dataset store, and :meth:`DatasetStore.activate`
swaps them in and out when the selection changes, so a dataset never opens
with another's, and an edit touches only its own dataset. A dataset component
in every key would make each reader pass a dataset; the swap leaves them all
reading the one place they already read.

Each kind of state is one :class:`DatasetStore` with its own session keys and
four hooks for what its live state is: how to read it as a storable value,
clear it, attach a stored value, and what a first run does with state that has
no owner yet. The methods take the session mapping explicitly, so the swap is
testable on a plain dict.
"""

from __future__ import annotations

from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Generic, TypeVar

from ..shared.session_keys import (
    COMPARE_EXTRA_SLOTS,
    COMPARE_SOURCE_STATE_KEY,
    SAME_DATASET,
    compare_extra_filter_prefix,
    compare_extra_key,
)

Session = MutableMapping[Any, Any]
#: What one dataset's state is stored as: a mapping, empty when there is none.
V = TypeVar("V", bound=dict[Any, Any])

#: The add-dataset wizard's dataset, before it has a name. Never cached.
PENDING_DATASET = "\x00pending"
#: The key prefix for Compare's scanpath B filters
#: (``tabs._COMPARE_FILTER_PREFIX``) — not imported: `tabs` imports the
#: modules that import this one.
COMPARE_PREFIX = "cmp"
#: Each Compare filter prefix and the session key naming the dataset its
#: filters read: B's *Dataset B* picker, then C's and D's own.
COMPARE_PREFIX_SOURCES = MappingProxyType(
    {
        COMPARE_PREFIX: COMPARE_SOURCE_STATE_KEY,
        **{
            compare_extra_filter_prefix(slot): compare_extra_key(slot, "dataset")
            for slot in COMPARE_EXTRA_SLOTS
        },
    }
)
#: The Compare picker's "same dataset" answer (``data_source.THIS_DATASET``).
COMPARE_SAME_DATASET = SAME_DATASET


def _nothing(session: Session) -> None:
    """The default :attr:`DatasetStore.unowned` hook: leave the state be."""


@dataclass(frozen=True)
class DatasetStore(Generic[V]):
    """One kind of per-dataset session state and its swap.

    ``store_key`` holds every dataset's value but the selected one's
    (``{dataset: value}``); ``owner_key`` names the dataset the live state
    belongs to; ``revision_key`` is bumped on every change to the store — the
    recovery cache's cheap "did it change" test, since serializing every stored
    dataset on every rerun is not cheap.

    ``take`` reads the live state as a storable value (empty when there is
    none), ``clear`` empties it, ``put`` attaches a stored value (``None`` for
    a dataset with nothing stored), and ``unowned`` decides what a first
    activation does with live state no dataset owns yet.
    """

    store_key: str
    owner_key: str
    revision_key: str
    take: Callable[[Session], V]
    clear: Callable[[Session], None]
    put: Callable[[Session, V | None], object]
    unowned: Callable[[Session], None] = _nothing

    def owner(self, session: Session) -> str | None:
        """The dataset the live state belongs to, ``None`` before the first run."""
        owner = session.get(self.owner_key)
        return None if owner is None else str(owner)

    def stored(self, session: Session) -> dict[str, V]:
        """A copy of the store: every dataset's value but the selected one's."""
        store = session.get(self.store_key)
        return dict(store) if isinstance(store, dict) else {}

    def bump(self, session: Session) -> None:
        session[self.revision_key] = int(session.get(self.revision_key) or 0) + 1

    def write(self, session: Session, store: dict[str, V]) -> None:
        """Replace the store, bumping its revision."""
        session[self.store_key] = store
        self.bump(session)

    def activate(self, session: Session, dataset: str) -> bool:
        """Make ``dataset``'s value the live state; whether anything moved.

        Called by ``app.main`` on every run with the selected dataset. When the
        selection changed, the outgoing dataset's live state is filed under its
        name (or its entry dropped, when it has none), the live state is
        cleared, and the incoming dataset's value leaves the store for the live
        state. Live state with no owner yet goes to :attr:`unowned` instead.
        """
        dataset = str(dataset)
        owner = self.owner(session)
        if owner == dataset:
            return False
        store = self.stored(session)
        if owner is None:
            self.unowned(session)
        else:
            value = self.take(session)
            if value:
                store[owner] = value
            else:
                store.pop(owner, None)
            self.clear(session)
        session[self.owner_key] = dataset
        self.put(session, store.pop(dataset, None))
        self.write(session, store)
        return True

    def begin_pending(self, session: Session) -> None:
        """Start the add-dataset wizard's dataset with nothing of its own."""
        store = self.stored(session)
        if PENDING_DATASET in store:
            store.pop(PENDING_DATASET)
            self.write(session, store)

    def adopt_pending(self, session: Session, dataset: str) -> None:
        """✅ Add dataset: the wizard's live state becomes ``dataset``'s.

        Only while the wizard's dataset is the selected one — relabelling
        another dataset's state as the new one's would move it — and the new
        dataset starts clean: a stale value left under its name is dropped,
        not merged (``wizard.safe_dataset_name`` keeps such names from being
        chosen). The next run's :meth:`activate` then has nothing to swap.
        """
        self.begin_pending(session)
        if self.owner(session) != PENDING_DATASET:
            return
        store = self.stored(session)
        store.pop(str(dataset), None)
        session[self.owner_key] = str(dataset)
        self.write(session, store)

    def forget(self, session: Session, dataset: str) -> None:
        """A removed dataset's value goes with it."""
        dataset = str(dataset)
        store = self.stored(session)
        store.pop(dataset, None)
        if self.owner(session) == dataset:
            self.clear(session)
            session.pop(self.owner_key, None)
        self.write(session, store)

    def rename(self, session: Session, old: str, new: str) -> bool:
        """Move ``old``'s value to ``new``; whether it moved.

        Saving a drawn scanpath moves the draft's state to the dataset it
        becomes (``app._save_authored_dataset``). Refuses — changing nothing —
        when ``new`` already holds a value of its own, which the move would
        otherwise overwrite; the saved dataset's key comes from
        ``wizard.new_dataset_token``, which takes a fresh ``upload-…`` key, so
        it never does.
        """
        old, new = str(old), str(new)
        if old == new:
            return True
        store = self.stored(session)
        if new in store or self.owner(session) == new:
            return False
        if old in store:
            store = {
                (new if key == old else key): value for key, value in store.items()
            }
        if self.owner(session) == old:
            session[self.owner_key] = new
        self.write(session, store)
        return True

    def value_for(self, session: Session, dataset: str) -> V | None:
        """``dataset``'s value — the live state's, while it is selected."""
        dataset = str(dataset)
        if self.owner(session) == dataset:
            return self.take(session)
        return self.stored(session).get(dataset)

    def compare_dataset(self, session: Session, prefix: str) -> str | None:
        """The *other* dataset the filters under key ``prefix`` read, if any.

        The main pool's filters read the live state. Compare mode's scanpaths
        B, C and D (`COMPARE_PREFIX_SOURCES`) can each come from another
        dataset, and then their filters must read *that* dataset's stored
        value, not A's. ``None`` means the live state.
        """
        source_key = COMPARE_PREFIX_SOURCES.get(prefix)
        if source_key is None:
            return None
        other = session.get(source_key)
        if (
            not other
            or other == COMPARE_SAME_DATASET
            or str(other) == self.owner(session)
        ):
            return None
        return str(other)

    def by_dataset(self, session: Session) -> dict[str, V]:
        """Every dataset's value, the selected one's live: ``{dataset: value}``.

        What the recovery cache writes. The add wizard's unnamed dataset is
        left out — it is not a dataset yet, and a restart discards the wizard —
        and so is a dataset with nothing in it.
        """
        store = self.stored(session)
        owner = self.owner(session)
        if owner is not None:
            store[owner] = self.take(session)
        store.pop(PENDING_DATASET, None)
        return {name: value for name, value in store.items() if value}
