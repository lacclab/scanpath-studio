from __future__ import annotations

import contextlib
import functools
import glob
import hashlib
import io
import itertools
import json
import logging
import math
import os
import re
import string
import threading
import uuid
import warnings
import weakref
import zipfile
from collections import OrderedDict
from collections.abc import (
    Callable,
    Collection,
    Generator,
    Hashable,
    Iterable,
    Mapping,
    Sequence,
)
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import (
    IO,
    TYPE_CHECKING,
    Any,
    NamedTuple,
    TypedDict,
    TypeGuard,
    TypeVar,
    assert_never,
    cast,
)

import numpy as np
import pandas as pd

from ..figures.figure_style import DEFAULT_FIGURE_SIZE, DRAWABLE_PX_LIMIT
from ..shared import lazy_streamlit, progress
from ..shared.constants import (
    BOTH_EYES,
    BYTES_PER_MB,
    DEFAULT_STIMULUS_IMAGE_PATTERN,
    ONESTOP_CELL_PX,
    ONESTOP_FEEDBACK_CENTER_PX,
    ONESTOP_FIRST_BASELINE_PX,
    ONESTOP_FONT_FAMILY,
    ONESTOP_FONT_PX,
    ONESTOP_LINE_PITCH_PX,
    ONESTOP_PARAGRAPH_LEFT_PX,
    RECORDED_SACCADE_COLUMNS,
    SAMPLE_INDEX,
    SOURCE_FILE_COLUMN,
    UPLOAD_FILE_TYPES,
    WORD_KEY,
    plural,
    upload_limit_mb,
)
from . import fixation_source, sample_store
from .column_names import (
    COMPOSITE,
    COMPUTED,
    CONVERTED,
    FRACTION_NOTE,
    GENERATED,
    MAPPED,
    ColumnNames,
    SourceName,
)
from .data_fields import (
    ALL_UNIT_KEYS,
    ALTERNATIVES,
    BROUGHT_MEASURES,
    FIELD,
    FIELDS,
    NUMERIC_SCHEMA_FIELDS,
    READING_MEASURE_COLUMNS,
    READING_MEASURE_KEYS,
    ROW_WORD_ORDER,
    SCREEN_SIZE_KEY,
    SCREEN_SIZE_TABLES,
    TIME_UNITS,
    TOTAL_SKIP,
    UNFIXATED_BLANK_MEASURES,
    UNIT_KEYS,
    UNIT_SUFFIX,
    VALUES,
    Field,
    TableKind,
    TableName,
    Value,
    column_fields,
    unit_key,
)
from .multipart import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    COMBINED_SCREEN,
    PARENT_KEY,
    SCREEN_FIXATION_ID,
    SCREEN_ID,
    SCREEN_INDEX,
    SCREEN_TIMESTAMP,
    combined_rows,
    counted_once,
    grouping_columns,
    normalize_screen_identity,
    part_catalog,
    validate_matching_parts,
)
from .r_files import (
    R_SUFFIXES,
    TableFile,
    is_r_file,
    table_columns,
    table_kinds,
    table_source,
)
from .rda import RDataError
from .text_files import (
    AUTOMATIC,
    FALLBACK_ENCODINGS,
    TEXT_SUFFIXES,
    TextFormat,
    format_problems,
    guessed_encoding_note,
    standard_source,
)

if TYPE_CHECKING:
    from typing import NoReturn, Protocol, SupportsIndex, TypeAlias

    from _typeshed import WriteableBuffer

    from .table_cleaning import Cleaned
    from .trial_filters import TrialFilters

    #: A table to read: a path (``str`` or ``os.PathLike``), or an open binary
    #: or text stream (an upload, a zip member, a re-headed copy). Gradual on
    #: purpose: the readers duck-type it and hand it on to pandas, pyarrow and
    #: `zipfile`, each of which accepts its own subset of those.
    _TableSource: TypeAlias = Any
    #: The frames a derived output was made from (`assign_derived`).
    _Parents = pd.DataFrame | Iterable[pd.DataFrame | None] | None

    _Sub_contra = TypeVar("_Sub_contra", contravariant=True)
    _S = TypeVar("_S")

    class _Searchable(Protocol[_Sub_contra]):
        """A ``str`` or ``bytes``: what `_unquoted_line_end` scans."""

        def find(
            self,
            sub: _Sub_contra,
            start: SupportsIndex | None = ...,
            end: SupportsIndex | None = ...,
            /,
        ) -> int: ...


_LOGGER = logging.getLogger(__name__)

_T = TypeVar("_T")


class Hashed(NamedTuple):
    """A frame named by its content (`frame_fingerprint`): its row count, its
    column names and an ordered digest of every row — ``""`` for a frame with
    no cells, whose shape and columns are then its whole content."""

    rows: int
    columns: tuple[str, ...]
    digest: str


class Assigned(NamedTuple):
    """A frame named by where it came from (`assign_fingerprint`): ``ident``
    determines its content."""

    ident: Hashable


#: A frame's fingerprint. Two frames share one only when they hold the same
#: data; a tuple, so it is a cache key and spells itself as JSON.
FrameKey = Assigned | Hashed
#: No frame at all, keyed like a frame with neither rows nor columns.
EMPTY_KEY = Hashed(0, (), "")

#: Fingerprints the app *knows* rather than computes, so a
#: large frame is not re-hashed on every rerun. `id → (weakref, fingerprint |
#: None)`; the weak ref is what makes the id key safe (a reissued id finds a
#: dead ref), so an entry lives exactly as long as its frame. Three kinds:
#:
#: * **assigned** (`assign_fingerprint`): an ID from where the frame came from —
#:   a loader's source token (`stamp_source` / `adopt_source`), a `frame_cache`
#:   slot + key, a derivation and its parents (`assign_derived`), the files a
#:   stored dataset was read from (`persistence._stored_versions`), or a token
#:   of its own for a frame made once and kept (`assign_new`). Free, and
#:   exact as long as the ID determines the content, which each producer
#:   guarantees.
#: * **vouched** (`vouch_for_frames`, value `None`): a long-lived frame nothing
#:   writes into (tests/test_frame_immutability.py) — hashed in full once, the
#:   first time it is asked for, then remembered.
#: * anything else is hashed in full on every call, so a frame edited in place
#:   between two calls (a script's own frame, given to the API) is seen.
#:
#: An entry is never overwritten: one object keeps one ID, so a frame a
#: producer hands back unchanged (an input returned as is) keeps its own.
#: Process-wide on purpose — every kind depends only on content. An entry
#: assumes its frame is never written into while it lives (no in-place
#: ``frame[col] = …``): copy instead, or the caches downstream serve
#: pre-mutation results.
_STABLE_FINGERPRINTS: dict[int, tuple[weakref.ref[Any], FrameKey | None]] = {}
#: Dead entries are swept once the registry grows past this. Not a cap — an
#: entry is only bookkeeping for a frame that is still alive.
_STABLE_FINGERPRINTS_SWEEP = 64
#: Guards every iteration/mutation of `_STABLE_FINGERPRINTS` above. The dict is
#: process-wide, so two script runs can reach `_register_fingerprints` at once —
#: a superseded run's build publishing beside the run that replaced it, or two
#: sessions' runs — though no build is ever shared *across* sessions
#: (`frame_cache`'s identity includes the session's own store). An unlocked
#: `.items()` iteration racing another thread's insert raises `RuntimeError:
#: dictionary changed size during iteration`. Plain `.get` reads
#: (`frame_fingerprint` below) need no lock under the GIL — only the
#: sweep-and-insert and the write-back do.
_STABLE_FINGERPRINTS_LOCK = threading.Lock()


def _frame_parts(value: object) -> list[tuple[object, pd.DataFrame]]:
    """``(label, frame)`` for each non-empty frame in a frame, dict or tuple."""
    if isinstance(value, pd.DataFrame):
        items = [(0, value)]
    elif isinstance(value, dict):
        items = list(value.items())
    elif isinstance(value, (tuple, list)):
        items = list(enumerate(value))
    else:
        return []
    return [
        (label, frame)
        for label, frame in items
        if isinstance(frame, pd.DataFrame) and not frame.empty
    ]


def _register_fingerprints(
    entries: list[tuple[pd.DataFrame, FrameKey | None]],
) -> None:
    """Record known fingerprints, never replacing one a frame already has."""
    with _STABLE_FINGERPRINTS_LOCK:
        if len(_STABLE_FINGERPRINTS) > _STABLE_FINGERPRINTS_SWEEP:
            for dead in [
                k for k, (ref, _) in _STABLE_FINGERPRINTS.items() if ref() is None
            ]:
                _STABLE_FINGERPRINTS.pop(dead, None)
        for frame, value in entries:
            current = _STABLE_FINGERPRINTS.get(id(frame))
            if current is not None and current[0]() is frame:
                continue
            _STABLE_FINGERPRINTS[id(frame)] = (weakref.ref(frame), value)


def vouch_for_frames(value: object) -> None:
    """Mark long-lived frames as never written in place.

    Each is hashed in full the first time its fingerprint is asked for, and that
    answer is kept for as long as the frame lives — for a frame the app holds
    run after run without knowing where it came from, such as a metadata table
    attached to a dataset.
    """
    _register_fingerprints([(frame, None) for _, frame in _frame_parts(value)])


def _known(frame: pd.DataFrame) -> bool:
    """Whether ``frame`` has an entry in `_STABLE_FINGERPRINTS`."""
    entry = _STABLE_FINGERPRINTS.get(id(frame))
    return entry is not None and entry[0]() is frame


def registered(frame: object) -> bool:
    """Whether ``frame`` is in the fingerprint registry, named or vouched for,
    so asking for its fingerprint hashes it at most once in its life."""
    return isinstance(frame, pd.DataFrame) and _known(frame)


def assigned_name(frame: object) -> Hashable | None:
    """The ``ident`` ``frame`` was named by (`Assigned`), without hashing
    anything; ``None`` for a frame nobody named."""
    entry = _STABLE_FINGERPRINTS.get(id(frame))
    if entry is None or entry[0]() is not frame or not isinstance(entry[1], Assigned):
        return None
    return entry[1].ident


@contextlib.contextmanager
def frames_held(*frames: pd.DataFrame | None) -> Generator[None]:
    """Treat a caller's ``frames`` as unchanging for one call, then forget them.

    Inside, each is hashed in full at most once, however many steps key on it
    (a bulk export slices every reading out of the same tables). On the way out
    the ones this scope vouched for leave the registry, so a frame its caller
    edits before the next call is hashed afresh. A frame already known keeps
    its entry.
    """
    new = [f for f in frames if isinstance(f, pd.DataFrame) and not _known(f)]
    if not new:
        yield
        return
    held: dict[int, weakref.ref[Any]] = {}
    with _STABLE_FINGERPRINTS_LOCK:
        for frame in new:
            if id(frame) not in held and not _known(frame):
                held[id(frame)] = weakref.ref(frame)
                _STABLE_FINGERPRINTS[id(frame)] = (held[id(frame)], None)
    try:
        yield
    finally:
        with _STABLE_FINGERPRINTS_LOCK:
            for key, ref in held.items():
                entry = _STABLE_FINGERPRINTS.get(key)
                if entry is not None and entry[0] is ref:
                    del _STABLE_FINGERPRINTS[key]
        # Their reading codes go too: nothing will ask for them by this ID.
        alive = {key: ref() for key, ref in held.items()}
        with _KEY_CODES_LOCK:
            for ident in [
                ident
                for ident, entry in _KEY_CODES_MEMO.items()
                if alive.get(ident[0]) is not None and entry[0]() is alive[ident[0]]
            ]:
                del _KEY_CODES_MEMO[ident]


def assign_fingerprint(frame: pd.DataFrame, ident: Hashable) -> None:
    """Give ``frame`` the fingerprint ``Assigned(ident)`` instead of a hash.

    ``ident`` must determine the frame's content — two frames with the
    same ``ident`` are taken to be identical, which is exactly what makes the
    caches downstream reuse a result. A frame that already has a fingerprint
    keeps it.
    """
    if isinstance(frame, pd.DataFrame) and not frame.empty:
        _register_fingerprints([(frame, Assigned(ident))])


#: The `DataFrame.attrs` entry a cached loader labels its frames with.
#: Only a carrier: the loader's cache hands out a new frame per call, and `attrs`
#: survive the copy, so the label reaches the caller — where `adopt_source`
#: takes it off again before the frame goes anywhere else. Never read anywhere
#: but there: pandas copies `attrs` onto every frame derived from this one, so a
#: label left on would follow a filtered or edited copy that is not the source.
SOURCE_TOKEN_ATTR = "_sps_source_token"


def stamp_source(value: _T) -> _T:
    """Label a loader's frames with a fresh random token, for `adopt_source`.

    Call it on the return value **inside** a cached loader that gives each caller its own
    frames (``st.cache_data``, or copies of a shared resource): the token is drawn
    once per real load, so every cache hit carries the same one and a reload — a
    new upload, another read plan, a cleared cache — a new one.
    Returns ``value``.
    """
    token = uuid.uuid4().hex
    for label, frame in _frame_parts(value):
        frame.attrs[SOURCE_TOKEN_ATTR] = (token, label)
    return value


def adopt_source(*frames: pd.DataFrame | None) -> None:
    """Turn a loader's `stamp_source` label into each frame's fingerprint.

    Call it where a loader's frames come out, before anything derives from them.
    The label comes off the frame, so nothing made from it inherits the token;
    the fingerprint stays with this object only.
    """
    for frame in frames:
        if not isinstance(frame, pd.DataFrame):
            continue
        token = frame.attrs.pop(SOURCE_TOKEN_ATTR, None)
        if token is not None:
            assign_fingerprint(frame, ("source", token))


def assign_new(value: object, origin: str) -> None:
    """Name each frame in ``value`` that has no fingerprint yet by a token
    drawn for this call, labelled by its position.

    For frames made once and kept from then on, which no loader, cache slot or
    derivation names: a dataset ✏️ Edit dataset saves, a drawing saved as a
    dataset. The ID belongs to these objects alone, so it is exact; a frame
    already known keeps its own.
    """
    token = uuid.uuid4().hex
    _register_fingerprints(
        [
            (frame, Assigned((origin, token, label)))
            for label, frame in _frame_parts(value)
        ]
    )


def assign_derived(
    outputs: object, op: str, parents: _Parents, params: object = None
) -> None:
    """Fingerprint ``outputs`` by how they were made, not by hashing them.

    For a pure step — ``outputs`` determined by ``op``, the ``parents`` frames'
    content and ``params`` — the ID is ``(op, parent fingerprints, params)``,
    labelled by each output's position. An output that is one of its parents
    (a step with nothing to do) keeps the parent's fingerprint. ``params`` must
    be hashable after `hashable_key`; when it is not, the outputs are simply
    hashed like any other frame.
    """
    parent_ids = {id(p) for p in _as_frames(parents)}
    if all(id(frame) in parent_ids for _, frame in _frame_parts(outputs)):
        return  # nothing new to name (a step with nothing to do)
    key = hashable_key(params)
    if not _plain(key):
        return
    parent_keys = tuple(frame_fingerprint(p) for p in _as_frames(parents))
    # Digested: every cache downstream hashes its key on every call, and the
    # settings can be long (the filter's full trial list), so the ID stays
    # small however much went into it. `repr` is stable for what `hashable_key`
    # leaves: tuples of plain values, sets and dicts already sorted.
    digest = hashlib.blake2b(
        repr((op, parent_keys, key)).encode(), digest_size=16
    ).hexdigest()
    for label, frame in _frame_parts(outputs):
        if id(frame) not in parent_ids:
            assign_fingerprint(frame, ("derived", op, digest, label))


#: What a derived ID's settings may hold: values whose `repr` is their content.
#: Anything else — an object whose `repr` is its address, a Series — could
#: name two different settings the same way, so it is hashed instead.
_PLAIN_TYPES = (str, int, float, bool, type(None), np.generic, pd.Timestamp)


def _plain(value: object) -> bool:
    if isinstance(value, tuple):
        return all(_plain(v) for v in value)
    return isinstance(value, _PLAIN_TYPES)


def _as_frames(value: _Parents) -> tuple[Any, ...]:
    if isinstance(value, pd.DataFrame) or value is None:
        return (value,)
    return tuple(value)


def hashable_key(value: object) -> object:
    """``value`` as a hashable, order-free key part (sets and dicts sorted)."""
    if isinstance(value, dict):
        return tuple(sorted(((str(k), hashable_key(v)) for k, v in value.items())))
    if isinstance(value, (set, frozenset)):
        return tuple(sorted((hashable_key(v) for v in value), key=repr))
    if isinstance(value, (list, tuple)):
        return tuple(hashable_key(v) for v in value)
    return value


def set_digest(items: Iterable[object]) -> str:
    """An exact, order-free cache-key part for a large set of keys.

    Unlike ``hash(frozenset(...))``, two different sets never share a key
    short of a BLAKE2 collision, so a cached result is never served for
    another set's readings."""
    digest = hashlib.blake2b(digest_size=16)
    for part in sorted(repr(item) for item in items):
        digest.update(part.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


#: Session-state home of the no-copy frame caches, one entry per slot.
_FRAME_CACHE_KEY = "_sps_frame_cache"

#: "Latest request wins": the store key `(_LATEST_REQUESTED, slot)` — a tuple,
#: so it can never collide with a real (string) slot name — holds the most
#: recently *requested* key for that slot, recorded by
#: `frame_cache` on every call, hit or miss. A build that finishes only writes
#: `store[slot]` while this still names its own key; otherwise a newer request
#: has already been *made* — whether or not it has itself finished yet, or
#: ever will — and this build's (still-valid, still returned to its own
#: caller) result must not clobber it.
_LATEST_REQUESTED = "__requested__"

#: The store key `(_EARLIER, slot)` holds a slot's *earlier* entries
#: — `(key, value)` pairs, most recent first — when it was asked to `keep`
#: more than one. `store[slot]` stays the current entry, so a one-entry slot
#: holds nothing else.
_EARLIER = "__earlier__"


@dataclass
class _InFlight:
    done: threading.Event = field(default_factory=threading.Event)
    value: Any = None
    ok: bool = False
    #: Set only when the owner's build raised an ordinary ``Exception`` — never
    #: for a ``BaseException`` that isn't one (`progress.Cancelled`, Streamlit's
    #: `StopException`). See `_shared_build`.
    error: Exception | None = None


#: Builds in progress, so a rerun that asks for the same frame waits
#: for the one already running instead of starting a second. A click during a
#: long load abandons the running script and starts a new one at once
#: (`runner.fastReruns`); without this the new run would normalize the corpus
#: again beside the first. `st.cache_data` has the same guarantee through its own
#: per-key lock.
_INFLIGHT: dict[tuple[Any, ...], _InFlight] = {}
_INFLIGHT_LOCK = threading.Lock()

#: `lookup`/`publish` (see `_shared_build`) return/accept this to mean "no
#: cached value" — never `None`, since a legitimate result can itself be `None`.
_MISSING = object()


def _shared_build(
    ident: tuple[Any, ...],
    build: Callable[[], Any],
    *,
    lookup: Callable[[], Any] | None = None,
    publish: Callable[[Any], None] | None = None,
) -> object:
    """``build()``, run once for everyone asking for ``ident`` at the same time.

    A caller that finds a build running waits for it and reuses its result.
    If the owner's build raises an ordinary ``Exception``, that same exception
    is re-raised in every waiter too — the input hasn't changed, so rebuilding
    would just fail again the same way. Only a ``BaseException`` that is *not*
    an ``Exception`` (`progress.Cancelled`, Streamlit's `StopException`) means
    nobody actually finished the build, so a waiter then builds it itself.

    ``lookup``/``publish`` let a cache-shaped caller close the "latest
    request wins" race: a new owner calls ``lookup()`` right after winning
    ownership — a value another, faster build already published for this
    exact ``ident`` a moment earlier is reused without rebuilding — and a
    successful build calls ``publish(value)`` *before* the in-flight entry is
    popped, so "is this result still wanted, or has a newer request for this
    slot already been made" is decided while this ``ident`` still has exactly
    one owner. A joined waiter calls its own ``publish(entry.value)`` too:
    the owner's own decision was
    made against whatever key was latest *then*, and a request for this exact
    ``ident`` can itself become the latest again before the owner's entry is
    popped — without this, that waiter would still get the right *value* back
    but the store would never hold it.

    Neither ``lookup`` nor ``publish`` is called for a plain (non-cache) use
    of this function, and neither's own failure is allowed to leak the
    in-flight entry or hang every waiter forever: a failing ``lookup`` is
    treated as a miss
    (logged at debug, then built normally); a failing ``publish`` is logged as
    a warning and swallowed — the build itself already succeeded, ``entry.ok``
    is already ``True``, and its caller still gets its value either way.
    """
    while True:
        with _INFLIGHT_LOCK:
            entry = _INFLIGHT.get(ident)
            owner = entry is None
            if owner:
                entry = _InFlight()
                _INFLIGHT[ident] = entry
        if owner:
            return _own_shared_build(ident, entry, build, lookup, publish)
        # Waiting on a build another run started is this run's work too
        # — the owner reports into its own task, so without this a gated card
        # over the wait (the Corpus measures, opened afresh each run) never
        # shows. It is also a cancel checkpoint: a waiter whose own task was
        # cancelled stops here instead of waiting out a build it no longer
        # wants. A hit returned above, so an all-hit rerun never gets here.
        progress.report()
        entry.done.wait()
        if entry.ok:
            if publish is not None:
                _publish_quietly(
                    publish,
                    entry.value,
                    "_shared_build waiter publish failed for %r",
                    ident,
                )
            return entry.value
        if entry.error is not None:
            raise entry.error
        # The owner was cancelled or stopped, not merely wrong: nobody actually
        # built this. Loop back and become the new owner ourselves.


def _own_shared_build(
    ident: tuple[Any, ...],
    entry: _InFlight,
    build: Callable[[], Any],
    lookup: Callable[[], Any] | None,
    publish: Callable[[Any], None] | None,
) -> object:
    """The value `_shared_build`'s owner of ``entry`` returns: a ``lookup``
    hit, else ``build()``'s result, published.

    The whole body is one try/finally, so the registry pop and ``done.set()``
    ALWAYS run — whether ``lookup``, ``build`` or ``publish`` raises, or
    nothing does. Otherwise a raising ``publish`` (e.g.
    ``_register_fingerprints`` racing another session's concurrent insert)
    leaves the entry registered forever: every waiter already joined blocks in
    ``entry.done.wait()`` with no timeout and no Streamlit checkpoint to free
    it, and every later miss for this ``ident`` joins the same dead entry and
    hangs too.
    """
    try:
        hit = _lookup_or_missing(ident, lookup)
        if hit is not _MISSING:
            value = hit
        else:
            try:
                value = build()
            except BaseException as exc:
                if isinstance(exc, Exception):
                    entry.error = exc
                raise
        entry.value = value
        entry.ok = True
        # Only a build we actually ran gets published — a lookup hit
        # means the store already holds this exact key's value.
        if hit is _MISSING and publish is not None:
            # A WARNING, not DEBUG (the in-app log captures from INFO):
            # swallowed, a publish that keeps failing shows only as every
            # rerun rebuilding.
            _publish_quietly(
                publish,
                value,
                "_shared_build publish failed for %r; the built "
                "value is still returned, just not cached",
                ident,
            )
        return value
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT.pop(ident, None)
        entry.done.set()


def _lookup_or_missing(
    ident: tuple[Any, ...], lookup: Callable[[], Any] | None
) -> object:
    """``lookup()``'s value, or `_MISSING` when there is no ``lookup`` or it
    fails — a failing lookup is a miss, logged at debug."""
    if lookup is None:
        return _MISSING
    try:
        return lookup()
    except Exception:
        _LOGGER.debug(
            "_shared_build lookup failed for %r; building instead",
            ident,
            exc_info=True,
        )
        return _MISSING


def _publish_quietly(
    publish: Callable[[Any], None],
    value: object,
    message: str,
    ident: tuple[Any, ...],
) -> None:
    """Call ``publish(value)``, logging a failure as a warning and swallowing
    it — the value was built either way."""
    try:
        publish(value)
    except Exception:
        _LOGGER.warning(message, ident, exc_info=True)


def frame_cache(
    slot: str, key: Hashable, build: Callable[[], _T], *, keep: int = 1
) -> _T:
    """Return ``build()``'s result, reusing the last one while ``key`` holds.

    ``st.cache_data`` hands every caller a private **deep copy** of its result.
    That is the right default — it stops one part of the app corrupting
    another's data — but for the corpus-scale frames it buys nothing and costs a
    great deal: measured on the full OneStop reports, ~1.15 s and ~1.2 GB of
    allocate-and-discard on *every* rerun, i.e. on every widget touch, for data
    the app already had.

    Nothing writes into those frames in place. That is not an assumption:
    ``tests/test_frame_immutability.py`` captures them as the loader yields them,
    runs a full render and a rerun on top, and asserts they come back
    byte-identical — and the same file's canary proves the check would notice if
    they didn't. So this hands back **the object itself**.

    One entry per slot by default, deliberately: keeping the previous corpus
    alive beside the current one costs memory. ``keep`` raises that for a slot
    where going back is the common move (the normalized pair keeps two, so
    switching PoTeC → OneStop → PoTeC doesn't normalize PoTeC again — a ~20 s
    wait at OneStop scale). Falls back to calling ``build`` when there is no
    session state, which is what the headless API and the CLI see.

    Keys must be hashable (they are compared with ``==`` and stored as dict
    keys). Concurrent requests for the same slot + key share one build in
    flight (`_shared_build`); a build that finishes only *publishes* — writes
    the entry every later request for that key reuses — while its key is still
    the slot's most recently requested one ("latest request wins"),
    so a superseded build's late finish can never clobber a newer result. It
    still returns its value to its own caller either way.
    """
    try:
        store = lazy_streamlit.session_state().setdefault(_FRAME_CACHE_KEY, {})
    except (RuntimeError, AttributeError, KeyError) as exc:
        # No Streamlit runtime (api.py, cli.py, a bare import) — nothing to
        # cache into, and nothing that reruns. Logged rather than silent: the
        # symptom of catching this wrongly is a cache that simply never works,
        # which is invisible except as everything being slow.
        _LOGGER.debug("frame_cache falling back to a plain call: %s", exc)
        return build()
    # Record this as the slot's latest request on EVERY call — a hit
    # included, since "the user cancelled back to an earlier dataset" is a hit
    # for the slot's *current* entry, and without recording it here too an
    # abandoned build for a *different* key would still look, to its own late
    # `publish`, like nobody had asked for anything else since.
    with _INFLIGHT_LOCK:
        store[(_LATEST_REQUESTED, slot)] = key
    entry = store.get(slot)
    if entry is not None and entry[0] == key:
        return cast(_T, entry[1])
    if keep > 1:
        promoted = _promote_earlier(store, slot, key)
        if promoted is not _MISSING:
            return cast(_T, promoted)

    def _lookup() -> object:
        # A new owner re-checks the store before building — a
        # concurrent build for this exact key may have just published,
        # between our own miss above and winning ownership below.
        with _INFLIGHT_LOCK:
            current = store.get(slot)
        if current is not None and current[0] == key:
            return current[1]
        return _MISSING

    def _publish(value: object) -> None:
        if _store_if_latest(store, slot, key, value, keep=keep):
            # The key decides the value, so it is the value's ID too.
            _register_fingerprints(
                [
                    (frame, Assigned(("frame_cache", slot, key, label)))
                    for label, frame in _frame_parts(value)
                ]
            )

    # Shared with a build already running for this session, slot and key.
    return cast(
        _T,
        _shared_build((id(store), slot, key), build, lookup=_lookup, publish=_publish),
    )


def _promote_earlier(store: dict[Any, Any], slot: str, key: Hashable) -> object:
    """The value an earlier `frame_cache` entry of ``slot`` holds for ``key``,
    made current again — or `_MISSING` when no earlier entry has that key."""
    with _INFLIGHT_LOCK:
        earlier = store.get((_EARLIER, slot)) or []
        for index, (old_key, old_value) in enumerate(earlier):
            if old_key == key:
                # Promote it back to current; the entry it replaces
                # becomes the most recent earlier one.
                rest = earlier[:index] + earlier[index + 1 :]
                current = store.get(slot)
                store[(_EARLIER, slot)] = ([current] if current else []) + rest
                store[slot] = (old_key, old_value)
                return old_value
    return _MISSING


def _store_if_latest(
    store: dict[Any, Any], slot: str, key: Hashable, value: object, *, keep: int
) -> bool:
    """Whether ``key`` is still ``slot``'s latest request — and if so, ``value``
    is now the slot's current `frame_cache` entry, the one it replaces kept
    among the ``keep - 1`` earlier ones."""
    with _INFLIGHT_LOCK:
        wins = bool(store.get((_LATEST_REQUESTED, slot), _MISSING) == key)
        if wins:
            previous = store.get(slot)
            if keep > 1 and previous is not None and previous[0] != key:
                earlier = [
                    item for item in store.get((_EARLIER, slot)) or [] if item[0] != key
                ]
                store[(_EARLIER, slot)] = [previous, *earlier][: keep - 1]
            store[slot] = (key, value)
    return wins


def forget_frame_cache(slot: str) -> None:
    """Drop one `frame_cache` slot's entries, when what it holds is no longer
    wanted — so a cached frame does not outlive its use in session state."""
    try:
        store = lazy_streamlit.session_state().get(_FRAME_CACHE_KEY)
    except (RuntimeError, AttributeError, KeyError):
        return  # No runtime: there is no cache.
    if store:
        with _INFLIGHT_LOCK:
            # A conversion already in flight must not repopulate a forgotten slot.
            store.pop((_LATEST_REQUESTED, slot), None)
            store.pop(slot, None)
            store.pop((_EARLIER, slot), None)


def clear_frame_cache() -> None:
    """Drop every no-copy frame cache entry.

    Called by ``app.clear_computation_cache`` alongside ``st.cache_data.clear``:
    the normalized frames are cached *here* rather than there, so clearing only
    Streamlit's cache would leave a just-deleted dataset's frames alive.
    """
    try:
        lazy_streamlit.session_state().pop(_FRAME_CACHE_KEY, None)
    except (RuntimeError, AttributeError, KeyError):
        pass  # No runtime: there is no cache to clear.


def frame_fingerprint(df: pd.DataFrame | None) -> FrameKey:
    """Exact, content-sensitive identity for a DataFrame.

    Used as an *explicit* ``@lazy_streamlit.cache_data`` key for functions that take an
    underscore-prefixed (un-hashed) frame argument — so Streamlit never re-hashes
    a multi-million-row frame on every rerun just to look up the cache.

    **Two frames share a fingerprint only when they are the same data**. It is
    one of:

    * `Assigned`: the ID the app gave the frame — from the loader that read
      it, the ``frame_cache`` entry that holds it, or the step that derived it
      (see ``_STABLE_FINGERPRINTS``). That is what keeps a corpus-sized frame
      from being hashed on every rerun;
    * otherwise `Hashed`: ``(rows, columns, digest)`` over **every** row, never a
      sample: a key from sampled rows lets a corrected re-upload of the same
      shape match the old file and be served its results — and its normalized
      tables, stored as the new dataset — without a word. A full hash costs
      ~60 ms per million rows, which is why the large frames on the rerun path
      are assigned an ID instead.

    The per-row hashes are digested **in order** rather than summed. Summing is
    order-invariant, so a frame and a ``sort_values`` of itself — same rows, same
    index labels, different order — would share a key while producing different
    results downstream.

    ``hash_pandas_object`` raises on columns of unhashable objects (lists/arrays —
    e.g. parquet-preserved span-index fields). We hash their Arrow encoding rather than
    drop the content signal entirely: zeroing the hash would collapse every frame
    of the same shape + columns to one fingerprint, serving stale cached results
    when switching between two such frames. If even that fails the key becomes
    *unique* rather than zero — an unhashable frame must miss the cache, not
    match every other frame of its shape.
    """
    if df is None:
        return EMPTY_KEY
    if df.empty:
        return Hashed(len(df), tuple(map(str, df.columns)), "")
    key = id(df)
    stable = _STABLE_FINGERPRINTS.get(key)
    if stable is not None and stable[0]() is not df:
        stable = None
    if stable is not None and stable[1] is not None:
        return stable[1]
    value = _compute_frame_fingerprint(df)
    if stable is not None:
        with _STABLE_FINGERPRINTS_LOCK:
            # Only while the entry is still the one read: a hold that ended
            # meanwhile (`frames_held`) has taken it out for good.
            if _STABLE_FINGERPRINTS.get(key) is stable:
                _STABLE_FINGERPRINTS[key] = (stable[0], value)
    return value


def share_dataset_fingerprint(entry: dict[str, Any]) -> str:
    """Portable identity for the three recording tables of an added dataset."""
    tables = tuple(entry.get(k) for k in ("words", "fixations", "raw_gaze"))
    keys = tuple(frame_fingerprint(table) for table in tables)
    return _share_dataset_digest(keys, tables)


#: The measures `measures.never_fixated` reads.
_TOTAL_SKIP_BASIS = frozenset({"n_fixations", "total_fixation_duration_ms"})


def _without_derived(table: pd.DataFrame) -> pd.DataFrame:
    """``table`` without a `total_skip_flag` derived from its other columns.

    A link's digest covers what the dataset holds. The derived column adds
    nothing to that, and a table loaded by a version that did not derive it
    has to match."""
    from ..analysis.measures import never_fixated

    if TOTAL_SKIP not in table.columns:
        return table
    derived = never_fixated(table)
    if derived is None or not table[TOTAL_SKIP].equals(derived):
        return table  # the dataset's own values
    return table.drop(columns=TOTAL_SKIP)


@lazy_streamlit.cache_data(show_spinner=False, max_entries=128)
def _share_dataset_digest(
    keys: tuple[FrameKey, ...],  # noqa: ARG001 — the cache key
    _tables: tuple[Any, ...],
) -> str:
    # A cache key may describe a local loader or path. Only table contents
    # belong on a link another installation must be able to verify.
    parts = [
        _compute_frame_fingerprint(_without_derived(table).reset_index(drop=True))
        if table is not None and not table.empty
        else None
        for table in _tables
    ]
    return (
        "v1-" + hashlib.blake2b(json.dumps(parts).encode(), digest_size=16).hexdigest()
    )


def _compute_frame_fingerprint(df: pd.DataFrame) -> Hashed:
    """The full content hash behind :func:`frame_fingerprint`."""
    cols = tuple(map(str, df.columns))
    n = len(df)

    def _hash(frame: pd.DataFrame) -> str:
        logical_types = [
            pd.api.types.infer_dtype(frame[col], skipna=True) for col in frame
        ]
        digest = hashlib.blake2b(json.dumps(logical_types).encode(), digest_size=16)
        try:
            per_row = pd.util.hash_pandas_object(frame, index=True)
        except TypeError:
            # Parquet restores a list cell as an ndarray. Preserve its full
            # contents, including long arrays whose printable repr is truncated.
            import pyarrow as pa

            table = pa.Table.from_pandas(
                frame, preserve_index=True
            ).replace_schema_metadata(None)
            digest.update(table.schema.serialize())
            for offset in range(0, len(table), 65536):
                for batch in table.slice(offset, 65536).combine_chunks().to_batches():
                    digest.update(batch.serialize())
            return digest.hexdigest()
        # Digest the per-row hashes in ORDER. Summing them is order-invariant,
        # so a frame and a `sort_values` of itself — same rows, same index
        # labels, different order — would share a key while yielding different
        # results downstream.
        digest.update(per_row.to_numpy(dtype="uint64").tobytes())
        return digest.hexdigest()

    try:
        return Hashed(n, cols, _hash(df))
    except Exception:
        # Fail CLOSED: a key nothing else can equal, so this frame simply doesn't
        # share a cache entry. A constant such as `(n, cols, 0, 0)` would fail
        # *open* — every frame of the same shape would collide.
        return Hashed(n, cols, uuid.uuid4().hex)


# ---------------------------------------------------------------------------
# Server-side OneStop data source.
#
# When the env var `ONESTOP_DATA_DIR` points at a OneStop lacclab export
# folder (containing `ia_Paragraph.csv.zip` and `fixations_Paragraph.csv.zip`),
# `load_onestop_server_bundle()` returns them as the (words, fixations) tuple
# the rest of the pipeline expects. The schema is identical to the bundled
# sample (the sample is a small subset of OneStop), so no extra normalisation
# is required.
#
# Drives the "OneStop (local export)" data source option in app.py, used by
# an external review-app deep-link integration (single pid+trial into this UI).
# ---------------------------------------------------------------------------

ONESTOP_DATA_DIR_ENV = "ONESTOP_DATA_DIR"


def onestop_data_dir() -> Path | None:
    """Resolved value of `$ONESTOP_DATA_DIR`, or `None` if unset/blank."""
    raw = os.environ.get(ONESTOP_DATA_DIR_ENV, "").strip()
    return Path(raw) if raw else None


def onestop_full_bundle_exists() -> bool:
    """True when the full OneStop CSV.zip exports are present (not just per-pid
    shards).

    When the whole corpus is available the app loads it once and filters in-app
    (so switching participant is instant); a shards-only setup must instead load
    one participant's shard at a time (it can't materialize the ~60 GB corpus)."""
    base = onestop_data_dir()
    if base is None:
        return False
    return (base / "ia_Paragraph.csv.zip").exists() and (
        base / "fixations_Paragraph.csv.zip"
    ).exists()


def _onestop_shard_paths(base: Path, pid: str) -> tuple[Path, Path]:
    """Resolved per-participant shard paths under `<base>/by_pid/`."""
    pid = pid.strip().lower()
    return (
        base / "by_pid" / "ia" / f"{pid}.parquet",
        base / "by_pid" / "fixations" / f"{pid}.parquet",
    )


def onestop_data_provenance(participant: str | None = None) -> dict[str, Any]:
    """Where the currently-loaded OneStop data came from, for the provenance panel
    (`data_page._render_data_provenance`).

    Parses `ONESTOP_DATA_DIR` (typically `…/onestop_<cohort>/reports/<source>/<date>/full/`)
    to surface cohort, export source (lacclab / public / osf), and date in the
    UI so reviewers can verify they're looking at the right export. Also
    reports the per-pid shard's mtime when a participant is set — that's the
    timestamp of the actual data the page is currently rendering.

    Returns an empty dict when `ONESTOP_DATA_DIR` is unset (i.e. the OneStop
    data source isn't in use — caller should suppress the provenance panel).
    """
    base = onestop_data_dir()
    if base is None:
        return {}

    info: dict[str, Any] = {"data_dir": str(base)}

    # Best-effort parse of the canonical path layout.
    parts = base.resolve().parts
    try:
        # Look for "reports" anchor and grab source/date after it.
        i = parts.index("reports")
        info["source"] = parts[i + 1]  # lacclab / public / osf
        info["date"] = parts[i + 2]  # YYYYMMDD
    except (ValueError, IndexError):
        pass
    for p in parts:
        if p.startswith("onestop_"):
            info["cohort"] = p.removeprefix("onestop_")  # L1 / L2
            break

    # Reports the per-pid shard's mtime when a participant is set — that's the
    # timestamp of the bytes the page is rendering right now.
    if participant:
        ia_shard, fix_shard = _onestop_shard_paths(base, participant)
        info["loaded_from"] = "per-participant Parquet file"
        info["ia_shard"] = str(ia_shard)
        info["fix_shard"] = str(fix_shard)
        if ia_shard.is_file():
            info["ia_shard_mtime"] = ia_shard.stat().st_mtime
        if fix_shard.is_file():
            info["fix_shard_mtime"] = fix_shard.stat().st_mtime
    else:
        ia_csv = base / "ia_Paragraph.csv.zip"
        fix_csv = base / "fixations_Paragraph.csv.zip"
        info["loaded_from"] = "full OneStop CSV export"
        if ia_csv.is_file():
            info["ia_shard"] = str(ia_csv)
            info["ia_shard_mtime"] = ia_csv.stat().st_mtime
        if fix_csv.is_file():
            info["fix_shard"] = str(fix_csv)
            info["fix_shard_mtime"] = fix_csv.stat().st_mtime
    return info


# The dataset card lists this step.
@lazy_streamlit.cache_data(show_spinner=False)
def load_onestop_server_bundle(
    participant: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load OneStop lacclab IA + fixation reports from `$ONESTOP_DATA_DIR`.

    Fast path — when `participant` is given and per-pid shards exist under
    `<ONESTOP_DATA_DIR>/by_pid/{ia,fixations}/<pid>.parquet`, load just that
    one participant (sub-second). Shards are generated by
    `python -m scanpath_studio.dataio.onestop_shard --data-dir <ONESTOP_DATA_DIR>`.

    Slow path — fall back to loading the full CSV.zip exports (~3 min, ~60 GB
    RAM for the L2 cohort). Used when no participant is specified, or when
    a deep link points at a pid whose shard hasn't been generated yet.
    """
    import streamlit as st  # the app's server bundle: it reports in the page

    progress.report()  # A miss — real work, so the gated card may show
    base = onestop_data_dir()
    if base is None:
        return pd.DataFrame(), pd.DataFrame()

    # Fast path: per-pid shards.
    if participant:
        ia_shard, fix_shard = _onestop_shard_paths(base, participant)
        ia_present = ia_shard.exists()
        fix_present = fix_shard.exists()
        if ia_present and fix_present:
            # Parse only the columns the mapping + registry keep.
            return stamp_source(
                (
                    with_onestop_font(read_mapped_table(ia_shard, kind="words")),
                    read_mapped_table(fix_shard, kind="fixations"),
                )
            )
        # NEVER fall through to the 15 GB load when a participant is named —
        # the deep link is for one pid only, so loading the whole cohort just
        # to discover the pid still has no data is pure waste. Surface a clear
        # error and stop. Common cause: pid was excluded from the IA report
        # (no exported reading data), or shards haven't been generated yet.
        missing = [
            f"{p.parent.name}/{p.name}"
            for p, ok in [(ia_shard, ia_present), (fix_shard, fix_present)]
            if not ok
        ]
        st.error(
            f"No data for participant {participant!r} on this server. Either they "
            f"have no reading data or its files ({', '.join(missing)}) are "
            "missing. The server's admin can regenerate the files with "
            "`python -m scanpath_studio.dataio.onestop_shard --data-dir <ONESTOP_DATA_DIR>`."
        )
        st.stop()

    # Slow path: full CSV.zip load.
    ia_path = base / "ia_Paragraph.csv.zip"
    fix_path = base / "fixations_Paragraph.csv.zip"
    if not ia_path.exists() or not fix_path.exists():
        st.error(
            f"OneStop data not found under {base}. Expected ia_Paragraph.csv.zip and "
            f"fixations_Paragraph.csv.zip."
        )
        return pd.DataFrame(), pd.DataFrame()
    # An IA report ships 174 columns and a fixation report 300, of which
    # normalization keeps 27 and 17. Parsing the rest pushes this path to
    # ~25 GB resident before a single measure is computed.
    words = read_mapped_table(ia_path, kind="words")
    fixations = read_mapped_table(fix_path, kind="fixations")
    return stamp_source((with_onestop_font(words), fixations))


def _column_and_unit(name: object) -> tuple[str, str | None]:
    """Split off a single trailing bracketed unit, scanning the header once."""
    text = str(name).rstrip()
    if text.endswith(("]", ")")):
        for i in range(len(text) - 2, -1, -1):
            if text[i] in "[(":
                return text[:i].rstrip(), text[i + 1 : -1].strip()
            if text[i] in "])":
                break
    return text, None


def _norm_col(name: object) -> str:
    """Fold a column name to its case- and separator-insensitive key.

    Lowercases and drops every non-alphanumeric char, so ``IA_LEFT``,
    ``ia_left``, ``Ia-Left`` and ``ia left`` all collapse to ``ialeft`` —
    letting auto-detection match real-world column names that differ only in
    capitalization or word separators.

    A trailing unit or coordinate-system block is dropped first:
    Tobii Pro Lab writes ``Fixation point X [DACS px]``, SMI BeGaze
    ``Fixation Duration [ms]``, Pupil Labs Neon ``fixation x [px]`` and Tobii
    Studio ``FixationPointX (MCSpx)``. Folding the brackets' *letters* into the
    key (``fixationpointxdacspx``) would make every one of them miss a candidate
    that names the same thing, sending three major vendors' exports to the
    manual mapping step. Only one trailing block goes — a bracket in the middle
    of a name is part of the name."""
    text, _ = _column_and_unit(name)
    return re.sub(r"[^a-z0-9]", "", text.lower())


_COL_SEPARATORS = re.compile(r"[^a-zA-Z0-9]+")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _col_tokens(name: object) -> list[str]:
    """Split a raw column name into its separator-delimited tokens (for
    ``pick_column``'s second pass), each folded like ``_norm_col``.

    The trailing-unit block is dropped from the *whole* name first, same as
    ``_norm_col`` — so a vendor's ``LEFT_px`` tokenizes to ``["left", "px"]``
    with the unit noise already gone, not left to coincidentally never match
    a candidate."""
    text, _ = _column_and_unit(name)
    # A CamelCase name (`BoxLeft`, `AoiTop`) has no separator to split
    # on, so a lower→upper case change counts as one.
    text = _CAMEL_BOUNDARY.sub(" ", text)
    return [tok.lower() for tok in _COL_SEPARATORS.split(text) if tok]


#: Columns that declare something of their own, normalized, so a part of their
#: name is never taken for a field: how the stimulus was drawn — its typeface
#: (`with_stimulus_font`, `with_onestop_title_weight`), the height of its lines
#: (`with_onestop_baselines`), the middle of its words (`with_onestop_centers`)
#: and its reading direction (``right_to_left``, which is not a decorated
#: ``left`` or ``right`` box edge) — and which screens are combined ones
#: (`multipart.COMBINED_SCREEN`, a flag and not a screen's name).
_DECLARING_COLUMNS = frozenset(
    {
        "stimulusfontpx",
        "stimulusfontfamily",
        "stimulusfontweight",
        "stimulusbaselinepx",
        "stimuluscenterpx",
        "righttoleft",
        "combinedscreen",
    }
)


def pick_column(
    df: pd.DataFrame, candidates: Iterable[str], *, skip_empty: bool = False
) -> str | None:
    """Return the first matching column name from a candidate list.

    Matching is case- and separator-insensitive (see ``_norm_col``). Candidate
    order is still priority order — the first candidate with any match wins (so
    EyeLink names keep beating Gazepoint), and among equally-normalized columns
    the leftmost one wins.

    ``skip_empty`` lets a later candidate win over an earlier one whose column
    holds no value — blank, NaN or EyeLink's ``.`` in every row. With no row
    that holds a value in any of them (a header alone, say) the order decides
    as usual.

    If nothing matches exactly, a second pass catches a vendor
    prefix or suffix on a known name — ``AOI_LEFT``, ``LEFT_px`` — by
    splitting each column on its separators and checking whether any *whole*
    token equals a candidate. There is no prefix vocabulary to maintain, and
    no substring matching, so ``top`` never matches ``stop_time`` (the whole
    token is ``stop``, not ``top``) and ``id`` never matches ``guid``. That
    still leaves real ambiguity — ``top_left_x`` and ``top_left_y`` both
    contain the token ``left``; ``max_x`` and ``fix_x`` both contain ``x`` —
    so the second pass is accepted only when it turns up **exactly one**
    column across every candidate in the list. Two or more survivors is
    ambiguity, and ambiguity means the manual mapping step, not a guess: the
    safety here is uniqueness, not a whitelist.

    Several survivors get one narrowing step before that verdict:
    keep only the ones spelled **entirely** in the list's own words — every
    token of the column is a token of some candidate. An AOI export's
    ``AOI_ID`` beside ``AOI_LEFT`` … ``AOI_BOTTOM`` is the case: all five carry
    the word-id candidate ``aoi``, but only ``AOI_ID``'s other token (``id``,
    from ``word_id`` / ``IA_ID``) belongs to the word-id list, while ``left``
    does not. The same uniqueness applies to what is left: one column, or
    none.

    A column that declares the stimulus typeface (``stimulus_font_px`` and
    its siblings), its direction (``right_to_left``) or a combined screen
    (``combined_screen``) counts toward that ambiguity but is never the answer:
    it is its own column, not a decorated ``stimulus`` (a trial or text id), box
    edge or screen id."""
    lookup: dict[str, str] = {}
    for col in df.columns:
        lookup.setdefault(_norm_col(col), col)
    candidates = list(candidates)
    hits = [
        hit for name in candidates if (hit := lookup.get(_norm_col(name))) is not None
    ]
    if hits:
        if skip_empty:
            return next((hit for hit in hits if _holds_values(df[hit])), hits[0])
        return hits[0]

    normed_candidates = {_norm_col(name) for name in candidates}
    survivors = [col for col in df.columns if normed_candidates & set(_col_tokens(col))]
    if len(survivors) > 1:
        vocabulary = {tok for name in candidates for tok in _col_tokens(name)}
        survivors = [col for col in survivors if set(_col_tokens(col)) <= vocabulary]
    if len(survivors) == 1 and _norm_col(survivors[0]) not in _DECLARING_COLUMNS:
        return survivors[0]
    return None


#: Milliseconds per unit, for a time column whose header names its unit —
#: Tobii Pro Lab's `Recording timestamp [μs]`, Pupil Labs Neon's
#: `start timestamp [ns]`. Auto-detection looks past that block (`_norm_col`);
#: this is what reads it.
_TIME_UNIT_MS = {
    "s": 1000.0,
    "sec": 1000.0,
    "secs": 1000.0,
    "seconds": 1000.0,
    "ms": 1.0,
    "msec": 1.0,
    "milliseconds": 1.0,
    "us": 1e-3,
    "µs": 1e-3,  # MICRO SIGN
    "μs": 1e-3,  # GREEK SMALL LETTER MU — what Tobii writes
    "microseconds": 1e-3,
    "ns": 1e-6,
    "nanoseconds": 1e-6,
}
#: Vendor time columns whose unit is in the manual, not the header: Gazepoint's
#: fixation start/duration and Pupil Labs Core's fixation onset are seconds.
_SECONDS_WITHOUT_A_SUFFIX = frozenset({"fpogd", "fpogs", "starttimestamp"})
#: Gazepoint's sample clock, ``TIME(2026/03/04 10:21:09.801)``: seconds since
#: the recording start written in the header's brackets, a date and not a unit.
_GAZEPOINT_TIME = re.compile(r"^\s*TIME\(\d{4}/\d{2}/\d{2}[^)]*\)\s*$", re.IGNORECASE)


def time_unit_ms(column: object, declared: str | None = None) -> float:
    """Milliseconds per unit of the time column named ``column``.

    A ``declared`` unit (a key of ``data_fields.TIME_UNITS``, set on the
    mapping) wins. Otherwise the unit is read from the header's trailing unit
    block (``[s]``, ``(ns)``, ``[μs]``) or, for a vendor column that carries
    none, from its documented unit. Anything else — no block, ``[ms]``, a block
    that names no time unit — is 1: the app's unit, and the only safe guess.
    """
    if declared:
        return _TIME_UNIT_MS[str(declared).lower()]
    if _GAZEPOINT_TIME.match(str(column)):
        return 1000.0
    _, unit = _column_and_unit(column)
    if unit is not None:
        return _TIME_UNIT_MS.get(unit.lower(), 1.0)
    return 1000.0 if _norm_col(column) in _SECONDS_WITHOUT_A_SUFFIX else 1.0


def declared_unit(schema: Mapping[str, Any] | None, field_key: str) -> str | None:
    """The unit ``schema`` declares for its time field ``field_key``, or
    ``None`` to read it from the column's header."""
    unit = (schema or {}).get(unit_key(field_key))
    return str(unit) if unit else None


def check_declared_units(table: str, schema: Mapping[str, Any] | None) -> list[str]:
    """A message for each unit ``schema`` declares that is not a time unit,
    or that declares the unit of a field this table has no time field for."""
    return [problem for _key, problem in _unit_problems(table, schema)]


def _unit_problems(
    table: str, schema: Mapping[str, Any] | None
) -> list[tuple[str, str]]:
    """:func:`check_declared_units`, each message with its unit key."""
    from .table_cleaning import setting_problems

    problems = [
        *_screen_size_problems(table, schema),
        *format_problems(schema),
        *setting_problems(schema),
    ]
    for key, unit in (schema or {}).items():
        if key not in ALL_UNIT_KEYS or not unit:
            continue
        if key not in UNIT_KEYS[TableKind(table)]:
            problems.append(
                (key, f"{key!r} declares a unit for no time field of this table")
            )
        elif str(unit).lower() not in TIME_UNITS:
            problems.append(
                (
                    key,
                    f"{key!r} is {unit!r}; a time unit is one of "
                    + ", ".join(TIME_UNITS),
                )
            )
    return problems


def _screen_size_problems(
    table: str, schema: Mapping[str, Any] | None
) -> list[tuple[str, str]]:
    """A message when the mapping's ``screen_size`` cannot be read, or is
    given for a table whose positions are never screen fractions."""
    if (schema or {}).get(SCREEN_SIZE_KEY) in (None, ""):
        return []
    if TableKind(table) not in SCREEN_SIZE_TABLES:
        return [
            (
                SCREEN_SIZE_KEY,
                f"{SCREEN_SIZE_KEY!r} is for Fixations and Raw gaze positions",
            )
        ]
    try:
        declared_screen_size(schema)
    except ValueError as exc:
        return [(SCREEN_SIZE_KEY, str(exc))]
    return []


def _as_ms(values: pd.Series, column: object, declared: str | None = None) -> pd.Series:
    """``values`` of the time column ``column`` converted to milliseconds."""
    # Nullable pandas and Arrow columns use pd.NA, which cannot be read
    # as a float by measures or replay. Keep missing times as numeric NaN.
    if isinstance(values.dtype, pd.api.extensions.ExtensionDtype) and values.hasnans:
        values = values.astype("float64")
    factor = time_unit_ms(column, declared)
    return values if factor == 1.0 else values * factor


def trial_mapping_columns(trial_mapping: object) -> list[Any]:
    """Column list behind a trial mapping — a plain column name or a list of
    names (the column-mapping UI returns a list when the user composes a
    unique trial ID from several columns)."""
    if isinstance(trial_mapping, str):
        return [trial_mapping]
    return list(cast("Iterable[Hashable]", trial_mapping))


#: Matches an otherwise-integer string with a spurious trailing ``.0`` —
#: exactly what a whole-number id column becomes once pandas has any reason to
#: read it as ``float64`` instead of ``int64``.
_WHOLE_FLOAT_ID = re.compile(r"^(-?\d+)\.0$")


def stable_id(series: pd.Series) -> pd.Series:
    """Cast an id column to the string every identity join compares it by.

    Plain ``.astype(str)`` spells the *same* id two ways when one file's id
    column is read as whole numbers and another's is read as decimals — and it
    takes only one blank cell anywhere in an otherwise-integer CSV column to
    flip the whole column from ``int64`` to ``float64``. A trial's Words table
    and its fixations report almost always come from two different exports, so
    this is not a rare corpus quirk: it is common for exactly one of the two to
    have that one blank cell the other does not. The trial picker, every
    metadata join, fixation-to-word assignment, and every
    filter then compare ``"101"`` against ``"101.0"`` as strings and find no
    match, even though both name the same trial.

    Dropping a trailing ``.0`` off an otherwise-integer string is the one
    collapse worth making here, and only where the ``.0`` is how *numbers* were
    written: a column read as decimals, a float cell in a mixed
    column, or a text column whose every whole number carries ``.0`` (an id
    column a script wrote out as floats). A text column that spells some whole
    numbers with ``.0`` and some without — ``"1"`` beside ``"1.0"`` — holds
    opaque ids, and every spelling in it stays as written. The rule reads the
    column's shape, not whether a ``"1"`` happens to sit beside a ``"1.0"``, so
    two tables of the same shape decide alike.
    """
    text = series.astype(str).str.strip()
    # A full match and a slice rather than a backreferenced `re.sub`, which
    # pandas runs per element in Python (5x slower per million rows).
    pointed = text.str.fullmatch(_WHOLE_FLOAT_ID).fillna(False).astype(bool)
    if not pointed.any():
        return text
    collapsed = text.mask(pointed, text.str.slice(stop=-2))
    if pd.api.types.is_float_dtype(series):
        return collapsed
    whole = text.str.fullmatch(r"-?\d+(?:\.0)?").fillna(False).astype(bool)
    if bool(pointed[whole].all()):
        return collapsed  # every whole number written as a float
    if series.dtype != object:
        return text
    # A mixed object column: a real float cell is a number, the rest are text.
    # By position, never by label — a concatenated frame repeats its labels.
    mask = pointed.to_numpy()
    keep = mask.copy()
    keep[mask] = [not isinstance(value, float) for value in series.to_numpy()[mask]]
    return collapsed.mask(keep, text)


_DIGITS_ONLY = re.compile(r"^\d+$")


def zero_padding_map(ids: Iterable[Any], reference: Iterable[Any]) -> dict[str, str]:
    """How ``ids`` would be spelled in ``reference``, when the only thing
    keeping the two apart is zero-padding.

    When one table reads ``007`` as text and another reads it as the number 7,
    every join between them matches nothing — words to fixations, a
    participant table to the data. Returns ``{"7": "007", …}`` for each id in
    ``ids`` whose zero-padded twin is in ``reference``, and ``{}`` whenever that
    is not the *only* story: if any id already matches as it is, if either side
    has two ids that differ only by padding (``1`` and ``01`` — genuinely
    different ids), or if the padded spelling is not all on one side. Nothing is
    renamed on a guess.
    """
    own = {str(v) for v in ids if pd.notna(v)}
    other = {str(v) for v in reference if pd.notna(v)}
    if not own or not other or own & other:
        return {}

    def by_value(values: set[Any]) -> dict[str, Any] | None:
        keyed: dict[str, Any] = {}
        for value in values:
            if _DIGITS_ONLY.match(value):
                key = value.lstrip("0") or "0"
                if key in keyed:
                    return None
                keyed[key] = value
        return keyed

    mine, theirs = by_value(own), by_value(other)
    if mine is None or theirs is None:
        return {}
    shared = mine.keys() & theirs.keys()
    if not shared or any(len(mine[k]) >= len(theirs[k]) for k in shared):
        return {}
    return {mine[k]: theirs[k] for k in shared}


#: The separator between the parts of a composite id, and the escape that lets a
#: part contain it. See :func:`compose_id`.
COMPOSITE_SEPARATOR = "_"
_COMPOSITE_ESCAPE = "\\"


def _escape_parts(parts: pd.Series) -> pd.Series:
    return parts.str.replace(
        _COMPOSITE_ESCAPE, _COMPOSITE_ESCAPE * 2, regex=False
    ).str.replace(
        COMPOSITE_SEPARATOR, _COMPOSITE_ESCAPE + COMPOSITE_SEPARATOR, regex=False
    )


def compose_id(parts: Iterable[Any]) -> str:
    r"""One composite id from its parts, such that different parts never give
    the same id.

    The parts are joined with ``_``. A part that itself contains ``_`` or ``\``
    has each one escaped with a ``\`` first, so ``("block_A", "B")`` is
    ``block\_A_B`` and ``("block", "A_B")`` is ``block_A\_B`` — joined
    plainly, both would be ``block_A_B``, and two readings would become one
    trial. Parts with neither character, which is almost every id, join
    plainly (``("p1", "t3")`` is ``p1_t3``). The encoding is
    reversible, which is what makes it injective: :func:`split_composite_id`
    reads the parts back. :func:`trial_id_series` is the vectorised form.
    """
    escaped = _escape_parts(pd.Series([str(part) for part in parts], dtype=object))
    return COMPOSITE_SEPARATOR.join(cast("Iterable[str]", escaped))


def split_composite_id(value: str) -> list[str]:
    """The parts :func:`compose_id` joined into ``value``."""
    parts: list[str] = []
    current: list[str] = []
    chars = iter(str(value))
    for char in chars:
        if char == _COMPOSITE_ESCAPE:
            current.append(next(chars, _COMPOSITE_ESCAPE))
        elif char == COMPOSITE_SEPARATOR:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def trial_id_series(source: pd.DataFrame, trial_mapping: object) -> pd.Series:
    """Trial-id values for a single-column or composite (multi-column) mapping.

    A multi-column mapping builds a unique trial ID on the fly from the
    columns' string values with :func:`compose_id` — joined with ``_``, a ``_``
    or backslash inside a part escaped, so two different tuples never share an
    id — for datasets that ship no precomputed unique-trial column (e.g.
    OneStop-style participant + paragraph + repeated-reading). Each component
    is passed through :func:`stable_id` first, so a composite id cannot inherit
    a ``.0`` from one of its parts.
    """
    cols = trial_mapping_columns(trial_mapping)
    if len(cols) == 1:
        return stable_id(source[cols[0]])
    escaped = [_escape_parts(stable_id(source[c])) for c in cols]
    return cast("Callable[..., pd.Series]", escaped[0].str.cat)(
        escaped[1:], sep=COMPOSITE_SEPARATOR
    )


def _preserve_composite_columns(
    df: pd.DataFrame, source: pd.DataFrame, trial_mapping: object
) -> pd.DataFrame:
    """Carry a composite mapping's source columns into the normalized frame
    under their original names.

    A multi-column trial mapping gets joined into a single opaque ``trial_id``
    (e.g. ``2_1_1_Ele_l37_1129_False``). Keeping the individual component columns
    is what lets the trial chips spell that id back out part by part
    (``tabs._render_trial_condition_chips``). It does not change how the trial
    is *picked*: the picker is the same for every mapping.
    No-op for single-column mappings.
    Rows are 1:1 with ``source`` here (no filtering in the composite path), so a
    positional copy stays aligned."""
    cols = trial_mapping_columns(trial_mapping)
    if len(cols) < 2:
        return df
    for col in cols:
        if col not in df.columns and col in source.columns:
            df[col] = source[col].to_numpy()
    return df


_WORD_BOX = ALTERNATIVES[TableKind.WORDS]
_BOX_ORIGIN = _WORD_BOX.groups["origin"]
_BOX_EDGES = _WORD_BOX.groups["edges"]


def _pick_box_edge_set(
    words: pd.DataFrame,
) -> tuple[dict[str, str], tuple[str, ...]] | None:
    """The four word-box edge columns, resolved as one set.

    ``pick_column`` looks at each edge on its own, and its second pass accepts a
    prefixed or suffixed name (``LEFT_px``, ``aoi_left``) only when it is the
    *only* column carrying that token. An AOI export routinely carries two box
    encodings side by side — EyeLink's ``LEFT_px`` … ``BOTTOM_px`` next to a
    derived ``aoi_left`` … ``aoi_bottom`` — so every edge is ambiguous on its
    own and the whole box would land in the manual step. The edges are not
    independent: they share an affix. So each column naming exactly one edge
    is keyed by the rest of its name (``*_px``, ``aoi_*``), and a key that
    covers all four edges is a set. The set that comes **last** in the table
    wins: a derived box is usually appended after the one the export shipped
    with, and the columns a lab adds later are the ones it means
    (``aoi_left`` … then ``LEFT_px`` … picks ``LEFT_px``).

    Returns ``{edge: column}`` and the shared affix (for
    ``_affix_sibling``), or ``None`` when no complete set exists."""
    groups: dict[tuple[str, ...], dict[str, str]] = {}
    order: dict[tuple[str, ...], int] = {}
    for pos, col in enumerate(words.columns):
        tokens = _col_tokens(col)
        edges = [tok for tok in tokens if tok in _BOX_EDGES]
        if len(edges) != 1:
            continue
        affix = tuple("*" if tok == edges[0] else tok for tok in tokens)
        group = groups.setdefault(affix, {})
        if edges[0] not in group:
            group[edges[0]] = col
            order.setdefault(affix, pos)
    complete = [a for a, g in groups.items() if len(g) == len(_BOX_EDGES)]
    if not complete:
        return None
    affix = max(complete, key=order.__getitem__)
    return groups[affix], affix


def _affix_sibling(
    words: pd.DataFrame, affix: tuple[str, ...], token: str
) -> str | None:
    """The column named like an edge set's affix with ``token`` in the edge's
    place — ``aoi_width`` beside ``aoi_left`` … ``aoi_bottom``."""
    want = [token if tok == "*" else tok for tok in affix]
    return next((col for col in words.columns if _col_tokens(col) == want), None)


def brought_reading_measures(words: pd.DataFrame | None) -> list[str]:
    """The reading-measure columns ``words`` carries — what the dataset brought.

    The Corpus Analysis page and the export show these and compute none, so
    this only *reads* the frame; an empty list means the dataset has no reading
    measures."""
    if words is None:
        return []
    return [column for column in READING_MEASURE_COLUMNS if column in words.columns]


def _apply_reading_measures(
    df: pd.DataFrame,
    source: pd.DataFrame,
    schema: dict[str, Any],
    names: dict[str, SourceName],
) -> None:
    """Write the mapped reading measures onto ``df``, and what each was read
    from into ``names``.

    A schema that names a measure key decides that measure outright: mapped, the
    column is copied under its canonical name (and wins over the optional-field
    passthrough); cleared, the canonical column is removed even if the
    passthrough carried it — "this dataset has no TFD" has to stay true. A
    schema without measure keys (a dataset stored by an older version) is left
    as the passthrough made it."""
    for measure in BROUGHT_MEASURES:
        if measure.schema_key not in schema:
            continue
        column = schema.get(measure.schema_key)
        if column and column in source.columns:
            values = source[column]
            df[measure.column] = (
                coerce_measure_flag(values) if measure.is_rate else _to_number(values)
            )
            names[measure.column] = SourceName((str(column),))
        else:
            names.pop(measure.column, None)
            if measure.column in df.columns:
                del df[measure.column]


def _blank_unfixated_measures(df: pd.DataFrame) -> None:
    """Blank the imported FFD / FPRT / RPD / single-fixation duration of a word
    nobody fixated (the computed path's rule, applied to imported values).

    An EyeLink IA report writes ``0`` there, and every mean would then count a
    skipped word as a 0 ms fixation. "Never fixated" is a fixation count of 0;
    where no count is mapped (or the cell is blank), a total fixation duration
    of 0 says the same. Total fixation duration itself keeps its 0.

    The mirror image, as on the computed path: second pass is "fewer than two
    runs ⇒ 0", but an imported IA_SECOND_RUN_DWELL_TIME leaves those cells
    blank, so its mean would cover only re-read words. Where the fixation count
    is known, a blank second pass becomes 0."""
    if "second_pass_duration_ms" in df.columns and "n_fixations" in df.columns:
        known = pd.to_numeric(df["n_fixations"], errors="coerce").notna()
        second = pd.to_numeric(df["second_pass_duration_ms"], errors="coerce")
        df["second_pass_duration_ms"] = second.mask(known & second.isna(), 0.0)
    from ..analysis.measures import never_fixated

    present = [column for column in UNFIXATED_BLANK_MEASURES if column in df.columns]
    never = never_fixated(df) if present else None
    if never is None:
        return
    unfixated = never.fillna(value=False).astype(bool)
    if not unfixated.any():
        return
    for column in present:
        df[column] = pd.to_numeric(df[column], errors="coerce").mask(unfixated)


def _derive_total_skip(
    df: pd.DataFrame,
    source: pd.DataFrame,
    names: dict[str, SourceName],
    *,
    renormalizing: bool,
) -> None:
    """Write ``total_skip_flag`` onto ``df`` from the measures it carries
    (`measures.never_fixated`).

    Without a count or a total, a column of that name is the dataset's own and
    stays. A stored table being remapped (``renormalizing``) that holds either
    measure derived it from them: the new mapping cleared them, so it goes."""
    from ..analysis.measures import never_fixated

    never = never_fixated(df)
    if never is not None:
        df[TOTAL_SKIP] = never
        names.pop(TOTAL_SKIP, None)
    elif TOTAL_SKIP in df.columns:
        if renormalizing and _TOTAL_SKIP_BASIS & set(source.columns):
            del df[TOTAL_SKIP]
        else:
            df[TOTAL_SKIP] = coerce_measure_flag(df[TOTAL_SKIP])
            names[TOTAL_SKIP] = SourceName((TOTAL_SKIP,))


def with_total_skip(words: pd.DataFrame) -> pd.DataFrame:
    """``words`` with ``total_skip_flag``, for a normalized table saved without
    it; the same object when it has the column or nothing to derive it from."""
    from ..analysis.measures import never_fixated

    if TOTAL_SKIP in words.columns or (never := never_fixated(words)) is None:
        return words
    return words.assign(**{TOTAL_SKIP: never})


def propose_word_schema(words: pd.DataFrame) -> dict[str, str | None]:
    """Return a candidate column mapping for Words table data without erroring."""
    schema = _propose(words, TableKind.WORDS)
    # A box field is a number, so a column with no number in it is not one,
    # whatever its name says. OneStop's IA report carries `TOP_LEFT`, the box
    # corner as the text `(368,186)`; its tokens match both the x and the y
    # list, so without this the load would propose it for both and warn about
    # every cell.
    for key in _BOX_FIELDS:
        if schema[key] and _holds_no_number(words[schema[key]]):
            schema[key] = None
    if all(schema[edge] for edge in _BOX_EDGES):
        return schema
    picked = _pick_box_edge_set(words)
    if picked is None:
        return schema
    edge_set, affix = picked
    schema.update(edge_set)
    # The origin + size fields follow the same set, so the two encodings the
    # mapping screen offers describe one box rather than two.
    schema["x"] = schema["x"] or edge_set["left"]
    schema["y"] = schema["y"] or edge_set["top"]
    for size in ("width", "height"):
        schema[size] = _affix_sibling(words, affix, size)
    return schema


_BOX_FIELDS = (*_BOX_ORIGIN, *_BOX_EDGES)


def _holds_no_number(values: pd.Series) -> bool:
    """Whether ``values`` has filled cells and none of them reads as a number.

    A header-only frame (the mapping screen proposes from one) has no cells and
    so is never ruled out; a numeric column with a few bad cells is still a
    numeric column, and stays proposed for :func:`numeric_parse_issues` to
    report."""
    if pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values):
        return False
    filled = _filled_cells(values)
    return not filled.empty and cast("bool", _to_number(filled).isna().all())


def _pick(frame: pd.DataFrame, wanted: Field) -> str | None:
    """The column auto-detection proposes for ``wanted``.

    A Word ID tries ``word_key`` on its own first — the text Word IDs of a
    table Scanpath Studio wrote, beside the ``word_id`` it numbered them
    with — so loading it again keeps them."""
    if wanted.key == "word_order" and WORD_KEY not in frame:
        # Only restore a previously chosen position from Studio's own table.
        # An ordinary source column does not override automatic ID handling.
        return None
    if wanted.word_key:
        return pick_column(frame, [WORD_KEY]) or pick_column(frame, wanted.candidates)
    if wanted.key == "timestamp" and wanted.table == TableKind.FIXATIONS:
        return _pick_onset(frame, wanted)
    return pick_column(frame, wanted.candidates, skip_empty=wanted.skip_empty)


#: What a column such as ``TRIAL_START_TIME``, ``IP_START_TIME`` (an EyeLink
#: interest period) or ``NEXT_SAC_START_TIME`` gives the start of, when it is
#: not the fixation's own.
_OTHER_STARTS = frozenset(
    {"trial", "ip", "block", "session", "screen", "page", "recording"}
    | {"sac", "saccade", "blink"}
)


def _starts_something_else(column: object) -> bool:
    """Whether ``column`` names the start of a trial, a screen, a saccade, …"""
    return any(
        a in _OTHER_STARTS and b in {"start", "onset"}
        for a, b in itertools.pairwise(_col_tokens(column))
    )


def _pick_onset(frame: pd.DataFrame, wanted: Field) -> str | None:
    """The column that holds each fixation's start time.

    The start of something else is not it. Once such a column is set aside, a
    partial match is no longer safe for being the only one, so it must name
    the fixation."""
    columns = [c for c in frame.columns if not _starts_something_else(c)]
    pick = pick_column(frame[columns], wanted.candidates)
    if pick is None or len(columns) == len(frame.columns):
        return pick
    names_fixation = {"fix", "fixation"} & set(_col_tokens(pick))
    return pick if names_fixation or _names_exactly(wanted, pick) else None


def _names_exactly(wanted: Field, column: str) -> bool:
    """Whether ``column`` is one of ``wanted``'s candidates, not a whole-token
    match on one (see `pick_column`)."""
    return _norm_col(column) in {_norm_col(name) for name in wanted.candidates}


@dataclass(frozen=True)
class _ExactOnly:
    """A candidate matched only by its whole name, after every other one."""

    name: str
    #: Columns the table must hold beside it for the name to say what it is.
    beside: tuple[str, ...] = ()


#: As a token of a longer name, ``timestamp`` is as often an end time or a
#: screen's own clock (``end_timestamp``, ``screen_timestamp_ms``) as a start;
#: GazePlotter's segmented-duration CSV names its fixation starts so. A bare
#: ``Length`` could be a word's length, so it is a duration only beside the
#: columns OGAMA's fixation export writes with it.
_EXACT_ONLY_CANDIDATES: Mapping[TableKind, Mapping[str, _ExactOnly]] = MappingProxyType(
    {
        TableKind.FIXATIONS: MappingProxyType(
            {
                "timestamp": _ExactOnly("timestamp"),
                "duration": _ExactOnly(
                    "length", beside=("count_in_trial", "start_time")
                ),
            }
        )
    }
)


def _propose(frame: pd.DataFrame, table: TableKind) -> dict[str, str | None]:
    """Every field of ``table`` auto-detection proposes, column or ``None``.

    A whole-token match gives way to a field that names the column outright: a
    sample report's ``RECORDING_SESSION_LABEL`` is the participant, not a word
    text that the token ``label`` would make of it. The Words table is left
    as picked: its box edges settle between their two conventions afterwards
    (`propose_word_schema`), where one column may serve both."""
    fields = [f for f in FIELDS[table] if f.candidates]
    picks = {f.key: _pick(frame, f) for f in fields}
    schema = picks if table == TableKind.WORDS else _named_outright(fields, picks)
    held = {_norm_col(c): c for c in reversed(frame.columns)}
    for key, rule in _EXACT_ONLY_CANDIDATES.get(table, {}).items():
        if schema.get(key) is None and all(_norm_col(b) in held for b in rule.beside):
            schema[key] = held.get(_norm_col(rule.name))
    event = schema.get("event_type")
    # An empty column (a header read alone) cannot rule itself out.
    if (
        event is not None
        and frame[event].notna().any()
        and not names_eye_events(frame[event], event)
    ):
        schema["event_type"] = None
    return schema


def _named_outright(
    fields: list[Field], picks: dict[str, str | None]
) -> dict[str, str | None]:
    """``picks`` without a whole-token match on a column another field names
    exactly (see `_propose`)."""
    named = {
        column
        for f in fields
        if (column := picks[f.key]) is not None and _names_exactly(f, column)
    }
    return {
        f.key: None
        if (column := picks[f.key]) in named and not _names_exactly(f, column)
        else column
        for f in fields
    }


def propose_fixation_schema(fixations: pd.DataFrame) -> dict[str, str | None]:
    """Return a candidate column mapping for fixations data without erroring.

    pass_index / saccade_type / saccade_amplitude / eye are not schema fields —
    they're auto-detected and kept via ``FIX_OPTIONAL_FIELDS`` (and offered under
    *fields to keep*), so they're not proposed here."""
    return _propose(fixations, TableKind.FIXATIONS)


def propose_raw_gaze_schema(raw_gaze: pd.DataFrame) -> dict[str, str | None]:
    """Return a candidate column mapping for raw gaze data without erroring."""
    return _propose(raw_gaze, TableKind.RAW_GAZE)


def propose_table_schema(frame: pd.DataFrame, table: str) -> dict[str, str | None]:
    """The column mapping auto-detection proposes for ``frame``, a ``table``."""
    if table == TableKind.WORDS:
        return propose_word_schema(frame)
    return _propose(frame, TableKind(table))


@dataclass(frozen=True)
class MappingBlocker:
    message: str
    fields: tuple[str, ...]


def mapping_blockers(table: str, schema: dict[str, Any]) -> list[MappingBlocker]:
    """Each blocking requirement and the mapping controls that can satisfy it."""
    issues = [
        MappingBlocker(f"missing {f.required}", (f.key,))
        for f in FIELDS[TableKind(table)]
        if f.required is not None and not schema.get(f.key)
    ]
    either = ALTERNATIVES.get(TableKind(table))
    if either is not None and not either.met_by(schema):
        groups = either.groups.values()
        missing = tuple(k for g in groups for k in g if not schema.get(k))
        issues.append(MappingBlocker(either.missing, missing))
    issues.extend(
        MappingBlocker(
            problem,
            ("x", "y") if key == SCREEN_SIZE_KEY else (key.removesuffix(UNIT_SUFFIX),),
        )
        for key, problem in _unit_problems(table, schema)
    )
    return issues


def validate_word_schema(schema: dict[str, str | None]) -> list[str]:
    """Return blockers for words. A missing participant makes words stimulus-level."""
    return [issue.message for issue in mapping_blockers("words", schema)]


def validate_fixation_schema(schema: dict[str, str | None]) -> list[str]:
    """Return blockers for fixations. Word IDs can supply positions from boxes."""
    return [issue.message for issue in mapping_blockers("fixations", schema)]


def validate_raw_gaze_schema(schema: dict[str, str | None]) -> list[str]:
    """Return blockers for raw gaze, which can belong to one anonymous reader."""
    return [issue.message for issue in mapping_blockers("raw_gaze", schema)]


# Prefix for the positional columns split out of `source_file` by
# `split_source_file` (file_part_1, file_part_2, …).
FILE_PART_PREFIX = "file_part_"

TablesInput = str | os.PathLike[str] | object | list[Any]


def split_source_file(
    df: pd.DataFrame,
    *,
    delimiter: str = "_",
    column: str = SOURCE_FILE_COLUMN,
    prefix: str = FILE_PART_PREFIX,
) -> pd.DataFrame:
    """Split a ``source_file`` column into positional ``file_part_N`` columns.

    Lets the upload wizard derive a trial / participant id from a structured
    filename when no data column carries it — e.g. ``reader0_b0_scanpath`` split
    on ``_`` yields ``file_part_1=reader0``, ``file_part_2=b0``,
    ``file_part_3=scanpath`` (the user then maps the relevant part(s), composing
    several if needed). Returns ``df`` unchanged if ``column`` is absent or
    ``delimiter`` is empty. Rows with fewer parts get empty strings for the
    missing tail, so every row has the same part columns."""
    if column not in df.columns or not delimiter:
        return df
    parts = (
        df[column].astype(str).str.split(delimiter, expand=True, regex=False).fillna("")
    )
    df = df.copy()
    for i in range(parts.shape[1]):
        df[f"{prefix}{i + 1}"] = parts[i].to_numpy()
    return df


def split_named_columns(
    frame: pd.DataFrame, column: str, delimiter: str, existing: set[Any]
) -> tuple[pd.DataFrame, list[str]]:
    """Split a source column into the next available numbered columns."""
    split = split_source_file(frame, delimiter=delimiter, column=column)
    added = [name for name in split.columns if name not in frame.columns]
    existing = set(existing)
    names = []
    n = 1
    while len(names) < len(added):
        candidate = f"{column}_{n}"
        if candidate not in existing:
            names.append(candidate)
            existing.add(candidate)
        n += 1
    return split.rename(columns=dict(zip(added, names))), names


def extract_columns_from_source_file(
    df: pd.DataFrame,
    pattern: str,
    *,
    column: str = SOURCE_FILE_COLUMN,
    lowercase: bool = False,
) -> pd.DataFrame:
    """Add one column per *named group* of a regex applied to ``source_file``.

    Sibling of :func:`split_source_file` for filenames whose fields are
    positionally irregular — varying-length parts or an optional prefix make a
    fixed delimiter split unreliable. A regex with named groups, e.g.
    ``r"(?P<session>\\d+_\\w+_ET\\d)_.*_(?P<stimulus>.+)_scanpath"``, extracts each
    group into its own column the wizard can then map as a trial / participant id.
    ``lowercase`` folds the captured values (useful when one table names a field
    CamelCase and another lowercase). No-op (returns ``df`` unchanged) when
    ``column`` is absent, ``pattern`` is empty / uncompilable, or it declares no
    named groups; rows that don't match get NaN. A named group that collides with
    an existing column is **skipped** (the real data wins) — see
    :func:`source_file_regex_collisions` to surface those in a UI."""
    if not pattern or column not in df.columns:
        return df
    try:
        compiled = re.compile(pattern)
    except re.error:
        return df
    if not compiled.groupindex:
        return df
    extracted = df[column].astype(str).str.extract(compiled)
    df = df.copy()
    for group in compiled.groupindex:  # named groups only
        if group in df.columns:  # don't clobber an existing data column
            continue
        values = extracted[group]
        if lowercase:
            values = values.str.lower()
        df[group] = values.to_numpy()
    return df


def source_file_regex_collisions(df: pd.DataFrame, pattern: str) -> list[Any]:
    """Named groups of ``pattern`` that already exist as columns in ``df``.

    :func:`extract_columns_from_source_file` skips these (so it never clobbers
    real data); the wizard surfaces them so the user can rename the group.
    A collision is against ``df``'s columns, whichever column the regex reads
    from."""
    if not pattern:
        return []
    try:
        groups = re.compile(pattern).groupindex
    except re.error:
        return []
    return [g for g in groups if g in df.columns]


def _renumber_word_ids_across_blocks(
    out: pd.DataFrame, *, screen_cols: list[Any], block_col: str, word_col: str
) -> pd.DataFrame:
    """Reassign ``word_col`` sequentially per screen, in block-then-original
    order — the post-aggregation half of :func:`aggregate_char_boxes`'s block
    support (see its docstring). ``out`` is the already-aggregated frame (one
    row per word box), still carrying the ``_box_l``/``_box_t`` temp columns
    :func:`aggregate_char_boxes` computes just before calling this. A block's
    reading-order position is its own first box's top-then-left corner —
    geometry the aggregation already has, not a second field to ask for."""
    block_order = (
        out.groupby([*screen_cols, block_col], sort=False, dropna=False)[
            ["_box_t", "_box_l"]
        ]
        .first()
        .reset_index()
        .sort_values([*screen_cols, "_box_t", "_box_l"])
    )
    block_order["_block_rank"] = block_order.groupby(
        screen_cols, sort=False, dropna=False
    ).cumcount()
    out = out.merge(
        block_order[[*screen_cols, block_col, "_block_rank"]],
        on=[*screen_cols, block_col],
        how="left",
    )
    numeric_ids = pd.api.types.is_numeric_dtype(out[word_col])
    order = [*screen_cols, "_block_rank"]
    if numeric_ids:
        order.append(word_col)
    out = out.sort_values(order, kind="stable")
    if numeric_ids:
        groups = out.groupby(screen_cols, sort=False, dropna=False)
        named = groups[block_col].transform("count").ne(0)
        out[word_col] = groups.cumcount().where(named, out[word_col])
    else:
        # Keep the exact text keys that identify one box. A key reused across
        # blocks cannot identify a fixation's word without a block on that row.
        repeated = out.duplicated([*screen_cols, word_col], keep=False)
        if repeated.any():
            prefix = "Block word "
            while out[word_col].str.startswith(prefix).any():
                prefix = "_" + prefix
            out.loc[repeated, word_col] = [
                f"{prefix}{rank + 1}: {word}"
                for rank, word in out.loc[
                    repeated, ["_block_rank", word_col]
                ].itertuples(index=False, name=None)
            ]
    return out.drop(columns="_block_rank").reset_index(drop=True)


def _char_box_groups(
    df: pd.DataFrame, schema: dict[str, str | None]
) -> tuple[pd.DataFrame, list[str]]:
    """Rows with identifiable words and the columns that group their characters.

    Screen and block IDs can be blank on main-text rows. A blank in either
    forms its own group because word numbering can restart on a named screen
    or in a named block.
    """
    word = schema.get("word_id")
    if not word or word not in df or not schema.get("trial"):
        return df, []

    def columns(*fields: str) -> list[str]:
        return list(
            dict.fromkeys(
                col
                for key in fields
                for col in trial_mapping_columns(schema.get(key) or ())
                if col in df
            )
        )

    required = columns("trial", "participant", "text_id", "word_id")
    groups = columns("trial", "participant", "text_id", "screen_id", "block", "word_id")
    clean = df.copy(deep=False)
    numbers, keys = read_word_ids(df[word])
    clean[word] = numbers if keys is None else keys
    for col in groups:
        if col == word or pd.api.types.is_numeric_dtype(clean[col]):
            continue
        blank = _id_missing(clean[col]) & clean[col].notna()
        if blank.any():
            clean[col] = clean[col].mask(blank)
    return clean.dropna(subset=required), groups


def words_with_several_boxes(df: pd.DataFrame, schema: dict[str, str | None]) -> int:
    """How many words of a raw Words table have rows at different positions.

    A word is what :func:`aggregate_char_boxes` would merge into one box (see
    :func:`_char_box_groups`), and its rows are at different positions
    when their box's left or top edges differ. A table with one row per
    character reads this way, and so does a table of trials over several
    screens whose Screen ID is not mapped. Rows that repeat one box, such as
    one copy per reader with no Participant ID mapped, are not counted. ``0``
    when the trial, the word id or the box's left and top are not mapped.
    """
    df, group_cols = _char_box_groups(df, schema)
    left = schema.get("x") or schema.get("left")
    top = schema.get("y") or schema.get("top")
    if not group_cols or left not in df.columns or top not in df.columns:
        return 0
    positions = df[group_cols].assign(
        _box_l=_to_number(df[left]), _box_t=_to_number(df[top])
    )
    spread = positions.groupby(group_cols, sort=False, dropna=False)[
        ["_box_l", "_box_t"]
    ].nunique()
    return int((spread.max(axis=1) > 1).sum())


def _character_rectangles(
    raw: pd.DataFrame, groups: list[Any], out: pd.DataFrame
) -> None:
    """Retain geometry when the union of the characters is not one rectangle."""
    columns = ["_box_l", "_box_t", "_box_r", "_box_b"]
    codes = raw.groupby(groups, sort=False, dropna=False).ngroup()
    edges = (
        raw[columns].assign(_group=codes).sort_values(["_group", "_box_t", "_box_l"])
    )
    # Contiguous runs of equal-height characters need only the ordinary
    # enclosing box. Build JSON only for the exceptional words.
    previous = edges.shift()
    gaps = (edges["_group"] == previous["_group"]) & (
        edges["_box_l"].gt(previous["_box_r"])
        | edges["_box_t"].ne(previous["_box_t"])
        | edges["_box_b"].ne(previous["_box_b"])
    )
    if gaps.any():
        ids = edges.loc[gaps, "_group"].unique()
        selected = edges[edges["_group"].isin(ids)].dropna()
        boxes = {
            int(cast("int", group)): json.dumps(
                chunk[columns].to_numpy(dtype=float).tolist(), separators=(",", ":")
            )
            for group, chunk in selected.groupby("_group", sort=False)
        }
        out["word_rectangles"] = out.index.map(boxes)


def aggregate_char_boxes(
    df: pd.DataFrame, schema: dict[str, str | None]
) -> pd.DataFrame:
    """Collapse character-level AOI rows into one bounding box per word.

    For Words tables shipped one row per *character* (e.g. CJK corpora
    that have no whitespace word boundaries), aggregate the characters of each
    word — grouped by the mapped trial id + word id (plus participant / text id /
    screen id when mapped) — into a single bounding box: min/max over the mapped
    box columns, first value of every other column. A mapped screen id narrows
    the group the same way participant/text id do — a multi-screen (multipart)
    trial commonly restarts word numbering per screen, so without it a shared
    word id on two screens of the same trial would silently merge into one box.
    Run this on the RAW frame *before*
    :func:`normalize` (which expects one row per word box). ``schema`` is a
    word schema dict (field → source column). Returns ``df`` unchanged when the
    trial or word-id column isn't mapped, or no box columns are.

    ``schema["block"]``, when mapped, groups words into sub-screen
    blocks that each restart their own local word numbering (e.g. a
    comprehension question's stem/target/distractor answer blocks). Without
    it, two blocks' word 0 would silently aggregate into one merged box. When
    it *is* mapped, the word id is also renumbered sequentially per screen
    afterwards — in block-reading-order (each block's own top-then-left
    position, geometry rather than a second field the user would have to
    supply) then original word-id order — so ids stay unique within one
    screen, which matters because a mapped word id can be authoritative for
    fixation assignment (see ``measures.assign_fixations_to_words``)."""
    word_col = schema.get("word_id")
    has_xywh = all(schema.get(k) for k in _BOX_ORIGIN)
    has_edges = all(schema.get(k) for k in _BOX_EDGES)
    if not has_xywh and not has_edges:
        return df

    # A code for "missing" would become an edge of its word's box.
    df = _cleaned(TableKind.WORDS, df, schema)
    df, group_cols = _char_box_groups(df, schema)
    if not group_cols:
        return df
    block_col = schema.get("block") or None
    if block_col not in group_cols:  # mapped, but not actually on this frame
        block_col = None

    df = df.copy(deep=False)
    if has_xywh:
        left = _to_number(df[schema["x"]])
        top = _to_number(df[schema["y"]])
        df["_box_l"], df["_box_t"] = left, top
        df["_box_r"] = left + _to_number(df[schema["width"]])
        df["_box_b"] = top + _to_number(df[schema["height"]])
    else:
        df["_box_l"] = _to_number(df[schema["left"]])
        df["_box_r"] = _to_number(df[schema["right"]])
        df["_box_t"] = _to_number(df[schema["top"]])
        df["_box_b"] = _to_number(df[schema["bottom"]])

    temp = {"_box_l", "_box_r", "_box_t", "_box_b"}
    agg = {c: "first" for c in df.columns if c not in group_cols and c not in temp}
    agg.update(_box_l="min", _box_t="min", _box_r="max", _box_b="max")
    out = df.groupby(group_cols, sort=False, dropna=False, as_index=False).agg(agg)

    _character_rectangles(df, group_cols, out)
    if block_col and out[block_col].notna().any():
        out["word_block"] = out[block_col]
        out["block_word_id"] = out[word_col]
        out = _renumber_word_ids_across_blocks(
            out,
            screen_cols=[c for c in group_cols if c not in (word_col, block_col)],
            block_col=block_col,
            word_col=cast("str", word_col),
        )

    # Write the aggregated box back into the SAME schema columns so the existing
    # word schema still maps it (origin+size or edges, matching the input form).
    if has_xywh:
        out[schema["x"]] = out["_box_l"]
        out[schema["y"]] = out["_box_t"]
        out[schema["width"]] = out["_box_r"] - out["_box_l"]
        out[schema["height"]] = out["_box_b"] - out["_box_t"]
    else:
        out[schema["left"]] = out["_box_l"]
        out[schema["right"]] = out["_box_r"]
        out[schema["top"]] = out["_box_t"]
        out[schema["bottom"]] = out["_box_b"]
    return out.drop(columns=list(temp))


def _read_by_extension(
    buf: _TableSource,
    name: str,
    plan: ReadPlan | None = None,
    *,
    sep: str | None = None,
    file_columns: Sequence[str] | None = None,
    reopen: Callable[[], contextlib.AbstractContextManager[Any]] | None = None,
    nrows: int | None = None,
) -> pd.DataFrame:
    """Dispatch a buffer/path to a pandas reader by its (lowercased) name.

    ``sep`` and ``file_columns`` are the delimiter and the column names of a
    text table when the caller already knows them (a zip member, which cannot
    be peeked at); otherwise they are read off the header line. ``reopen``
    opens a fresh copy of a text stream that cannot be rewound
    (:func:`_read_delimited`). ``nrows`` reads only the first rows.

    ``plan`` narrows the read to the columns normalization keeps and
    declares EyeLink's ``.`` missing in the numeric ones. Delimited text and
    Parquet honour it; Excel has no column-projection reader, so it is read
    whole and pruned after.

    CSV/TSV reads pass ``low_memory=False`` so pandas infers one dtype per
    column in a single pass. The default chunked parser can otherwise read the
    same column as numeric in early chunks and as strings in a later chunk that
    holds a sentinel (e.g. EyeLink's ``.`` in ``CURRENT_FIX_PRECISION_MEASURE_*``
    columns), leaving a single ``object`` column that mixes Python ``float`` and
    ``str`` values. Such a column emits a ``DtypeWarning`` and later crashes
    pyarrow when Streamlit serializes the frame for display — only on large
    (multi-chunk) files, which is why a small upload reads fine locally but a
    full report kills the worker on the cloud. Matches the other read paths
    (``load_onestop_server_bundle``, ``onestop_shard``)."""
    columns = list(plan.columns) if plan is not None and plan.columns else None
    if name.endswith(".parquet"):
        if nrows is not None:
            buf = _parquet_head(buf, nrows)
        return pd.read_parquet(buf, columns=columns)
    if name.endswith(".feather"):
        if nrows is not None:
            buf = _feather_head(buf, nrows)
        return pd.read_feather(buf, columns=columns)
    # From here on ``nrows`` stops the parser itself.
    #
    # EyeLink Data Viewer's "Excel" export is tab-separated text with an .xls
    # name — read as what it is, below.
    if name.endswith((".xlsx", ".xls")) and _is_workbook(buf):
        # First sheet.
        with pd.ExcelFile(buf, engine=EXCEL_ENGINE) as book:
            sheet = book.sheet_names[0]
            frame = pd.read_excel(
                book, sheet_name=sheet, nrows=nrows, **_excel_na_kwargs(book, plan)
            )
            frame.attrs["source_worksheet"] = sheet
        return frame[[c for c in columns if c in frame.columns]] if columns else frame
    with contextlib.ExitStack() as stack:
        # A zip member (`file_columns` given) is read past its preamble already.
        if file_columns is None and (text := _without_preamble(buf, name)) is not buf:
            buf = stack.enter_context(text)
        return _read_delimited(
            buf,
            sep or _sniff_delimiter(buf, name),
            plan,
            file_columns=file_columns,
            reopen=reopen,
            nrows=nrows,
        )


def _parquet_head(buf: _TableSource, nrows: int) -> io.BytesIO:
    """The first ``nrows`` rows of a Parquet file as a Parquet file of their
    own, read off its first row group alone: `pd.read_parquet` reads them as it
    reads the whole file."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    parquet = pq.ParquetFile(buf)
    first = next(parquet.iter_batches(batch_size=nrows), None)
    head = io.BytesIO()
    pq.write_table(
        pa.Table.from_batches([] if first is None else [first], parquet.schema_arrow),
        head,
    )
    head.seek(0)
    return head


def _feather_head(buf: _TableSource, nrows: int) -> _TableSource:
    """A Feather file's first ``nrows`` rows, taken from the record batches
    that hold them, as a Feather file of their own (`_parquet_head`); a
    version-1 file, which has no batches, whole."""
    import pyarrow as pa
    from pyarrow import feather

    try:
        reader = pa.ipc.open_file(buf)
    except pa.ArrowInvalid:
        buf.seek(0)
        return buf
    batches, rows = [], 0
    while rows < nrows and len(batches) < reader.num_record_batches:
        batches.append(reader.get_batch(len(batches)))
        rows += batches[-1].num_rows
    head = io.BytesIO()
    first = pa.Table.from_batches(batches, reader.schema).slice(0, nrows)
    feather.write_feather(first, head, compression="uncompressed")
    head.seek(0)
    return head


#: The delimiters a text table is looked for with, and the one assumed when its
#: header line settles nothing.
_DELIMITERS = ("\t", ",", ";", "|")
_QUOTED = re.compile(r'"[^"]*"')


def _default_delimiter(name: str) -> str:
    """The delimiter a text file's extension implies: tab for ``.tsv`` /
    ``.tab`` and for the tab-separated exports named ``.txt`` or ``.xls``,
    comma for everything else."""
    return "\t" if name.lower().endswith((".tsv", ".tab", ".txt", ".xls")) else ","


def _delimiter_of(header_line: bytes, name: str) -> str:
    """The delimiter a table's header line uses.

    Read with a fixed delimiter, a ``;``-separated CSV (Excel's export wherever
    the decimal separator is a comma) and a tab-separated ``.txt`` would both
    load as a single column holding the whole line. Counting each candidate in
    the header, outside quotes, is enough: a column name never contains the
    delimiter, while a sniffer that also reads the rows is misled by the
    decimal commas in them.
    A ``.tsv`` is always tab-separated; a header with no candidate in it (a
    one-column table) keeps the extension's default.
    """
    default = _default_delimiter(name)
    if name.lower().endswith((".tsv", ".tab")):
        return default
    text = _QUOTED.sub("", header_line.decode("latin-1"))
    counts = {sep: text.count(sep) for sep in _DELIMITERS}
    best = max(counts, key=lambda sep: counts[sep])
    return best if counts[best] > counts[default] else default


def header_delimiter(header_line: bytes, name: str) -> str:
    """The delimiter the readers take from a text table's header line
    (:func:`_delimiter_of`), for a file rewritten before they read it."""
    return _delimiter_of(header_line, name)


def _first_line(head: bytes) -> tuple[bytes, bool]:
    """The header line of a text table's opening bytes, and whether they hold
    its end.

    A UTF-16 or UTF-32 file (EyeLink Data Viewer's default export) is decoded
    first, so the line is cut at its newline character rather than at the
    first newline *byte*, and comes back as UTF-8.
    """
    encoding = _bom_encoding(head)
    if encoding is not None and encoding != "utf-8-sig":
        text = head.decode(encoding, "ignore")
        end = _unquoted_line_end(text, '"', "\n")
        line = (text if end < 0 else text[:end]).rstrip("\r").encode("utf-8")
        return line, end >= 0
    end = _unquoted_line_end(head, b'"', b"\n")
    return (head if end < 0 else head[:end]).rstrip(b"\r"), end >= 0


def _unquoted_line_end(text: _Searchable[_S], quote: _S, newline: _S) -> int:
    """Where the first record of ``text`` ends: its first newline outside a
    quoted field ("Notes\\n(free text)" is one header cell), or -1."""
    # One forward pass: every quote and newline is found once, so a header
    # with an unclosed quote and many lines costs no more than reading it.
    inside, pos, line_end = False, 0, -1
    while True:
        if line_end < pos:
            line_end = text.find(newline, pos)
            if line_end < 0:
                return -1
        quote_at = text.find(quote, pos, line_end)
        if quote_at >= 0:
            inside = not inside
            pos = quote_at + 1
        elif inside:
            pos = line_end + 1
        else:
            return line_end


def _sniff_delimiter(buf: _TableSource, name: str) -> str:
    """:func:`_delimiter_of` for an upload or a path, read without consuming
    it; a stream that cannot be rewound keeps the extension's default."""
    if not _can_reread(buf):
        return _default_delimiter(name)
    return _delimiter_of(_first_line(_peek(buf, _HEADER_MAX_BYTES))[0], name)


class _AfterPreamble(io.BytesIO):
    """A text table's bytes from its header line on, named as the file is.

    ``preamble_lines`` is how many lines came before the header, so a line
    number a read reports counts from the top of the file the user opens."""

    def __init__(self, data: bytes, name: str, preamble_lines: int) -> None:
        super().__init__(data)
        self.name = name
        self.preamble_lines = preamble_lines


class _PastPreamble(io.RawIOBase):
    """A path's or a binary upload's bytes from its header line on, read as
    they are asked for: position 0 is the header line, past ``skip`` bytes of
    ``source``, after the byte-order ``mark`` the file opens with (or none).

    Closing it closes the file it opened for a path, and rewinds an upload."""

    def __init__(self, source: _TableSource, skip: int, mark: bytes) -> None:
        super().__init__()
        self.name = str(getattr(source, "name", source))
        self._opened = isinstance(source, (str, os.PathLike))
        self._source = open(source, "rb") if self._opened else source
        self._skip = skip
        self._mark = mark
        self._at = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        start = 0
        if whence == os.SEEK_CUR:
            start = self._at
        elif whence == os.SEEK_END:
            end = cast("int", self._source.seek(0, os.SEEK_END))
            start = len(self._mark) + end - self._skip
        self._at = max(0, start + offset)
        return self._at

    def readinto(self, buffer: WriteableBuffer) -> int:
        out = memoryview(buffer)  # bytes, from `io.BufferedReader`
        past_mark = self._at - len(self._mark)
        if past_mark < 0:
            data = self._mark[self._at :][: len(out)]
        else:
            # Sought on every read: an upload has one position, which others move.
            self._source.seek(self._skip + past_mark)
            data = self._source.read(len(out))
        out[: len(data)] = data
        self._at += len(data)
        return len(data)

    def close(self) -> None:
        if not self.closed:
            if self._opened:
                self._source.close()
            elif not getattr(self._source, "closed", False):
                _rewind(self._source)
        super().close()


class _TextReader(io.BufferedReader):
    """A text table's stream, carrying how many preamble lines its read
    skips (as :class:`_AfterPreamble` does for a buffer)."""

    def __init__(self, raw: io.RawIOBase, preamble_lines: int = 0) -> None:
        super().__init__(raw)
        self.preamble_lines = preamble_lines


_UTF8_BOM = b"\xef\xbb\xbf"


def _without_preamble(
    buf: _TableSource, name: str, *, limit: int | None = None
) -> _TableSource:
    """``buf`` without the ``#`` comment lines some exports write above the
    header (OGAMA: ``# File: …``, ``# Created: …``, ``# Contents: …``).

    The lines are a preamble only when each holds fewer than half the
    delimiters of the first line that does not start with ``#``: a table
    whose header itself starts with ``#`` (``#fix,x,y``) is followed by rows
    that hold as many, and is left as it is. A stream that cannot be reread,
    and a UTF-16 or UTF-32 file, are left as they are too.

    With ``limit``, what comes back holds only that many bytes after the
    preamble, cut at the last whole line (a header or sample pass). Without,
    it is a stream of the rest of the file (:class:`_PastPreamble`), for the
    caller to close; only a stream of text is held in memory."""
    if not _can_reread(buf) or not _opens_with_comment(_peek(buf, len(_UTF8_BOM) + 1)):
        return buf
    skip, count = _preamble_span(_peek(buf, _HEADER_MAX_BYTES), name)
    if not count:
        return buf
    bom = _UTF8_BOM if _peek(buf, len(_UTF8_BOM)) == _UTF8_BOM else b""
    if limit is not None:
        data = _peek(buf, skip + limit)[skip:]
        if len(data) == limit and b"\n" in data:
            data = data[: data.rindex(b"\n") + 1]
    elif isinstance(buf, (str, os.PathLike)) or isinstance(buf.read(0), bytes):
        return _TextReader(_PastPreamble(buf, skip, bom), count)
    else:
        # Read whole and cut by bytes: a text stream's `read(n)` counts
        # characters, not the bytes `skip` counts.
        _rewind(buf)
        data = str(buf.read()).encode()[skip:]
        _rewind(buf)
    return _AfterPreamble(bom + data, str(getattr(buf, "name", buf)), count)


def _preamble_span(head: bytes, name: str) -> tuple[int, int]:
    """How many bytes, a UTF-8 byte-order mark included, and how many lines
    of ``head`` are a ``#`` preamble (`_without_preamble`); ``(0, 0)`` when
    there is none, or no whole header line follows it within ``head``."""
    bom = _UTF8_BOM if head.startswith(_UTF8_BOM) else b""
    if head[len(bom) : len(bom) + 1] != b"#":
        return 0, 0
    lines = head[len(bom) :].split(b"\n")
    count = next((i for i, line in enumerate(lines) if not line.startswith(b"#")), 0)
    if not count or (count == len(lines) - 1 and len(head) == _HEADER_MAX_BYTES):
        return 0, 0  # all comment, or no whole header line within reach
    header = lines[count].rstrip(b"\r")
    sep = _delimiter_of(header, name)
    fields = _QUOTED.sub("", header.decode("latin-1")).count(sep)
    if not fields or any(
        2 * line.count(sep.encode()) >= fields for line in lines[:count]
    ):
        return 0, 0
    return len(bom) + sum(len(line) + 1 for line in lines[:count]), count


#: The first bytes of a legacy (OLE2) Excel workbook, and of a zip container —
#: which is what an .xlsx is.
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"

#: Tried in order when a delimited file is not UTF-8: Windows' default
#: for Western European text first, since that is what Excel writes there, then
#: Latin-1, which decodes any byte and so always ends the search.
_TEXT_ENCODINGS = FALLBACK_ENCODINGS

#: Byte-order marks, longest first (UTF-32 LE's begins with UTF-16 LE's). A
#: file that opens with one is read in that encoding alone: the fallback above
#: would decode EyeLink Data Viewer's UTF-16 export as Latin-1, which never
#: fails, and every column but the first would come out as ``Unnamed: n``.
_BOMS = (
    (b"\xff\xfe\x00\x00", "utf-32"),
    (b"\x00\x00\xfe\xff", "utf-32"),
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
)


def _bom_encoding(head: bytes) -> str | None:
    """The encoding a byte-order mark at the start of ``head`` declares."""
    for bom, encoding in _BOMS:
        if head.startswith(bom):
            return encoding
    return None


def _peek(file_like_or_path: _TableSource, size: int = 8) -> bytes:
    """The first ``size`` bytes of an upload or a path, leaving it rewound."""
    if hasattr(file_like_or_path, "read"):
        _rewind(file_like_or_path)
        head = file_like_or_path.read(size)
        _rewind(file_like_or_path)
        return head if isinstance(head, bytes) else str(head).encode()
    try:
        with open(file_like_or_path, "rb") as handle:
            return handle.read(size)
    except OSError:
        return b""


def _is_workbook(buf: _TableSource) -> bool:
    """Whether an Excel-named file is a real workbook pandas can open.

    A zip container is an .xlsx and an OLE2 container is a legacy Excel
    97–2003 workbook, both read by `EXCEL_ENGINE`; anything else is delimited
    text wearing an Excel extension.
    """
    head = _peek(buf)
    return head.startswith((_ZIP_MAGIC, _OLE2_MAGIC))


#: The pandas engine for every workbook, .xls and .xlsx alike: the one pandas
#: is moving its own defaults to (from xlrd, now deprecated, and openpyxl).
EXCEL_ENGINE = "calamine"


def _can_reread(buf: object) -> bool:
    """Whether ``buf`` can be read a second time from the start."""
    if isinstance(buf, (str, os.PathLike)):
        return True
    seekable = getattr(buf, "seekable", None)
    try:
        return bool(seekable()) if callable(seekable) else False
    except (OSError, ValueError):
        return False


#: How much of a text table is looked at for the NUL bytes no text has.
_BINARY_SNIFF_BYTES = 8192


def _read_delimited(
    buf: _TableSource,
    sep: str,
    plan: ReadPlan | None,
    *,
    file_columns: Sequence[str] | None = None,
    filter_chunk: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
    reopen: Callable[[], contextlib.AbstractContextManager[Any]] | None = None,
    nrows: int | None = None,
) -> pd.DataFrame:
    """``read_csv`` with the encoding fallback a non-UTF-8 export needs.

    A CSV saved by Excel on Windows is cp1252, and one umlaut in it would fail
    the whole upload with a raw ``UnicodeDecodeError``. Each encoding in
    ``_TEXT_ENCODINGS`` is tried in turn; a stream that cannot be rewound (a zip
    member) re-raises, and :func:`_read_zipped_table` retries it from memory.
    A byte-order mark settles the encoding outright (a UTF-16 Data Viewer
    export).

    A file that holds NUL bytes and no byte-order mark is not text (an image
    renamed ``.csv``) and is refused as such, rather than tokenized into a
    parser error.

    Planned reads check every record against the header. ``usecols`` stops the
    parser counting fields, so the read itself takes one column more than the
    header names (:func:`_with_extra_column`), which a record with a field too
    many fills. Only then are the records scanned (:func:`_scan_records`): a
    table whose every row has one field more is read with the first as an
    unnamed row label, as pandas reads it; otherwise a projected read skips
    the overlong records and reports their physical lines in
    `READ_NOTES_ATTR`, and a whole-table read reports the first one as an
    error. A stream that cannot be rewound is
    scanned and read again through ``reopen``, which opens a fresh copy of it
    as a context manager; without one it is taken into memory first.

    A planned read needs the header (``file_columns``, else read off the file
    first) to name every other column's NA spellings. ``nrows`` stops the
    parser after that many records, and the scan once it has seen them; the
    records read are checked as in a whole read.
    """
    checked = plan is not None
    buf, rereadable, file_columns = _planned_source(
        buf, sep, checked=checked, file_columns=file_columns, reopen=reopen
    )
    head = _peek(buf, _BINARY_SNIFF_BYTES) if rereadable else b""
    # A stream that cannot rewind (a zip member) can still show its mark.
    bom = _bom_encoding(
        head or (buf.peek(4)[:4] if isinstance(buf, io.BufferedReader) else b"")
    )
    if not bom and b"\x00" in head:
        raise _not_text_error(str(getattr(buf, "name", buf)), head)
    kwargs = _read_kwargs(plan, file_columns)
    if nrows is not None:
        kwargs["nrows"] = nrows
    if not checked:
        return _parse_delimited(buf, sep, bom, kwargs, filter_chunk)
    header = list(cast("Sequence[str]", file_columns))
    kwargs["index_col"] = False
    probe = _unused_name(header)
    try:
        return _parse_delimited(
            buf,
            sep,
            bom,
            _probe_kwargs(plan, header, kwargs, probe),
            filter_chunk,
            probe=probe,
        )
    except _ExtraFields:
        pass
    except ValueError as exc:
        # A header the probe column could not be appended to (pandas then
        # finds neither it nor the columns after it) reads through the scan.
        if probe not in str(exc):
            raise
    return _read_scanned(
        buf,
        sep,
        bom,
        plan,
        header=header,
        kwargs=kwargs,
        probe=probe,
        filter_chunk=filter_chunk,
        reopen=reopen,
        rereadable=rereadable,
        nrows=nrows,
    )


def _planned_source(
    buf: _TableSource,
    sep: str,
    *,
    checked: bool,
    file_columns: Sequence[str] | None,
    reopen: Callable[[], contextlib.AbstractContextManager[Any]] | None,
) -> tuple[_TableSource, bool, Sequence[str] | None]:
    """``buf``, whether it can be reread, and its header, for `_read_delimited`.

    A checked read of a stream that cannot be reread, and has no ``reopen`` or
    no header to go by, takes it into memory first; a checked read without
    ``file_columns`` reads the header off the file.
    """
    rereadable = _can_reread(buf)
    if checked and not rereadable and (file_columns is None or reopen is None):
        data = buf.read()
        buf = io.BytesIO(data) if isinstance(data, bytes) else io.StringIO(data)
        rereadable = True
    if checked and file_columns is None:
        file_columns = _header(buf, sep)
        _rewind(buf)
    return buf, rereadable, file_columns


def _read_scanned(
    buf: _TableSource,
    sep: str,
    bom: str | None,
    plan: ReadPlan,
    *,
    header: list[str],
    kwargs: dict[str, Any],
    probe: str,
    filter_chunk: Callable[[pd.DataFrame], pd.DataFrame] | None,
    reopen: Callable[[], contextlib.AbstractContextManager[Any]] | None,
    rereadable: bool,
    nrows: int | None,
) -> pd.DataFrame:
    """The planned read `_read_delimited` makes after its records are scanned:
    row labels read as pandas reads them, overlong records skipped and noted
    (or refused for a whole-table read)."""
    with contextlib.ExitStack() as stack:
        if rereadable:
            _rewind(buf)
            scan = _scan_records(buf, sep, len(header), bom, nrows)
            source = buf
        else:
            # A stream that can't be reread was buffered above, unless `reopen`
            # was given.
            assert reopen is not None
            scanned = stack.enter_context(reopen())
            scan = _scan_records(
                scanned, sep, len(header), _bom_encoding(scanned.peek(4)[:4]), nrows
            )
            source = stack.enter_context(reopen())
        if preamble := getattr(buf, "preamble_lines", 0):
            scan = replace(
                scan,
                overlong=[(rec, line + preamble, w) for rec, line, w in scan.overlong],
            )
        if scan.row_labels:
            # R's `write.table()` names every column but its row names: read
            # as pandas does, the first field of each row is its label, and
            # the label is left out.
            kwargs.update(
                header=0,
                names=[probe, *header],
                usecols=list(plan.columns or header),
            )
        elif scan.overlong and not plan.columns:
            raise _overflow_error(getattr(buf, "name", buf), scan, len(header))
        elif scan.overlong:
            kwargs["skiprows"] = [record for record, _, _ in scan.overlong]
        frame = _parse_delimited(source, sep, bom, kwargs, filter_chunk)
    if scan.overlong and not scan.row_labels:
        _add_read_note(frame, _skipped_rows_note(scan))
    return frame


class _ExtraFields(Exception):
    """A planned read met a record with a field past its header's last."""


def _unused_name(header: Sequence[str]) -> str:
    """A column name ``header`` does not hold."""
    name = "_sps_extra_field"
    while name in header:
        name += "_"
    return name


def _probe_kwargs(
    plan: ReadPlan, header: list[str], kwargs: dict[str, Any], probe: str
) -> dict[str, Any]:
    """``kwargs`` for a read that also takes the extra column ``probe``.

    Any text in the probe's column is a field, "NA" included, so pandas'
    default missing spellings move from all columns to the planned ones, by
    name, where they mean what they always do.
    """
    columns = list(plan.columns or header)
    out = {**kwargs, "usecols": [*columns, probe]}
    out["dtype"] = {**kwargs.get("dtype", {}), probe: str}
    if out.get("keep_default_na", True):
        out.update(_verbatim_na_kwargs(plan, columns))
    return out


def _parse_delimited(
    buf: _TableSource,
    sep: str,
    bom: str | None,
    kwargs: dict[str, Any],
    filter_chunk: Callable[[pd.DataFrame], pd.DataFrame] | None,
    *,
    probe: str | None = None,
) -> pd.DataFrame:
    """``read_csv`` under each encoding of :func:`_read_delimited` in turn.

    With ``probe``, the header line is read with that column added at its
    end, and :class:`_ExtraFields` is raised when a record fills it.
    """
    if filter_chunk is not None:
        kwargs = {**kwargs, "chunksize": 25_000}
    for encoding in (bom,) if bom else _TEXT_ENCODINGS:
        try:
            frame = _parse_delimited_as(
                buf, sep, encoding, kwargs, filter_chunk, probe=probe
            )
        except pd.errors.ParserError as exc:
            if preamble := getattr(buf, "preamble_lines", 0):
                raise _lines_moved(exc, preamble) from exc
            raise
        except UnicodeDecodeError:
            if bom or encoding == _TEXT_ENCODINGS[-1] or not _can_reread(buf):
                raise
            _rewind(buf)
            _LOGGER.info(
                "%s is not %s; reading it again as the next encoding",
                getattr(buf, "name", buf),
                encoding,
            )
            continue
        if not bom and encoding != _TEXT_ENCODINGS[0]:
            _add_read_note(frame, guessed_encoding_note(encoding))
        return _without_trailing_blank(frame)
    raise AssertionError("unreachable: latin-1 decodes every byte")


def _lines_moved(exc: pd.errors.ParserError, lines: int) -> pd.errors.ParserError:
    """``exc`` with every line number it names ``lines`` further down: the
    lines of a preamble the parser never saw."""
    moved = re.sub(
        r"(?<=\bline )(\d+)", lambda m: str(int(m.group(1)) + lines), str(exc)
    )
    return pd.errors.ParserError(moved)


#: The name pandas gives a column whose header cell is empty.
_UNNAMED = re.compile(r"Unnamed: \d+")


def _without_trailing_blank(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` without the empty column a delimiter at the end of every line
    adds (Tobii Pro Lab, Gazepoint and OGAMA exports write one): the last
    column, unnamed in the header and blank in every row read. A frame with
    no rows keeps it, having nothing to judge it by."""
    if frame.empty:
        return frame
    last = frame.columns[-1]
    if isinstance(last, str) and _UNNAMED.fullmatch(last) and frame[last].isna().all():
        return frame.drop(columns=last)
    return frame


def _parse_delimited_as(
    buf: _TableSource,
    sep: str,
    encoding: str,
    kwargs: dict[str, Any],
    filter_chunk: Callable[[pd.DataFrame], pd.DataFrame] | None,
    *,
    probe: str | None,
) -> pd.DataFrame:
    """One `_parse_delimited` attempt: ``buf`` read as ``encoding``, its chunks
    filtered, without the ``probe`` column."""
    with contextlib.ExitStack() as stack:
        source = buf
        if probe is not None:
            source = _with_extra_column(buf, sep, probe)
            if source is None:
                raise _ExtraFields
            stack.enter_context(source)
        frame = pd.read_csv(
            source, sep=sep, low_memory=False, encoding=encoding, **kwargs
        )
        if filter_chunk is not None:
            # Consume the chunks inside the encoding retry. A later
            # chunk can contain the first byte the selected encoding
            # cannot read.
            with frame as chunks:
                frame = pd.concat(
                    (filter_chunk(_without_probe(chunk, probe)) for chunk in chunks),
                    ignore_index=True,
                )
        else:
            frame = _without_probe(frame, probe)
    return frame


def _without_probe(frame: pd.DataFrame, probe: str | None) -> pd.DataFrame:
    """``frame`` with its ``probe`` column taken out; raises `_ExtraFields` when
    a record filled it."""
    if probe is None:
        return frame
    extra = frame.pop(probe)
    if (extra.notna() & extra.ne("")).any():
        raise _ExtraFields
    return frame


#: Byte-order marks and the codec each table's text after it is in.
_BOM_CODECS = (
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)


class _Prefixed(io.RawIOBase):
    """``prefix``, then the rest of ``source`` — closed with this stream only
    when ``owned``."""

    def __init__(self, prefix: bytes, source: _TableSource, *, owned: bool) -> None:
        self._prefix = memoryview(prefix)
        self._source = source
        self._owned = owned

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: WriteableBuffer) -> int:
        if self._prefix:
            # `io.BufferedReader`, the only reader of this stream, passes a
            # byte memoryview.
            view = cast("memoryview", buffer)
            n = min(len(view), len(self._prefix))
            view[:n] = self._prefix[:n]
            self._prefix = self._prefix[n:]
            return n
        return cast("int", self._source.readinto(buffer))

    def close(self) -> None:
        if self._owned and not self.closed:
            self._source.close()
        super().close()


def _with_extra_column(
    buf: _TableSource, sep: str, name: str
) -> io.StringIO | io.BufferedReader | None:
    """``buf`` (a path, or a stream read from where it is and left open) with
    one more column, ``name``, at the end of its header line.

    The line ends at its first CR or LF, in the codec its byte-order mark
    names. None when it doesn't end within the first `_HEADER_MAX_BYTES`.
    """
    owned = isinstance(buf, (str, os.PathLike))
    source = open(buf, "rb") if owned else buf
    head = source.read(_HEADER_MAX_BYTES)
    text = isinstance(head, str)
    mark, codec = b"", "latin-1"
    if not text:
        mark, codec = next(
            ((m, c) for m, c in _BOM_CODECS if head.startswith(m)), (mark, codec)
        )
    unit = 1 if text else len("\n".encode(codec))
    line_end = -1
    find = cast("Callable[[str | bytes, int], int]", head.find)
    for char in "\r\n":
        token = char if text else char.encode(codec)
        at = find(token, len(mark))
        while at >= 0 and (at - len(mark)) % unit:
            at = find(token, at + 1)
        if at >= 0 and (line_end < 0 or at < line_end):
            line_end = at
    quote = '"' if text else '"'.encode(codec)
    quotes, at = 0, find(quote, len(mark))
    while 0 <= at < (line_end if line_end >= 0 else len(head)):
        quotes += (at - len(mark)) % unit == 0
        at = find(quote, at + 1)
    if (line_end < 0 and len(head) == _HEADER_MAX_BYTES) or quotes % 2:
        # No line end in reach, or the first one sits inside a quoted header
        # cell ("Notes\n(free text)"): the record scan, which follows
        # quoting, reads this table instead.
        if owned:
            source.close()
        return None
    if line_end < 0:
        line_end = len(head)  # a header with no rows and no line end
    added = sep + name
    if text:
        return io.StringIO(head[:line_end] + added + head[line_end:] + source.read())
    prefix = head[:line_end] + added.encode(codec) + head[line_end:]
    return io.BufferedReader(_Prefixed(prefix, source, owned=owned), 1 << 20)


#: Records :func:`_scan_records` scans between progress checkpoints.
_SCAN_REPORT_EVERY = 1 << 16


@dataclass(frozen=True)
class _RecordScan:
    """What :func:`_scan_records` found in a table's records, against a header
    of ``n_fields`` columns."""

    #: Records with a field past the header's last, as (zero-based record,
    #: first physical line, last occupied field).
    overlong: list[tuple[int, int, int]]
    #: Data records, blank lines left out.
    rows: int
    #: Every data record has exactly one field more than the header, and some
    #: hold text in it: the leading field is a row label the header leaves
    #: unnamed (R's `write.table()` with its default row names).
    row_labels: bool


def _scan_records(
    buf: _TableSource,
    sep: str,
    n_fields: int,
    bom: str | None,
    nrows: int | None = None,
) -> _RecordScan:
    """Each CSV record of ``buf`` checked against a header of ``n_fields``.
    With ``nrows``, the scan stops once it has seen the first ``nrows`` rows a
    read takes: the records that are not overlong, or every record while all
    of them so far carry a row label.

    The parser's skiprows counts records, while a researcher opening the file
    sees physical lines. Quoted separators and newlines are data. Empty extra
    fields at the end of a record are common in exported spreadsheets, so a
    record is overlong only when it holds text past the header's last field.
    A record of exactly one field more on every row is the row-label layout
    instead, which a trailing delimiter on every row is not.
    """
    if isinstance(buf, (str, os.PathLike)):
        with open(buf, "rb") as source:
            return _scan_records(source, sep, n_fields, bom, nrows)
    # Only ASCII CSV syntax matters here. Latin-1 decodes every byte of both
    # UTF-8 and legacy exports without changing delimiters or quotes.
    text = isinstance(buf.read(0), str)
    lines = (
        buf if text else io.TextIOWrapper(buf, encoding=bom or "latin-1", newline="")
    )
    overlong = []
    rows = 0
    labelled, filled = True, False
    try:
        for record, (line, width, fields) in enumerate(_record_widths(lines, sep)):
            if not record % _SCAN_REPORT_EVERY:
                # A checkpoint: the loading card stays live, and Cancel works.
                progress.report()
            if not record or not fields:
                continue  # the header, or a blank line the parser skips
            rows += 1
            labelled = labelled and fields == n_fields + 1
            filled = filled or width == n_fields + 1
            if width > n_fields:
                overlong.append((record, line, width))
            if nrows is not None and nrows <= rows - (0 if labelled else len(overlong)):
                break
    finally:
        if not text:
            lines.detach()
        if _can_reread(buf):
            _rewind(buf)
    return _RecordScan(overlong, rows, bool(rows) and labelled and filled)


def _record_widths(
    lines: Iterable[str], sep: str
) -> Generator[tuple[int, int, int], None, None]:
    """Yield the first line, last occupied field and number of fields of each
    logical CSV row."""
    quoted = False
    # Set again by every row's first line, which is never inside quotes.
    first_line, field, width = 0, 1, 0
    for line_number, line in enumerate(lines):
        line = line.rstrip("\r\n")
        if not quoted:
            first_line, field, width = line_number, 1, 0
            if '"' not in line:
                occupied = line.rstrip(sep)
                yield (
                    first_line,
                    occupied.count(sep) + 1 if occupied else 0,
                    line.count(sep) + 1 if line else 0,
                )
                continue
        quoted, field, width = _scan_csv_line(
            line, sep, quoted=quoted, field=field, width=width
        )
        if not quoted:
            yield first_line, width, field


def _scan_csv_line(
    line: str, sep: str, *, quoted: bool, field: int, width: int
) -> tuple[bool, int, int]:
    """Whether a quote is still open, the field reached and the last occupied
    field, after one physical ``line`` of a `_record_widths` row read on from
    that state."""
    offset = 0
    while offset < len(line):
        if not quoted and line[offset] == '"':
            quoted = True
            offset += 1
        if quoted:
            quote = line.find('"', offset)
            if quote < 0:
                # The physical newline is part of this field.
                width = field
                break
            if quote > offset:
                width = field
            offset = quote + 1
            if offset < len(line) and line[offset] == '"':
                width = field
                offset += 1
                continue
            quoted = False
        delimiter = line.find(sep, offset)
        end = len(line) if delimiter < 0 else delimiter
        if end > offset:
            width = field
        if delimiter < 0:
            break
        field += 1
        offset = delimiter + 1
    return quoted, field, width


def _overflow_hint(scan: _RecordScan) -> str:
    """What makes the records :func:`_scan_records` found overlong, likely."""
    if len(scan.overlong) == scan.rows > 1:
        return (
            "Every row has more fields than the header: check that it names "
            "every column"
        )
    return "A delimiter inside a value that isn't quoted does this"


def _overflow_error(name: object, scan: _RecordScan, n_fields: int) -> TableReadError:
    """A whole-table read's refusal of the overlong records in ``scan``."""
    _, line, width = scan.overlong[0]
    count = len(scan.overlong)
    where = f"has a row with more fields than its header: line {line + 1}"
    if count > 1:
        where = (
            f"has {count} rows with more fields than its header: line {line + 1}, "
            "the first,"
        )
    return TableReadError(
        str(name),
        f"{where} has {width}, the header {n_fields}",
        f"{_overflow_hint(scan)}. Fix the file, then read the table again.",
    )


def _skipped_rows_note(scan: _RecordScan) -> str:
    """What a projected read says about the overlong records it skipped."""
    lines = [line for _, line, _ in scan.overlong]
    shown = ", ".join(str(n + 1) for n in lines[:5]) + (" …" if len(lines) > 5 else "")
    one = len(lines) == 1
    return (
        f"Skipped {len(lines)} row{'' if one else 's'} with more fields than the "
        f"header (line{'' if one else 's'} {shown}). {_overflow_hint(scan)}."
    )


#: EyeLink writes a value it could not measure as a bare period. Declared
#: missing for *numeric* columns only: a word whose text is "." is a word, so
#: a blanket ``na_values="."`` would delete it from the stimulus.
MISSING_MARKER = "."

#: One number written with a decimal comma (``117,7``) — how a German- or
#: French-locale export writes every fractional value.
_DECIMAL_COMMA = re.compile(r"^[+-]?\d+,\d+$")
#: ...and the shape a *thousands* separator gives the same characters
#: (``1,204``). A column whose every comma looks like this could be either, so it
#: is reported rather than guessed at.
_THOUSANDS_GROUPED = re.compile(r"^[+-]?[1-9]\d{0,2}(,\d{3})+$")


def _holds_values(values: pd.Series) -> bool:
    """Whether any cell of ``values`` holds something (see `_filled_cells`)."""
    if pd.api.types.is_numeric_dtype(values):
        return bool(values.notna().any())
    # A raw gaze table can run to millions of rows: its first cells usually
    # settle a column that holds values. Only an empty one is read in full.
    if not _filled_cells(values.head(64)).empty:
        return True
    rest = values[values.notna() & ~values.isin(["", MISSING_MARKER])]
    return not _filled_cells(rest).empty


def _filled_cells(values: pd.Series) -> pd.Series:
    """The cells of ``values`` that hold something, as stripped text.

    EyeLink's ``.`` marker and a blank cell are *missing*, not unreadable, so
    they are left out — a planned read already turned them into NaN, and an
    unplanned one must not report them as garbage either.
    """
    text = values[values.notna()].astype(str).str.strip()
    return text[(text != "") & (text != MISSING_MARKER)]


def _unparsed_cells(values: pd.Series, parsed: pd.Series) -> pd.Series:
    """The filled cells of ``values`` that ``parsed`` could not read, as text."""
    failed = parsed.isna() & values.notna()
    if not failed.any():
        return pd.Series([], dtype=str)
    return _filled_cells(values[failed])


def _to_number(values: pd.Series) -> pd.Series:
    """``pd.to_numeric(errors="coerce")``, reading a decimal-comma column too.

    Read plainly, a decimal-comma export (``117,7``) leaves every fractional
    cell unparseable, and NaN then falls through to the silent fallbacks
    downstream — each fixation snapped to its word's centre, each duration read
    as 0. The commas
    are converted only when **every** cell that failed is a decimal-comma number
    and not all of them could be a thousands separator instead; anything else
    stays NaN, for :func:`numeric_parse_issues` to report.
    """
    parsed = pd.to_numeric(values, errors="coerce")
    if pd.api.types.is_numeric_dtype(values):
        return parsed
    failed = _unparsed_cells(values, parsed)
    if failed.empty or not failed.str.fullmatch(_DECIMAL_COMMA).all():
        return parsed
    if failed.str.fullmatch(_THOUSANDS_GROUPED).all():
        return parsed
    converted = pd.to_numeric(failed.str.replace(",", ".", regex=False))
    parsed = parsed.copy()
    parsed.loc[converted.index] = converted
    return parsed


#: Rows looked at — the first few values are all a preview shows, and reading
#: the head keeps it free on a table of millions of rows.
_PREVIEW_ROWS = 200


def mapping_value_preview(
    df: pd.DataFrame | None,
    field_key: str,
    column: object,
    *,
    limit: int = 3,
    show_time_input: bool = False,
) -> str:
    """A few of ``column``'s values and what the app reads them as.

    The mapping editor's value preview: a plausible column name can still hold
    the wrong thing — trial ids picked as a condition, an onset as a duration,
    seconds read as milliseconds — and its first values show it before saving.
    Reads the head of the frame the editor already holds, through the same
    conversions normalization applies (:func:`stable_id`, :func:`_to_number`,
    :func:`time_unit_ms`). ``""`` when there is nothing to show.
    """
    if df is None or not column:
        return ""
    columns = [str(c) for c in trial_mapping_columns(column)]
    if not columns or any(c not in df.columns for c in columns):
        return ""
    head = df.head(_PREVIEW_ROWS)[columns].dropna(how="all")
    if head.empty:
        return "No values in the first rows"
    # Several columns are always joined into one ID; a key no table has is text.
    kind = Value.LABEL if len(columns) > 1 else VALUES.get(field_key, Value.TEXT)
    return _kind_value_preview(
        kind,
        head,
        column,
        columns,
        limit=limit,
        show_time_input=show_time_input,
    )


def _kind_value_preview(
    kind: Value,
    head: pd.DataFrame,
    column: object,
    columns: list[str],
    *,
    limit: int,
    show_time_input: bool,
) -> str:
    """:func:`mapping_value_preview` of the non-empty ``head`` of ``columns``,
    read as a field of ``kind``."""
    values = head[columns[0]].dropna().head(limit)
    match kind:
        case Value.LABEL | Value.NUMBERED:
            ids = trial_id_series(head, column).drop_duplicates().head(limit)
            shown = []
            for index, value in ids.items():
                source = " + ".join(str(head.at[index, c]) for c in columns)
                shown.append(value if source == value else f"{source} → {value}")
            return "Read as IDs: " + ", ".join(shown)
        case Value.TIME:
            factor = time_unit_ms(columns[0])
            converted = show_time_input or factor != 1.0
            return _number_preview(values, " ms", factor, converted=converted)
        case Value.PIXELS:
            return _number_preview(values, " px")
        case Value.COUNT | Value.MEASURE:
            return _number_preview(values, "")
        case Value.AMOUNT | Value.TEXT:
            return ", ".join(f"“{value}”" for value in values.astype(str))
        case _:
            assert_never(kind)


def time_value_preview(
    df: pd.DataFrame | None, column: str, declared: str | None, *, limit: int = 3
) -> str:
    """:func:`mapping_value_preview` of a time column read in its
    ``declared`` unit, each value shown as written beside what it reads as."""
    if df is None or not isinstance(column, str) or column not in df.columns:
        return ""
    values = df.head(_PREVIEW_ROWS)[column].dropna().head(limit)
    if values.empty:
        return "No values in the first rows"
    factor = time_unit_ms(column, declared)
    return _number_preview(values, " ms", factor, converted=True)


def _number_preview(
    values: pd.Series, unit: str, factor: float = 1.0, *, converted: bool = False
) -> str:
    """:func:`mapping_value_preview` of numbers, in ``unit`` after ``factor``;
    ``converted`` shows each value as written beside what it reads as."""
    parsed = _to_number(values)
    if parsed.isna().all():
        return "Not numbers: " + ", ".join(str(v) for v in values)
    shown = []
    for source, value in zip(values, parsed):
        if pd.isna(value):
            shown.append(f"{source} (not a number)")
        elif converted:
            shown.append(f"{source} → {value * factor:,.6g}{unit}")
        else:
            shown.append(f"{value:,.6g}{unit}")
    return ", ".join(shown)


#: What becomes of a fixation or word whose mapped numeric cell is unreadable —
#: said in the warning, because "left empty" means something different per field.
_UNPARSED_CONSEQUENCE = {
    "duration": "those durations stay blank",
    "timestamp": "those start times stay blank",
    "x": "the word box supplies this coordinate if available, otherwise "
    "the fixation is left off the plot",
    "y": "the word box supplies this coordinate if available, otherwise "
    "the fixation is left off the plot",
    "word_id": "those rows have no word id",
}
#: The same for the Words table, where x/y are a box's corner, not a gaze.
_UNPARSED_WORD_CONSEQUENCE = dict.fromkeys(
    _BOX_FIELDS, "those word boxes have no position"
)

#: What an event export writes as the position of a saccade or a blink.
_NO_POSITION = "-"

#: More than this share of a column's values unreadable reads as the wrong
#: column rather than a few bad cells, and the warning says to choose another.
WRONG_COLUMN_SHARE = 0.5


@dataclass(frozen=True)
class UnparsedColumn:
    """How many of one mapped column's cells are not numbers, and which.

    ``rows`` counts every row, so ``unreadable + empty`` is the number of rows
    the load reads as missing — the count *Data checks* reports for them
    (a missing duration or position).
    """

    unreadable: int
    empty: int
    rows: int
    examples: tuple[str, ...]
    #: Every unreadable cell has the shape of a thousands-grouped number.
    thousands: bool

    @property
    def only_no_position(self) -> bool:
        """Every unreadable cell is the ``-`` an event export writes as the
        position of a saccade or a blink."""
        return self.examples == (_NO_POSITION,)

    @property
    def wrong_column(self) -> bool:
        """Most of the filled cells are unreadable: the field is mapped to the
        wrong column."""
        filled = self.rows - self.empty
        return filled > 0 and self.unreadable > WRONG_COLUMN_SHARE * filled


@dataclass(frozen=True)
class ColumnParse:
    """One mapped numeric column read once, for every check that needs it.

    ``parsed`` is :func:`_to_number`'s reading. For a column that is not
    numeric already, ``failed`` is the stripped text of the cells it could not
    read that hold something (index-aligned with the column) and ``empty`` the
    mask of cells that hold nothing: NaN, blank or EyeLink's ``.``.
    """

    parsed: pd.Series
    failed: pd.Series | None = None
    empty: pd.Series | None = None

    @property
    def holds_no_number(self) -> bool:
        """The automatic Word ID rule treats an all-text column as keys."""
        return (
            self.failed is not None
            and not self.failed.empty
            and not self.parsed.notna().any()
        )

    def summary(self, keep: pd.Series | None = None) -> UnparsedColumn | None:
        """The :class:`UnparsedColumn` over the rows ``keep`` selects (all
        rows when ``None``); ``None`` when every filled cell reads."""
        if self.failed is None or self.failed.empty:
            return None
        failed, empty = self.failed, self.empty
        assert empty is not None  # given with `failed`
        if keep is not None:
            failed = failed[keep.loc[failed.index].to_numpy()]
            empty = empty[keep]
            if failed.empty:
                return None
        return UnparsedColumn(
            unreadable=len(failed),
            empty=int(empty.sum()),
            rows=len(empty),
            examples=tuple(str(v) for v in failed.drop_duplicates().head(3)),
            thousands=bool(failed.str.fullmatch(_THOUSANDS_GROUPED).all()),
        )


def _read_column(values: pd.Series) -> ColumnParse:
    parsed = _to_number(values)
    if pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values):
        return ColumnParse(parsed)
    # Only the cells that did not parse are looked at as text: a blank cell or
    # `.` is among them (neither reads as a number), and is empty, not garbage.
    unread = parsed.isna() & values.notna()
    text = values[unread].astype(str).str.strip()
    blank = (text == "") | (text == MISSING_MARKER)
    empty = values.isna()
    if blank.any():
        empty = empty.copy()
        empty.loc[blank[blank].index] = True
    return ColumnParse(parsed, failed=text[~blank], empty=empty)


#: `frame_cache` slot for :func:`column_parse` — a few mapped columns of the
#: one table being mapped.
_COLUMN_PARSE_SLOT = "numeric_column_parse"


def column_parse(
    raw: pd.DataFrame, column: str, *, fingerprint: FrameKey | None = None
) -> ColumnParse:
    """``raw[column]`` read as numbers (:class:`ColumnParse`).

    With ``fingerprint`` (``frame_fingerprint(raw)``) the reading is kept in
    `frame_cache`, so the mapping form's field note and the warnings above
    ✅ Add dataset read a column of a million rows once between them.
    """
    if fingerprint is None:
        return _read_column(raw[column])
    return frame_cache(
        _COLUMN_PARSE_SLOT,
        (fingerprint, column),
        lambda: _read_column(raw[column]),
        keep=16,
    )


def _field_text(key: str, *, fixations: bool) -> tuple[str, str]:
    """``(field name, what its column should hold)`` for a numeric field.

    A warning about a column names the field it fills, as the mapping form
    does, and the column to choose instead: a field mapped to the wrong column
    is the usual reason most of its values aren't numbers."""
    table = TableKind.FIXATIONS if fixations else TableKind.WORDS
    wanted = FIELD.get((table, key))
    return (wanted.label, wanted.holds) if wanted and wanted.holds else (key, "")


def _choose_instead(holds: str) -> str:
    return (
        f"Choose the column that holds {holds}"
        if holds
        else "Choose the column that holds this field's values"
    )


def wrong_column_note(
    raw: pd.DataFrame,
    column: str,
    key: str,
    *,
    fixations: bool = True,
    fingerprint: FrameKey | None = None,
) -> str:
    """The mapping form's note under a numeric field mapped to the wrong column.

    ``""`` unless most of the column's filled cells are not numbers
    (:attr:`UnparsedColumn.wrong_column`) — a few bad cells are the warning
    above ✅ Add dataset alone, as are a fixation position's ``-`` cells: the
    column is the right one, its rows are other events. ``fingerprint`` shares the column's reading
    with that warning (:func:`column_parse`).
    """
    if column not in raw.columns:
        return ""
    read = column_parse(raw, column, fingerprint=fingerprint)
    if key == "word_id" and read.failed is not None and not read.failed.empty:
        return ""  # The Words mapping determines how mixed IDs are read.
    found = read.summary()
    if found is None or not found.wrong_column or found.thousands:
        return ""
    if fixations and key in ("x", "y") and found.only_no_position:
        return ""
    _name, holds = _field_text(key, fixations=fixations)
    examples = ", ".join(f"'{v}'" for v in found.examples)
    return (
        f"{found.unreadable:,} of {found.rows:,} values aren't numbers "
        f"(e.g. {examples}). {_choose_instead(holds)}."
    )


def _mapped_numeric_columns(
    raw: pd.DataFrame, schema: dict[str, Any]
) -> list[tuple[str, str]]:
    """``(key, column)`` for each numeric field mapped to a column of ``raw``,
    the first field for a column mapped twice."""
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key, column in schema.items():
        if key not in NUMERIC_SCHEMA_FIELDS or not isinstance(column, str):
            continue
        if column in seen or column not in raw.columns:
            continue
        seen.add(column)
        pairs.append((key, column))
    return pairs


def _parses_for(
    raw: pd.DataFrame,
    schema: dict[str, Any],
    parses: dict[str, Any] | None,
    fingerprint: FrameKey | None = None,
) -> dict[str, Any]:
    """``{column: ColumnParse}`` for every mapped numeric column, reusing
    ``parses`` when the caller has them."""
    if parses is not None:
        return parses
    return {
        column: column_parse(raw, column, fingerprint=fingerprint)
        for _key, column in _mapped_numeric_columns(raw, schema)
    }


def numeric_parse_issues(
    raw: pd.DataFrame,
    schema: dict[str, Any],
    *,
    table: str,
    fixations: bool = True,
    parses: dict[str, Any] | None = None,
    keep: pd.Series | None = None,
) -> list[str]:
    """Plain-language warnings for mapped numeric columns that did not parse.

    One line per column, naming the field, the column it is mapped to, how
    many of its rows were unreadable or empty, a few examples, what the load
    did with those rows, and what to do — because the load carries on either
    way, and a column read as all-NaN would otherwise produce a
    plausible-looking figure with nothing said. A decimal-comma column that
    :func:`_to_number` converts is not an issue; one whose commas could
    equally be thousands separators is, with that named.

    ``parses`` (:func:`_parses_for`) and ``keep`` — the rows the load keeps —
    come from :func:`normalization_issues`. A Word ID column of text ids is
    not an issue either: :func:`read_word_ids` reads it as keys.
    """
    parses = _parses_for(raw, schema, parses)
    issues: list[str] = []
    for key, column in _mapped_numeric_columns(raw, schema):
        if key == "word_id" and (
            schema.get("word_order")
            or column == WORD_KEY
            or parses[column].holds_no_number
        ):
            continue
        found = parses[column].summary(keep)
        if found is None:
            continue
        name, holds = _field_text(key, fixations=fixations)
        examples = ", ".join(f"'{v}'" for v in found.examples)
        verb = "isn't a number" if found.unreadable == 1 else "aren't numbers"
        line = (
            f"{table}: **{name}** is mapped to `{column}`, but {found.unreadable:,} "
            f"of its {found.rows:,} values {verb} (e.g. {examples})"
        )
        if found.empty:
            line += f" and {found.empty:,} " + ("is" if found.empty == 1 else "are")
            line += " empty"
        consequences = (
            _UNPARSED_CONSEQUENCE if fixations else _UNPARSED_WORD_CONSEQUENCE
        )
        consequence = consequences.get(key, "those cells are left empty")
        if key == "word_id":
            line += f"; {consequence}"
            if fixations and not (schema.get("x") and schema.get("y")):
                line += ". Without X and Y, those fixations are left off the plot"
            line += ". With automatic word order, a Word ID column is read as text only when none of its values is a number. Choose Row order or a position column on Words to keep mixed IDs."
            issues.append(line)
            continue
        line += f"; {consequence}."
        if (
            fixations
            and key in ("x", "y")
            and found.only_no_position
            and not schema.get("event_type")
        ):
            line += (
                f" A row with '{_NO_POSITION}' for its position is usually a "
                "saccade or a blink, not a fixation. To leave those rows out, "
                "choose the column that names each event (such as Category) as "
                "Event type. If the table has none, export it again with it."
            )
        elif found.thousands:
            line += (
                " The comma could be a decimal comma or a thousands separator, so "
                "they were not converted. Re-export the table with a '.' decimal "
                "point and no thousands separator."
            )
        elif found.wrong_column:
            line += f" {_choose_instead(holds)}."
        else:
            line += " If this is the right column, correct those cells in the file."
        issues.append(line)
    return issues


#: A fixation longer than this is not a fixation: a wrong column or unit.
_LONGEST_FIXATION_MS = 3_600_000.0


def _example_numbers(values: pd.Series) -> str:
    return ", ".join(f"{v:g}" for v in values.drop_duplicates().head(3))


def _counted(parts: list[tuple[int, str]]) -> str:
    """``"1 value is negative and 2 are infinite"`` from ``(count, said)``."""
    said = []
    for index, (count, what) in enumerate(parts):
        verb = "is" if count == 1 else "are"
        noun = ("value " if count == 1 else "values ") if index == 0 else ""
        said.append(f"{count:,} {noun}{verb} {what}")
    if len(said) == 1:
        return said[0]
    return ", ".join(said[:-1]) + " and " + said[-1]


def value_range_issues(
    raw: pd.DataFrame,
    schema: dict[str, Any],
    *,
    table: str,
    fixations: bool = True,
    parses: dict[str, Any] | None = None,
    keep: pd.Series | None = None,
) -> list[str]:
    """Warnings for mapped values that read as numbers but cannot be right.

    A duration that is negative, infinite or longer than an hour; a fixation
    position or word-box coordinate that is infinite or too far off any
    screen to draw (:data:`DRAWABLE_PX_LIMIT`); and, for a fixation position, a
    missing value, when :func:`numeric_parse_issues` has not already counted
    it. The load keeps them all; *Data checks* lists the rows. ``parses`` and
    ``keep`` are :func:`numeric_parse_issues`' own.
    """
    parses = _parses_for(raw, schema, parses)
    if fixations:
        keys = ("duration", "x", "y")
    else:
        keys = _BOX_FIELDS
    issues: list[str] = []
    for key in keys:
        column = schema.get(key)
        if not isinstance(column, str) or column not in parses:
            continue
        read = parses[column]
        parsed = read.parsed.astype(float)
        if keep is not None:
            parsed = parsed[keep]
        name, _holds = _field_text(key, fixations=fixations)
        infinite = np.isinf(parsed)
        if key == "duration":
            parts, shown, consequence = _duration_range_parts(
                parsed, infinite, column, schema
            )
        else:
            parts, shown, consequence = _position_range_parts(
                parsed, infinite, read, keep=keep, fixations=fixations
            )
        if not parts:
            continue
        examples = pd.concat(shown) if shown else pd.Series(dtype=float)
        line = f"{table}: **{name}** (`{column}`): {_counted(parts)}"
        if not examples.empty:
            line += f" (e.g. {_example_numbers(examples)})"
        issues.append(f"{line}. {consequence}")
    return issues


#: Consecutive fixations start about one fixation apart. A start-time gap this
#: many times the fixation's duration (or this small a part of it) is a unit.
_UNIT_MISMATCH = 300.0
#: The median duration, in ms, of a table whose durations are in the unit read.
_PLAUSIBLE_MEDIAN_MS = (10.0, 5_000.0)
#: A usual fixation's duration, which an implausible median is measured against.
_TYPICAL_FIXATION_MS = 220.0
#: Fewer gaps between fixations than this say nothing about the unit.
_MIN_UNIT_GAPS = 3


def _fixation_gaps(
    raw: pd.DataFrame, schema: dict[str, Any], starts: np.ndarray, lasts: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The time from each fixation's start to the next one's in its reading,
    and the fixation's duration. Fixations without a start time or a positive
    duration are left out.

    Empty when the times cannot say what unit they are in: rows numbered 0, 1,
    2 … in place of start times, or one row per gaze sample, whose rows mostly
    repeat the duration before them."""
    columns = [c for c in _identity_columns(raw, schema) if c in raw.columns]
    reading = (
        raw.groupby(columns, sort=False, dropna=False).ngroup().to_numpy()
        if columns
        else np.zeros(len(raw), dtype=int)
    )
    usable = np.isfinite(starts) & np.isfinite(lasts) & (lasts > 0)
    reading, starts, lasts = reading[usable], starts[usable], lasts[usable]
    order = np.lexsort((starts, reading))
    reading, starts, lasts = reading[order], starts[order], lasts[order]
    gaps = np.diff(starts)
    follows = (np.diff(reading) == 0) & (gaps > 0)
    none = np.empty(0)
    if (
        not follows.any()
        or np.median(gaps[follows]) == 1
        or (np.diff(lasts)[follows] == 0).mean() > 0.5
    ):
        return none, none
    return gaps[follows], lasts[:-1][follows]


def _likely_time_unit(factor: float, off_by: float) -> str | None:
    """The unit a time column is in when read at ``factor`` ms per unit its
    values come out ``off_by`` times too large; ``None`` past the units known."""
    wanted = round(np.log10(factor / off_by) / 3)
    return next(
        (u for u in TIME_UNITS if round(np.log10(_TIME_UNIT_MS[u]) / 3) == wanted),
        None,
    )


def time_unit_issues(
    raw: pd.DataFrame,
    schema: dict[str, Any],
    *,
    table: str,
    parses: dict[str, Any] | None = None,
    keep: pd.Series | None = None,
) -> list[str]:
    """A warning when the fixations' start times and durations are read in
    units a thousandfold or more apart.

    Older Tobii Pro Lab exports write ``Recording timestamp`` in microseconds
    beside durations in milliseconds, and name neither unit. Of the two
    columns, the start times are named as the wrong one while the durations
    read as fixations last."""
    onset, duration = schema.get("timestamp"), schema.get("duration")
    parses = _parses_for(raw, schema, parses)
    if (
        not isinstance(onset, str)
        or not isinstance(duration, str)
        or onset not in parses
        or duration not in parses
    ):
        return []
    onset_unit = declared_unit(schema, "timestamp")
    duration_unit = declared_unit(schema, "duration")
    starts = _as_ms(parses[onset].parsed, onset, onset_unit).astype(float)
    lasts = _as_ms(parses[duration].parsed, duration, duration_unit).astype(float)
    if keep is not None:
        raw, starts, lasts = raw[keep], starts[keep], lasts[keep]
    gaps, lasts_ms = _fixation_gaps(raw, schema, starts.to_numpy(), lasts.to_numpy())
    if len(gaps) < _MIN_UNIT_GAPS:
        return []
    ratio = float(np.median(gaps / lasts_ms))
    if 1 / _UNIT_MISMATCH < ratio < _UNIT_MISMATCH:
        return []
    low, high = _PLAUSIBLE_MEDIAN_MS
    typical = float(np.median(lasts_ms))
    if low <= typical <= high:
        name, column, off_by = "Timestamp", onset, ratio
        factor = time_unit_ms(onset, onset_unit)
    else:
        name, column, off_by = "Duration", duration, typical / _TYPICAL_FIXATION_MS
        factor = time_unit_ms(duration, duration_unit)
    unit = _likely_time_unit(factor, off_by)
    apart = f"{ratio:,.0f} times as long as" if ratio > 1 else f"1/{1 / ratio:,.0f} of"
    line = (
        f"{table}: start times (`{onset}`) and durations (`{duration}`) don't "
        "seem to be in the same unit: the time from one fixation to the next is "
        f"{apart} a fixation."
    )
    if unit is not None and _TIME_UNIT_MS[unit] != factor:
        line += (
            f" `{column}` looks like {TIME_UNITS[unit]}: choose that unit for "
            f'**{name}** (`"{unit_key(name.lower())}": "{unit}"` in a mapping).'
        )
    return [line]


def _masked_parts(
    parsed: pd.Series, masks: Iterable[tuple[pd.Series, str]]
) -> tuple[list[tuple[int, str]], list[pd.Series]]:
    """The count and description of each non-empty mask of ``parsed``, and the
    values each one holds."""
    parts: list[tuple[int, str]] = []
    shown: list[pd.Series] = []
    for mask, what in masks:
        if mask.any():
            parts.append((int(mask.sum()), what))
            shown.append(parsed[mask])
    return parts, shown


def _duration_range_parts(
    parsed: pd.Series, infinite: pd.Series, column: str, schema: dict[str, Any]
) -> tuple[list[tuple[int, str]], list[pd.Series], str]:
    """:func:`value_range_issues`' counts, example values and consequence for
    the duration column."""
    ms = _as_ms(parsed, column, declared_unit(schema, "duration"))
    negative = ms < 0
    too_long = (ms > _LONGEST_FIXATION_MS) & ~infinite
    parts, shown = _masked_parts(
        parsed,
        (
            (negative, "negative"),
            (infinite & ~negative, "infinite"),
            (too_long, "longer than an hour"),
        ),
    )
    consequence = (
        "They are kept as they are, and they distort reading-time sums "
        "and marker sizes. Check the column and its unit."
    )
    return parts, shown, consequence


def _position_range_parts(
    parsed: pd.Series,
    infinite: pd.Series,
    read: ColumnParse,
    *,
    keep: pd.Series | None,
    fixations: bool,
) -> tuple[list[tuple[int, str]], list[pd.Series], str]:
    """:func:`value_range_issues`' counts, example values and consequence for
    a fixation position or word-box coordinate column."""
    far = (parsed.abs() > DRAWABLE_PX_LIMIT) & ~infinite
    parts, shown = _masked_parts(
        parsed,
        (
            (infinite, "infinite"),
            (far, "too far off the screen to draw"),
        ),
    )
    # Empty cells beside unreadable ones are counted in
    # `numeric_parse_issues`' line for this column already.
    missing = 0
    if fixations and read.summary(keep) is None:
        empty = read.empty if read.empty is not None else parsed.isna()
        missing = int((empty[keep] if keep is not None else empty).sum())
    if missing:
        parts.append((missing, "empty"))
    if fixations:
        consequence = (
            "A word ID can supply the missing coordinate from its word box. "
            "Fixations still missing a coordinate are left off the plot."
            if missing
            else "Those fixations are left off the plot."
        )
    else:
        consequence = "Those word boxes are left off the plot."
    return parts, shown, consequence


class UnplacedFixationsError(ValueError):
    """Fixations with no position whose text Word IDs name no word.

    With no X and Y, a fixation is placed at the center of the word box its
    Word ID names. A text Word ID (``w1``, ``w2`` …) names a word only through
    the same text in the Words table (:func:`match_text_word_ids`), so when
    either table's Word IDs are text and not one fixation's names a word of
    its trial, every fixation is left without a position. Raised by
    :func:`harmonize_frames` — so by the headless API and every loader built
    on it — rather than load a dataset with nothing to draw: the add-dataset
    wizard and ✏️ Edit dataset block on it, and the CLI prints it. Numeric
    Word IDs on both sides are matched as numbers, and an id that names no box
    leaves only that fixation unplaced."""


def _identity_columns(source: pd.DataFrame, schema: dict[str, Any]) -> list[str]:
    """The source columns a row's (participant, trial) identity is built from."""
    columns: list[Any] = []
    if schema.get("participant"):
        columns += trial_mapping_columns(schema["participant"])
    columns += trial_mapping_columns(schema["trial"])
    return [c for c in dict.fromkeys(columns) if c in source.columns]


def _id_missing(values: pd.Series) -> pd.Series:
    """Cells that hold no id: missing, or text that is only whitespace — which
    :func:`stable_id` would turn into an empty id, a trial named ``""``."""
    missing = values.isna()
    if pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values):
        return missing
    # Tested per distinct value: an id column has few, and a corpus many rows.
    distinct = pd.Series(values[~missing].unique())
    blank = distinct[distinct.astype(str).str.strip().eq("")]
    return missing | values.isin(blank) if len(blank) else missing


#: An *Event type* name that marks a fixation: Tobii Pro Lab and SMI BeGaze
#: write ``Fixation``, GazePlotter's CSV ``fixation``; a numeric code column
#: marks one with ``0``.
_FIXATION_EVENT_NAME = "fixation"
#: Values that show a column names eye events, so auto-detection proposes it
#: as the *Event type* only when it holds one: ``category`` is also an
#: ordinary metadata name.
_EYE_EVENT_NAMES = frozenset(
    {"fixation", "saccade", "blink", "unclassified", "eyesnotfound"}
)
#: Column names (folded by :func:`_norm_col`) whose numeric codes auto-detection
#: reads as eye events. ``category`` is left out: its numbers are as likely a
#: condition as an event.
_EVENT_CODE_COLUMNS = frozenset({"eyemovementtype"})


def _event_names(values: pd.Series) -> pd.Series:
    """Each cell of an *Event type* column as a lower-case name."""
    return values.astype("string").str.strip().str.casefold()


def _event_labels(values: pd.Series) -> pd.Series:
    """Event values as the import lists them: a numeric code read as float
    (``1.0``, from a column with a blank cell) as the whole number written."""
    codes = pd.to_numeric(values, errors="coerce")
    whole = codes.notna() & codes.mod(1).eq(0)
    labels = values.astype(object).to_numpy(copy=True)
    picked = whole.to_numpy()
    labels[picked] = [str(int(c)) for c in codes.to_numpy()[picked]]
    return pd.Series(labels, index=values.index, dtype="string").fillna("(empty)")


def _names_fixation(values: pd.Series) -> pd.Series:
    """Which cells of an *Event type* column mark a fixation, by name or by the
    code ``0`` (``0.0`` too: a numeric column with a blank cell reads as float)."""
    by_name = _event_names(values).eq(_FIXATION_EVENT_NAME)
    by_code = pd.to_numeric(values, errors="coerce").eq(0)
    return (by_name.fillna(False) | by_code).astype(bool)


def names_eye_events(values: pd.Series, column: object = None) -> bool:
    """Whether ``values`` hold eye-event names such as Fixation or Saccade, or,
    in a column named like :data:`_EVENT_CODE_COLUMNS`, whole-number codes with
    ``0`` for a fixation."""
    values = values.dropna()
    if _event_names(values).isin(_EYE_EVENT_NAMES).any():
        return True
    if _norm_col(column) not in _EVENT_CODE_COLUMNS:
        return False
    codes = pd.to_numeric(values, errors="coerce")
    return bool(codes.notna().all() and codes.mod(1).eq(0).all() and codes.eq(0).any())


@dataclass(frozen=True)
class FixationEvents:
    """Which rows of a Fixations table hold fixations, by its *Event type*.

    ``fixation`` marks the rows the column names a fixation (every row when it
    names none). ``keep`` marks the rows read: of those, and of the rows of one
    fixation repeated once per gaze sample, only the first. ``notes`` say what
    was left out."""

    fixation: pd.Series
    keep: pd.Series
    notes: tuple[str, ...] = ()


def _repeated_samples(
    rows: pd.DataFrame, schema: dict[str, Any], fixation_id: str
) -> pd.Series:
    """The rows of ``rows`` that repeat an earlier row's fixation: the same
    reading, screen, fixation ID, duration and position. Per-sample exports
    repeat all of these; IDs that restart per eye or per screen differ in the
    rest. A row with no fixation ID repeats nothing."""
    # Not the word ID: one fixation's samples can hit different words.
    event_columns = [
        schema[k]
        for k in ("screen_id", "text_id", "duration", "x", "y")
        if isinstance(schema.get(k), str) and schema[k] in rows.columns
    ]
    # The eye too: two eyes' fixations can share an ID, duration and an
    # unmapped position (a word-box-only export).
    eyes = [c for c, dest, _kind, _cat in FIX_OPTIONAL_FIELDS if dest == "eye"]
    eye_columns = [c for c in eyes if c in rows.columns]
    subset = [
        *_identity_columns(rows, schema),
        fixation_id,
        *event_columns,
        *eye_columns,
    ]
    return rows.duplicated(subset=list(dict.fromkeys(subset))) & ~_id_missing(
        rows[fixation_id]
    )


def fixation_events(
    raw: pd.DataFrame, schema: dict[str, Any], *, table: str
) -> FixationEvents:
    """The rows of ``raw`` the *Event type* mapping keeps (:class:`FixationEvents`).

    A column with no fixation in it keeps every row and says so: reading
    nothing is never the right answer to a wrong pick."""
    every = pd.Series(True, index=raw.index)
    column = schema.get("event_type")
    if not isinstance(column, str) or column not in raw.columns:
        return FixationEvents(every, every)
    fixation = _names_fixation(raw[column])
    if not fixation.any():
        return FixationEvents(
            every,
            every,
            (
                f"{table}: **Event type** is mapped to `{column}`, but none of "
                "its values is Fixation, so every row is read as a fixation.",
            ),
        )
    notes: list[str] = []
    if not fixation.all():
        counts = _event_labels(raw.loc[~fixation, column])
        breakdown = ", ".join(
            f"{name}: {n:,}" for name, n in counts.value_counts().items()
        )
        notes.append(
            f"{table}: {int((~fixation).sum()):,} rows are not fixations by "
            f"`{column}` ({breakdown}), so they were left out."
        )
    keep = fixation
    fixation_id = schema.get("fixation_id")
    if isinstance(fixation_id, str) and fixation_id in raw.columns:
        rows = raw.loc[fixation]
        repeated = _repeated_samples(rows, schema, fixation_id).to_numpy()
        if repeated.any():
            # By position: a caller's frame can repeat index labels.
            read = fixation.to_numpy().copy()
            read[np.flatnonzero(read)[repeated]] = False
            keep = pd.Series(read, index=raw.index)
            held = int(read.sum())
            notes.append(
                f"{table}: {len(rows):,} rows hold {held:,} "
                f"fixation{'' if held == 1 else 's'}, "
                f"one row per gaze sample; each `{fixation_id}` is read once, "
                "from its first row."
            )
    return FixationEvents(fixation, keep, tuple(notes))


def _rows_missing_identity(
    source: pd.DataFrame, schema: dict[str, Any]
) -> tuple[pd.Series, pd.Series]:
    """``(blank, unkeyed)`` row masks: rows with no participant or trial id.

    A row missing either cannot belong to any trial, and its NaN would crash
    the load outright — one ``,,,,`` line, the blank row Excel leaves at the end
    of a sheet, would make the whole dataset impossible to add. ``blank`` is the
    rows that hold nothing at all, which are not data and go quietly;
    ``unkeyed`` is the rest, which hold data and are reported. An id that is
    only whitespace counts as missing. Only the missing rows are
    inspected cell by cell, so a clean table costs one ``isna`` and one pass
    over the distinct values per id column.
    """
    columns = _identity_columns(source, schema)
    missing = source[columns].apply(_id_missing).any(axis=1) if columns else None
    none = pd.Series(False, index=source.index)
    if missing is None or not missing.any():
        return none, none
    rows = source.loc[missing].drop(columns=[SOURCE_FILE_COLUMN], errors="ignore")
    empty = rows.apply(lambda c: c.isna() | (c.astype(str).str.strip() == ""))
    blank = none.copy()
    blank.loc[rows.index] = empty.all(axis=1)
    return blank, missing & ~blank


def _cleaned(
    kind: TableKind,
    raw: pd.DataFrame,
    schema: dict[str, Any],
    keep_columns: set[Any] | None = None,
) -> pd.DataFrame:
    """``raw`` cleaned as its mapping says (:func:`table_cleaning.clean`)."""
    from .table_cleaning import clean

    return clean(kind, raw, schema, keep_columns).frame


def _warn_cleaning(
    kind: TableKind,
    raw: pd.DataFrame,
    schema: dict[str, Any],
    keep_columns: set[Any] | None,
    *,
    table: str,
) -> None:
    """Say which codes and repeated rows ``raw`` still holds, as
    ``UserWarning`` s; the import screen offers to clean them instead."""
    from .table_cleaning import cleaning_issues

    for issue in cleaning_issues(kind, raw, schema, table=table, keep=keep_columns):
        warnings.warn(issue.replace("`", "'"), UserWarning, stacklevel=5)


def input_row_counts(
    kind: TableKind,
    source: pd.DataFrame,
    schema: dict[str, Any],
    normalized_rows: int,
    *,
    keep_columns: set[Any] | None = None,
) -> dict[str, Any]:
    """Rows supplied and rows usable before stimulus words expand across readings."""
    from .table_cleaning import clean

    counts = {
        "read": len(source),
        "eligible": normalized_rows,
        "blank": 0,
        "missing_identity": 0,
        "missing_id_columns": [],
        "not_fixations": 0,
        "repeated_samples": 0,
        "repeated_rows": 0,
    }
    if normalized_rows != len(source):
        blank, unkeyed = _rows_missing_identity(source, schema)
        keyed = ~(blank | unkeyed)
        events = fixation_events(source, schema, table="")
        kept = pd.Series(False, index=source.index)
        kept.iloc[clean(kind, source, schema, keep_columns).rows] = True
        counts.update(
            blank=int(blank.sum()),
            missing_identity=int(unkeyed.sum()),
            not_fixations=int((keyed & ~events.fixation).sum()),
            repeated_samples=int((keyed & events.fixation & ~events.keep).sum()),
            repeated_rows=int((~kept & ~(blank | unkeyed)).sum()),
            missing_id_columns=[
                c
                for c in _identity_columns(source, schema)
                if _id_missing(source.loc[unkeyed, c]).any()
            ],
        )
    return counts


def _drop_rows_missing_identity(
    source: pd.DataFrame, schema: dict[str, Any]
) -> pd.DataFrame:
    """``source`` without the rows :func:`_rows_missing_identity` flags."""
    blank, unkeyed = _rows_missing_identity(source, schema)
    keep = ~(blank | unkeyed)
    return source if keep.all() else source.loc[keep]


def unnamed_participant_issues(
    raw: pd.DataFrame, schema: dict[str, Any], *, table: str
) -> list[str]:
    """A warning when several files with no Participant ID mapped hold the
    same trial, so their readers' rows are read as one participant.

    Some exports (Gazepoint's, one file per participant) name the participant
    only in the file name. Which part of a name is the participant, if any, is
    for the user to say. Files that each hold their own trials (one file per
    trial) are one reader's, and say nothing; nor do files whose name is
    already mapped.
    """
    if schema.get("participant") or SOURCE_FILE_COLUMN not in raw.columns:
        return []
    if SOURCE_FILE_COLUMN in schema_source_columns(schema):
        return []
    trial = [c for c in trial_mapping_columns(schema.get("trial") or []) if c in raw]
    if not trial:
        return []
    files_per_trial = raw.groupby(trial, dropna=True, sort=False)[
        SOURCE_FILE_COLUMN
    ].nunique()
    if not bool((files_per_trial > 1).any()):
        return []
    files = int(raw[SOURCE_FILE_COLUMN].nunique(dropna=True))
    return [
        f"{table}: no Participant ID is mapped, so the rows of these {files:,} "
        "files are read as one participant, and files holding the same trial "
        "are read as one reading. If each file is a different participant, map "
        "Participant ID to `source_file` (each file's name), or to part of the "
        "name (**Extract IDs from file names or columns** when adding a dataset)."
    ]


def _warn_unnamed_participants(
    raw: pd.DataFrame, schema: dict[str, Any], *, table: str
) -> None:
    """Raise :func:`unnamed_participant_issues` as ``UserWarning`` for the
    headless API and ``render``; the wizard shows it above ✅ Add dataset."""
    for issue in unnamed_participant_issues(raw, schema, table=table):
        plain = issue.replace("**", "").replace("`", "'")
        warnings.warn(plain, UserWarning, stacklevel=4)


def identity_issues(
    raw: pd.DataFrame,
    schema: dict[str, Any],
    *,
    table: str,
    unkeyed: pd.Series | None = None,
) -> list[str]:
    """A warning for rows that hold data but no participant or trial id.

    ``unkeyed`` is :func:`_rows_missing_identity`'s second mask, when the
    caller already has it."""
    if unkeyed is None:
        _, unkeyed = _rows_missing_identity(raw, schema)
    count = int(unkeyed.sum())
    if not count:
        return []
    columns = [
        c
        for c in _identity_columns(raw, schema)
        if _id_missing(raw.loc[unkeyed, c]).any()
    ]
    named = ", ".join(f"`{c}`" for c in columns)
    if count == 1:
        said = "1 row has no value in {}, so it belongs to no trial and was left out"
    else:
        said = f"{count:,} rows have no value in {{}}, so they belong to no trial and were left out"
    return [f"{table}: {said.format(named)}."]


#: Positions that never leave this band are fractions of the screen, not
#: pixels: Gazepoint's FPOGX/FPOGY and Pupil Labs' normalized positions. Wider
#: than 0–1, because a fraction strays a little off-screen.
_FRACTION_BAND = (-0.5, 1.5)
#: Headers that say a position is a fraction of the screen whatever its
#: values: Gazepoint's fixation (FPOG) and best (BPOG) point of gaze, Pupil
#: Cloud's ``[normalized]`` surface positions, Pupil Core's ``x_norm`` and
#: ``norm_pos_x``, and Tobii's ``(MCSnorm)``.
_FRACTION_HEADER = re.compile(
    r"^[FB]POG[XY]$|\[normalized\]|norm_pos|^[xy]_norm$|MCSnorm", re.IGNORECASE
)
#: Pupil Core counts y up from the bottom of the surface; the others, like
#: pixels, down from the top.
_FROM_BOTTOM_HEADER = re.compile(r"norm_pos|^[xy]_norm$", re.IGNORECASE)


@dataclass(frozen=True)
class ScreenFractions:
    """X/Y columns that hold fractions of the screen rather than pixels."""

    x: str
    y: str
    #: Whether y counts up from the bottom of the screen (Pupil Core).
    from_bottom: bool


def screen_fractions(
    raw: pd.DataFrame,
    schema: Mapping[str, Any],
    *,
    parses: dict[str, Any] | None = None,
) -> ScreenFractions | None:
    """The mapped X/Y columns when they are fractions of the screen.

    Their headers say so (:data:`_FRACTION_HEADER`), or every position falls
    in :data:`_FRACTION_BAND` with some strictly between 0 and 1 — no
    scanpath in pixels fits in a 2-pixel square. ``parses`` are
    :func:`normalization_issues`' readings of the columns.
    """
    x, y = schema.get("x"), schema.get("y")
    if not (isinstance(x, str) and isinstance(y, str)):
        return None
    if x not in raw.columns or y not in raw.columns:
        return None
    parses = parses or {}
    xs = parses[x].parsed if x in parses else _to_number(raw[x])
    ys = parses[y].parsed if y in parses else _to_number(raw[y])
    named = bool(_FRACTION_HEADER.search(x) and _FRACTION_HEADER.search(y))
    if not _in_fraction_band(xs, ys, named=named):
        return None
    return ScreenFractions(x, y, bool(_FROM_BOTTOM_HEADER.search(y)))


def _in_fraction_band(xs: pd.Series, ys: pd.Series, *, named: bool) -> bool:
    """Whether every position falls in :data:`_FRACTION_BAND`: a file
    already converted to pixels keeps its vendor's headers. Unless the
    headers say fractions (``named``), some X must also fall strictly between
    0 and 1: all 0 or all 1 is degenerate data, not a fraction."""
    both = xs.notna() & ys.notna()
    low, high = _FRACTION_BAND
    xs, ys = xs[both], ys[both]
    if not (xs.between(low, high).all() and ys.between(low, high).all()):
        return False
    if named:
        return True
    return bool(both.any() and xs.between(0, 1, inclusive="neither").any())


def declared_screen_size(schema: Mapping[str, Any] | None) -> tuple[int, int] | None:
    """The mapping's ``screen_size``, ``(width, height)`` in px, or ``None``.

    Raises ``ValueError`` on a value that is not two positive numbers; a
    ``"1920x1080"`` string is read too, as the CLI and a hand-written settings
    file spell it.
    """
    value = (schema or {}).get(SCREEN_SIZE_KEY)
    if value is None or value == "":
        return None
    parts: Sequence[Any]
    if isinstance(value, str):
        parts = re.split(r"\s*[x×,]\s*", value.strip(), flags=re.IGNORECASE)
    elif isinstance(value, Sequence):
        parts = value
    else:
        parts = ()
    try:
        width, height = (float(part) for part in parts)
    except (TypeError, ValueError):
        width = height = float("nan")
    if not (np.isfinite(width) and np.isfinite(height) and width > 0 and height > 0):
        raise ValueError(
            f"{SCREEN_SIZE_KEY!r} is {value!r}; it is the screen's width and "
            "height in px, such as [1920, 1080]"
        )
    return round(width), round(height)


def fraction_screen(schema: Mapping[str, Any] | None) -> tuple[tuple[int, int], bool]:
    """The screen that screen fractions are scaled to, and whether it was
    assumed: the mapping's ``screen_size``, else the app's default screen,
    which is also the canvas the app draws on when no screen is given."""
    size = declared_screen_size(schema)
    if size is not None:
        return size, False
    return (int(DEFAULT_FIGURE_SIZE[0]), int(DEFAULT_FIGURE_SIZE[1])), True


def screen_fraction_issues(
    raw: pd.DataFrame,
    schema: dict[str, Any],
    *,
    table: str,
    parses: dict[str, Any] | None = None,
) -> list[str]:
    """What the load does with X/Y that are fractions of the screen: scale
    them to the screen's pixels (:func:`_scale_screen_fractions`)."""
    fractions = screen_fractions(raw, schema, parses=parses)
    if fractions is None:
        return []
    try:
        (width, height), assumed = fraction_screen(schema)
    except ValueError:
        return []  # the mapping's own blocker says why
    canvas = [schema.get(key) for key in ("canvas_width", "canvas_height")]
    if all(isinstance(column, str) and column in raw for column in canvas):
        screen = f"of each row's screen (`{canvas[0]}` × `{canvas[1]}`)"
        assumed = False
    else:
        screen = f"of a {width} × {height} px screen"
    bottom = ", y counted from the bottom" if fractions.from_bottom else ""
    line = (
        f"{table}: the positions in `{fractions.x}` / `{fractions.y}` are "
        f"fractions of the screen{bottom}, so they are read as pixels {screen}."
    )
    if assumed:
        line += (
            " No screen size was given, so this one is assumed. If word boxes "
            "or a stimulus image are in pixels, give the real screen size "
            "(`screen_size` in the column mapping) so the positions line up "
            "with them."
        )
    return [line]


def _scale_screen_fractions(
    df: pd.DataFrame,
    source: pd.DataFrame,
    schema: dict[str, Any],
    names: dict[str, SourceName],
    *,
    renormalizing: bool,
) -> None:
    """Scale ``df``'s X/Y, read from ``source``, to pixels when they are
    fractions of the screen: by each row's mapped canvas size where it has
    one, else by :func:`fraction_screen`'s. A loaded table re-read
    (``renormalizing``) holds pixels already."""
    if renormalizing or "x" not in df or "y" not in df:
        return
    # The positions as `df` already read them, not read again.
    parsed: dict[str, Any] = {
        str(schema[key]): SimpleNamespace(parsed=df[key])
        for key in ("x", "y")
        if isinstance(schema.get(key), str)
    }
    fractions = screen_fractions(source, schema, parses=parsed)
    if fractions is None:
        return
    (width, height), _assumed = fraction_screen(schema)
    widths: pd.Series | float = width
    heights: pd.Series | float = height
    if CANVAS_WIDTH in df and CANVAS_HEIGHT in df:
        widths = pd.to_numeric(df[CANVAS_WIDTH], errors="coerce").fillna(width)
        heights = pd.to_numeric(df[CANVAS_HEIGHT], errors="coerce").fillna(height)
    ys = 1 - df["y"] if fractions.from_bottom else df["y"]
    df["x"] = df["x"] * widths
    df["y"] = ys * heights
    for key, column in (("x", fractions.x), ("y", fractions.y)):
        names[key] = SourceName((column,), CONVERTED, f"{column}{FRACTION_NOTE}")


def normalization_issues(
    raw: pd.DataFrame,
    schema: dict[str, Any],
    *,
    table: str,
    fixations: bool = False,
    fingerprint: FrameKey | None = None,
    scaling: bool = True,
) -> list[str]:
    """Everything the load will do to ``raw`` under ``schema`` that the user
    should hear about: rows left out for want of an id, mapped numeric columns
    that did not parse or hold values that cannot be right, and — for
    ``fixations``, whose X/Y are gaze positions rather than box origins —
    positions that are screen fractions rather than pixels.

    Each mapped numeric column is read once for all of these
    (:func:`column_parse`; kept between reruns when ``fingerprint`` is
    ``frame_fingerprint(raw)``).
    """
    issues: list[str] = []
    if fixations and schema.get("event_type"):
        events = fixation_events(raw, schema, table=table)
        issues += events.notes
        if not events.keep.all():
            # The checks below count the fixations the load keeps. A subset
            # is not the frame ``fingerprint`` names.
            raw, fingerprint = raw.loc[events.keep], None
    blank, unkeyed = _rows_missing_identity(raw, schema)
    issues += identity_issues(raw, schema, table=table, unkeyed=unkeyed)
    # The value checks count the rows the load keeps, so their counts are the
    # ones *Data checks* reports on the loaded table. A mask, not a copy of
    # the table.
    dropped = blank | unkeyed
    keep = ~dropped if dropped.any() else None
    parses = _parses_for(raw, schema, None, fingerprint)
    issues += numeric_parse_issues(
        raw, schema, table=table, fixations=fixations, parses=parses, keep=keep
    )
    issues += value_range_issues(
        raw, schema, table=table, fixations=fixations, parses=parses, keep=keep
    )
    if fixations:
        issues += time_unit_issues(raw, schema, table=table, parses=parses, keep=keep)
    if fixations and scaling:
        issues += screen_fraction_issues(raw, schema, table=table, parses=parses)
    return issues


def _warn_normalization_issues(
    raw: pd.DataFrame,
    schema: dict[str, Any],
    *,
    table: str,
    fixations: bool = False,
    scaling: bool = True,
) -> None:
    """Raise each :func:`normalization_issues` line as a ``UserWarning``.

    The headless API and ``render`` have no page to put a warning on, so the
    normalizers say it themselves; the wizard shows the same lines above
    ✅ Add dataset. A loaded table re-read (not ``scaling``) holds pixels.
    """
    issues = normalization_issues(
        raw, schema, table=table, fixations=fixations, scaling=scaling
    )
    for issue in issues:
        plain = issue.replace("**", "").replace("`", "'")
        warnings.warn(plain, UserWarning, stacklevel=4)


@dataclass(frozen=True)
class ReadPlan:
    """Which columns to parse out of a table, and what counts as missing in them.

    ``columns`` is ``None`` for "parse everything" — the honest answer when the
    mapping claims nothing in the header, so there is no basis on which to drop
    anything.
    """

    columns: tuple[str, ...] | None = None
    na_values: dict[str, list[str]] = field(default_factory=dict)
    #: Columns read as the literal text of each cell, with no cell taken as
    #: missing. The word-text column: "None", "NA" and "null" are words a
    #: stimulus can contain, and pandas' default NA spellings would turn every
    #: one of them into NaN before normalization sees it.
    verbatim: tuple[str, ...] = ()
    #: Identity columns (participant, trial, text, screen) read as text, so a
    #: zero-padded id survives: CSV inference reads `007` as the number 7,
    #: while the same id in a Parquet table stays "007", and the two tables
    #: would then share no participant at all. Missing cells stay missing.
    identity: tuple[str, ...] = ()

    def narrowed_to(self, available: Iterable[str]) -> ReadPlan:
        """This plan restricted to the columns one file actually has.

        A multi-file read — several uploads, or several members of one zip —
        plans from the *union* of their headers, and ``usecols`` raises on a
        name the file it is reading does not carry. Narrowing per file is what
        keeps a heterogeneous set readable (``read_tables``: "fields absent from
        a file become NaN"). An empty intersection degrades to reading the
        whole file rather than to reading none of it: a file this plan cannot
        describe is one there is no basis to prune.
        """
        if self.columns is None:
            return self
        present = set(available)
        columns = tuple(name for name in self.columns if name in present)
        verbatim = tuple(c for c in self.verbatim if c in present)
        identity = tuple(c for c in self.identity if c in present)
        if not columns:
            return ReadPlan(verbatim=verbatim, identity=identity)
        return ReadPlan(
            columns=columns,
            na_values={k: v for k, v in self.na_values.items() if k in present},
            verbatim=verbatim,
            identity=identity,
        )


def _read_kwargs(
    plan: ReadPlan | None, file_columns: Sequence[str] | None = None
) -> dict[str, Any]:
    """``read_csv`` keywords for a plan (nothing at all for ``None``).

    An empty ``columns`` reads the whole file, matching the columnar readers in
    :func:`_read_by_extension` — `usecols=[]` would parse nothing at all, and
    the two must not disagree about what an empty plan means.

    Whole-file reads use ``file_columns`` to distinguish identity and verbatim
    columns from fields that use pandas' ordinary missing-value spellings.
    """
    if plan is None:
        return {}
    kwargs: dict[str, Any] = {}
    if plan.columns:
        kwargs["usecols"] = list(plan.columns)
    text = {column: str for column in (*plan.identity, *plan.verbatim)}
    if text:
        kwargs["dtype"] = text
    if plan.verbatim or plan.identity:
        kwargs.update(_verbatim_na_kwargs(plan, plan.columns or file_columns or ()))
    elif plan.na_values:
        kwargs["na_values"] = plan.na_values
    return kwargs


def _verbatim_na_kwargs(plan: ReadPlan, columns: Iterable[str]) -> dict[str, Any]:
    """NA keywords under which no cell of a plan's verbatim columns is missing.

    A per-column ``na_values`` only adds to pandas' default spellings, and the
    defaults reach a column read as ``str`` or through a converter too. So the
    defaults are switched off and given back, with the plan's own spellings, to
    every other column of ``columns`` — the ones being read — by name.
    """
    na_values = {
        column: sorted(PANDAS_DEFAULT_NA | set(plan.na_values.get(column, ())))
        for column in columns
        if column not in plan.verbatim
    }
    # Blank IDs are missing. Any nonempty spelling (including "NA" and
    # "NULL") identifies a reader, trial, text, screen or word literally.
    for column in plan.identity:
        if column not in plan.verbatim:
            na_values[column] = [""]
    return {"keep_default_na": False, "na_values": na_values}


#: pandas' own default missing-value spellings (``read_csv``'s ``na_values``
#: docs). Spelled out because a read with a verbatim column has to switch the
#: defaults off and hand them back to every *other* column by name.
PANDAS_DEFAULT_NA = frozenset(
    {
        "",
        "#N/A",
        "#N/A N/A",
        "#NA",
        "-1.#IND",
        "-1.#QNAN",
        "-NaN",
        "-nan",
        "1.#IND",
        "1.#QNAN",
        "<NA>",
        "N/A",
        "NA",
        "NULL",
        "NaN",
        "None",
        "n/a",
        "nan",
        "null",
    }
)


def _excel_na_kwargs(buf: _TableSource, plan: ReadPlan | None) -> dict[str, Any]:
    """Read the header from the open workbook to set each column's NA rules."""
    if plan is None:
        return {}
    kwargs: dict[str, Any] = {}
    if plan.identity:
        kwargs["dtype"] = {column: str for column in plan.identity}
    if not (plan.verbatim or plan.identity):
        return kwargs
    header = list(pd.read_excel(buf, sheet_name=0, nrows=0).columns)
    return {**kwargs, **_verbatim_na_kwargs(plan, header)}


def verbatim_text_plan(
    header: Sequence[str], schema: dict[str, Any] | None = None
) -> ReadPlan:
    """A whole-table words plan: the word text verbatim, the ids as text.

    For readers that parse every column (the headless API) but still must not
    lose a word spelled "None" or "NA", nor merge reader ``01`` into
    reader ``1`` by reading the ids as numbers. ``schema`` is the caller's own
    word mapping; without one the columns are auto-detected from the header,
    the way the mapping itself will be.
    """
    names = list(header)
    schema = schema or propose_word_schema(pd.DataFrame(columns=names))
    text = schema.get("text")
    verbatim = (text,) if isinstance(text, str) and text in names else ()
    return ReadPlan(
        verbatim=verbatim, identity=_identity_columns_in(names, schema, verbatim)
    )


def identity_text_plan(
    header: Sequence[str],
    schema: dict[str, Any] | None = None,
    *,
    kind: TableName = "fixations",
    word_schema: Mapping[str, Any] | None = None,
) -> ReadPlan:
    """A whole-table plan that reads only the identity columns as text.

    The headless counterpart of what :func:`plan_table_read` does for the app,
    for the tables whose word text is not at stake (fixations, raw gaze): the
    participant / trial / text / screen / word columns — the caller's ``schema``'s,
    else auto-detected from the header, composite ids expanded — are read as
    text, so ``01`` and ``1`` stay two readers. Every column is still parsed.
    """
    proposers = {
        "fixations": propose_fixation_schema,
        "raw_gaze": propose_raw_gaze_schema,
    }
    if kind not in proposers:
        raise ValueError(f"kind must be one of {sorted(proposers)}, not {kind!r}")
    names = list(header)
    schema = schema or proposers[kind](pd.DataFrame(columns=names))
    if kind == "fixations":
        schema = fixation_word_mapping(schema, word_schema)
    return ReadPlan(identity=_identity_columns_in(names, schema, ()))


def _identity_columns_in(
    names: Sequence[str], schema: dict[str, Any], verbatim: Sequence[str]
) -> tuple[str, ...]:
    """The schema's identity source columns that this header carries."""
    present = set(names)
    return tuple(
        column
        for column in dict.fromkeys(
            [*_schema_identity_columns(schema), *_IDENTITY_SOURCES]
        )
        if column in present and column not in verbatim and column not in _ORDINALS
    )


def plan_table_read(
    header: Sequence[str],
    schema: dict[str, Any],
    registry: Sequence[tuple[Any, ...]],
    *,
    filter_fields: Iterable[str] | None = None,
    keep_columns: Iterable[str] | None = None,
    text_column: str | None = None,
    identity_columns: Iterable[str] = (),
) -> ReadPlan:
    """Narrow a read to the columns ``normalize`` keeps.

    An EyeLink IA report ships 174 columns and a fixation report 300; the
    mapping plus ``*_OPTIONAL_FIELDS`` claim 27 and 17, and normalization drops
    the rest on the next line. Parsing them anyway is the largest single cost on
    the load path — measured on the full OneStop reports, planning the read
    takes it from ~200 s / 25 GB to ~58 s / 2.2 GB for a byte-identical frame.

    ``header`` is the column names alone (see :func:`read_table_columns`), so
    the plan is made before a single row is parsed. ``filter_fields`` and
    ``keep_columns`` carry the columns the user chose to keep beyond the
    mapping, exactly as :func:`compute_keep_columns` takes them.

    The word-text column — ``text_column`` when the user has mapped one by
    hand, else the schema's own ``text`` — is read verbatim, and the identity
    columns — the schema's, plus any ``identity_columns`` the user picked by
    hand — as text.
    """
    names = list(header)
    present = set(names)
    text = text_column or schema.get("text")
    verbatim = (text,) if isinstance(text, str) and text in present else ()
    identity = tuple(
        column
        for column in dict.fromkeys(
            [*_schema_identity_columns(schema), *identity_columns, *_IDENTITY_SOURCES]
        )
        if column in present and column not in verbatim and column not in _ORDINALS
    )
    if not (set(schema_source_columns(schema)) & present):
        # Nothing is mapped yet — an unmapped upload, or a table this schema
        # does not describe. Dropping columns here would be guessing.
        return ReadPlan(verbatim=verbatim, identity=identity)
    keep = compute_keep_columns(
        schema,
        optional_sources=[row[0] for row in registry if row[0] in present],
        filter_fields=filter_fields,
        keep_columns=set(keep_columns or ()) | set(verbatim),
    )
    numeric = {row[0] for row in registry if row[2] == "numeric"}
    numeric |= {
        column
        for key, column in schema.items()
        if key in NUMERIC_SCHEMA_FIELDS and isinstance(column, str)
    }
    columns = tuple(name for name in names if name in keep)
    return ReadPlan(
        columns=columns,
        na_values={name: [MISSING_MARKER] for name in columns if name in numeric},
        verbatim=verbatim,
        identity=tuple(c for c in identity if c in keep),
    )


#: The fields read as literal identifiers under every mapping.
IDENTITY_SCHEMA_FIELDS = ("participant", "trial", "text_id", "screen_id")
#: The id columns `normalize` consults by name rather than through the schema.
_IDENTITY_SOURCES = ("unique_trial_id", "unique_paragraph_id")
#: ...except an index that is also carried as a number: the trial picker sorts
#: on `TRIAL_INDEX`, and as text 10 would sort before 2.
_ORDINALS = frozenset({"TRIAL_INDEX", "trial_index"})


def _schema_identity_columns(schema: dict[str, Any]) -> list[str]:
    """The source columns a schema's identity fields name (lists expanded)."""
    columns: list[str] = []
    # A separate position makes the Word ID a literal key. Numeric inference
    # can collapse "01" and "1" even if only one file contains both spellings.
    if (word := schema.get("word_id")) and (
        word == WORD_KEY or schema.get("word_order")
    ):
        columns.append(word)
    for key in IDENTITY_SCHEMA_FIELDS:
        value = schema.get(key)
        if value:
            columns += trial_mapping_columns(value)
    return columns


def _unpacked_limit(size: int) -> int:
    """The most bytes a compressed file of ``size`` bytes may unpack to: the
    limits a zip's member is held to."""
    by_ratio = max(ZIP_RATIO_CHECK_MIN_BYTES, int(size * ZIP_MAX_COMPRESSION_RATIO))
    return min(by_ratio, ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES)


def _readable_source(
    source: _TableSource,
    kind: TableName | None,
    text_format: TextFormat,
    *,
    limit: int | None = None,
) -> _TableSource:
    """``source`` as the readers below take it: the ``kind`` table of an R file
    as a Feather file (:mod:`r_files`), a text table written in a way they would
    misread as one they read (:func:`text_files.standard_source`, which rewrites
    about ``limit`` bytes), and any other file as it is."""
    if not is_r_file(str(getattr(source, "name", source))):
        return standard_source(source, text_format, limit=limit)
    return table_source(source, kind, table_kind_of_columns, _unpacked_limit)


def read_table_columns(
    file_like_or_path: _TableSource,
    *,
    kind: TableName | None = None,
    text_format: TextFormat = AUTOMATIC,
) -> list[str]:
    """A table's column names, without parsing its rows.

    The header pass that :func:`plan_table_read` plans from. Delimited text
    and workbooks read zero rows; a text table's ``#`` preamble is skipped
    (`_without_preamble`) and the blank column a trailing delimiter adds is
    left out (`_delimited_columns`). Parquet and Feather V2 expose their schema
    directly; an R file is read whole. ``kind`` picks a mixed zip's members as
    :func:`zip_member_split` does, and the table of an R file that holds several.
    ``text_format`` is how a text table is written, where the file alone does
    not say (:mod:`text_files`).
    """
    if is_r_file(str(getattr(file_like_or_path, "name", file_like_or_path))):
        return table_columns(
            file_like_or_path, kind, table_kind_of_columns, _unpacked_limit
        )
    file_like_or_path = standard_source(
        file_like_or_path, text_format, limit=_HEADER_MAX_BYTES
    )
    name = getattr(file_like_or_path, "name", str(file_like_or_path)).lower()
    _rewind(file_like_or_path)
    try:
        if name.endswith(".zip"):
            return _zipped_table_columns(file_like_or_path, kind=kind)
        if name.endswith((".parquet", ".feather")):
            return _columnar_columns(file_like_or_path, name)
        if name.endswith((".xlsx", ".xls")) and _is_workbook(file_like_or_path):
            return list(
                pd.read_excel(file_like_or_path, nrows=0, engine=EXCEL_ENGINE).columns
            )
        if name.endswith((*TEXT_SUFFIXES, ".xls", ".xlsx")):
            return _delimited_columns(
                _without_preamble(file_like_or_path, name, limit=_HEADER_MAX_BYTES),
                name,
            )
        # Rewound afterwards too (the `finally`): the caller reads the table
        # again, and a buffer left at its end reads as an empty file.
        return list(read_table(file_like_or_path).columns)
    except pd.errors.EmptyDataError as exc:
        raise _empty_file_error(name) from exc
    finally:
        _rewind(file_like_or_path)


def _columnar_columns(file_like_or_path: _TableSource, name: str) -> list[str]:
    """A Parquet or Feather file's column names, from its schema."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    if name.endswith(".parquet"):
        return list(pq.read_schema(file_like_or_path).names)

    try:
        return list(pa.ipc.open_file(file_like_or_path).schema.names)
    except pa.ArrowInvalid:
        # Feather V1 predates Arrow IPC and its zero-column projection
        # returns no names. Let the regular reader validate it.
        from pyarrow import feather

        _rewind(file_like_or_path)
        return list(feather.read_table(file_like_or_path).schema.names)


def _delimited_columns(buf: _TableSource, name: str) -> list[str]:
    """A delimited table's column names, without the blank one a delimiter at
    the end of the header line adds (see `_without_trailing_blank`): judged
    by the header line alone, so the pass reads no rows. A column it leaves
    out is one with no name to map it by."""
    line = _first_line(_peek(buf, _HEADER_MAX_BYTES))[0]
    sep = _delimiter_of(line, name)
    columns = _header(buf, sep)
    if (
        columns
        and line.endswith(sep.encode())
        and isinstance(columns[-1], str)
        and _UNNAMED.fullmatch(columns[-1])
    ):
        columns.pop()
    return columns


def _header(buf: _TableSource, sep: str) -> list[str]:
    """A delimited table's column names, read under the encoding fallback."""
    return list(_read_delimited(buf, sep, None, nrows=0).columns)


class TableReadError(ValueError):
    """A table file the readers refuse, said in the user's terms.

    ``reason`` completes a sentence that starts with the file's name ("is
    empty and has no header row"), ``advice`` is what to do about it, and
    ``detail`` is the reader's own message — kept for whoever wants it, never
    the message itself, since a parser's wording ("Error tokenizing data. C
    error: …") says nothing to the person whose file it is.
    """

    def __init__(
        self, name: str, reason: str, advice: str = "", detail: str = ""
    ) -> None:
        self.name = Path(str(name)).name
        self.reason = reason
        self.advice = advice
        self.detail = detail
        super().__init__(" ".join(p for p in (f"'{self.name}' {reason}.", advice) if p))

    def sentence(self, name: str | None = None) -> str:
        """The message with ``name`` (default: the file's own) in front, as
        the app shows it: ``**name** is empty …. Check ….``"""
        shown = name if name is not None else self.name
        return " ".join(p for p in (f"{shown} {self.reason}.", self.advice) if p)


def _empty_file_error(name: str) -> TableReadError:
    """The error an empty upload raises, in place of pandas' "No columns to
    parse from file"."""
    return TableReadError(
        name,
        "is empty and has no header row",
        "Check that the export finished writing, then upload it again.",
    )


def header_only_error(name: str) -> TableReadError:
    """A table that names its columns and holds no rows: readable, and
    nothing to add."""
    return TableReadError(name, "has a header but no rows", "Upload a file with data.")


#: The C parser's message for a row with more fields than the header.
_EXTRA_FIELDS = re.compile(r"Expected (\d+) fields in line (\d+), saw (\d+)")
#: What a few common non-table files open with, to say what was uploaded.
_FILE_SIGNATURES = (
    (b"\x89PNG", "a PNG image"),
    (b"\xff\xd8\xff", "a JPEG image"),
    (b"GIF8", "a GIF image"),
    (b"%PDF", "a PDF"),
    (b"PK\x03\x04", "a zip archive"),
    (b"\x1f\x8b", "a gzip archive"),
    (b"PAR1", "a Parquet file"),
    (b"ARROW1", "a Feather file"),
)
_TABLE_FORMATS = "CSV, TSV, Excel, Parquet, Feather or R data"


def _not_text_error(name: str, head: bytes) -> TableReadError:
    """A text-named file that holds binary data — an image or an archive
    renamed, or the wrong file picked."""
    what = next(
        (label for magic, label in _FILE_SIGNATURES if head.startswith(magic)), ""
    )
    return TableReadError(
        name,
        "doesn't look like a text table (CSV/TSV)"
        + (f": it looks like {what}" if what else ": it holds binary data"),
        f"Upload the table itself ({_TABLE_FORMATS}).",
    )


def explain_read_error(name: str, exc: BaseException) -> TableReadError:
    """``exc``, raised reading the table file ``name``, as a
    :class:`TableReadError` — itself when it already is one.

    The readers' own messages are written for programmers and end in a period
    of their own; this says which file and what is wrong with it, and keeps
    their wording as :attr:`TableReadError.detail`.
    """
    if isinstance(exc, TableReadError):
        return exc
    if isinstance(exc, pd.errors.EmptyDataError):
        return _empty_file_error(name)
    detail = str(exc).strip()
    explained = _reader_read_error(name, exc, detail)
    if explained is None:
        explained = _format_read_error(name, detail)
    if explained is not None:
        return explained
    if type(exc) in (ValueError, RDataError) and detail:
        # The package's own refusals (an empty zip, a zip over its size
        # limits, an R file without a table) are already written for the user.
        return TableReadError(name, f"couldn't be read: {detail.rstrip('.')}")
    return TableReadError(
        name,
        "couldn't be read",
        f"Check it is a table with one header row ({_TABLE_FORMATS}).",
        detail or type(exc).__name__,
    )


def _reader_read_error(
    name: str, exc: BaseException, detail: str
) -> TableReadError | None:
    """:func:`explain_read_error` of a parser, decoding or zip error; ``None``
    for any other ``exc``."""
    if isinstance(exc, pd.errors.ParserError):
        match = _EXTRA_FIELDS.search(detail)
        if match:
            expected, line, saw = match.groups()
            return TableReadError(
                name,
                f"has a row with more fields than its header: line {line} has "
                f"{saw}, the header {expected}",
                "A delimiter inside a value that isn't quoted does this. Fix "
                "that row, then upload the file again.",
                detail,
            )
        return TableReadError(
            name,
            "doesn't look like a text table (CSV/TSV)",
            f"Check it is a table with one header row ({_TABLE_FORMATS}).",
            detail,
        )
    if isinstance(exc, UnicodeDecodeError):
        return TableReadError(
            name,
            "doesn't look like a text table (CSV/TSV)",
            f"Check it is a table with one header row ({_TABLE_FORMATS}).",
            detail,
        )
    if isinstance(exc, zipfile.BadZipFile):
        return TableReadError(
            name,
            "isn't a zip archive that can be opened",
            "Re-create the zip, then upload it again.",
            detail,
        )
    return None


def _format_read_error(name: str, detail: str) -> TableReadError | None:
    """:func:`explain_read_error` of a file whose suffix names a binary format
    it failed to read as; ``None`` for any other file."""
    lower = str(name).lower()
    for suffixes, kind in (
        ((".parquet",), "a Parquet file"),
        ((".feather",), "a Feather file"),
        ((".xlsx", ".xls"), "an Excel workbook"),
    ):
        if lower.endswith(suffixes):
            return TableReadError(
                name,
                f"isn't {kind} that can be read",
                "Check it was saved in that format and finished writing, then "
                "upload it again.",
                detail,
            )
    return None


#: The `DataFrame.attrs` entry a read puts what it had to skip in — rows with
#: more fields than the header — for the upload box to say. Taken off by the
#: reader of the notes (`pop_read_notes`), like `SOURCE_TOKEN_ATTR`.
READ_NOTES_ATTR = "_sps_read_notes"


def _add_read_note(frame: pd.DataFrame, note: str) -> None:
    """Leave ``note`` on ``frame`` for the upload box to say."""
    notes = frame.attrs.get(READ_NOTES_ATTR) or []
    if note not in notes:
        frame.attrs[READ_NOTES_ATTR] = [*notes, note]


def pop_read_notes(frame: pd.DataFrame) -> list[str]:
    """The notes a read left on ``frame`` (see `READ_NOTES_ATTR`), removed."""
    if not isinstance(frame, pd.DataFrame):
        return []
    return list(frame.attrs.pop(READ_NOTES_ATTR, None) or ())


#: How far into a zip member the header line is looked for.
_HEADER_MAX_BYTES = 1024 * 1024
#: How much of a zip member is read first for its header line: doubled until
#: the line ends, up to `_HEADER_MAX_BYTES`.
_HEADER_FIRST_BYTES = 8 * 1024


class _MemberLayout(NamedTuple):
    """One delimited zip member's header, read off its header line alone."""

    #: The names the parser meets, the blank one a trailing delimiter adds
    #: included.
    columns: list[Any]
    sep: str
    #: The bytes and lines of a ``#`` preamble above the header
    #: (`_preamble_span`), which a read of the member skips first.
    preamble_bytes: int = 0
    preamble_lines: int = 0


def _member_layout(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> _MemberLayout:
    """Column names and delimiter of one delimited zip member, from its
    header line alone (:func:`_member_header_line`).

    A member stream cannot be rewound, so the encoding fallback runs over just
    the header line held in memory — cut at the newline, never mid-character —
    and the delimiter is read off the same line.
    """
    line, skip, lines = _member_header_line(zf, info)
    sep = _delimiter_of(line, info.filename)
    return _MemberLayout(_header(io.BytesIO(line + b"\n"), sep), sep, skip, lines)


def _member_header_line(
    zf: zipfile.ZipFile, info: zipfile.ZipInfo
) -> tuple[bytes, int, int]:
    """The header line of one delimited zip member, decompressed no further
    than that line needs, and the bytes and lines of the ``#`` preamble above
    it (`_preamble_span`), for which up to `_HEADER_MAX_BYTES` are read."""
    skip = lines = 0
    with zf.open(info) as inner:
        head = inner.read(_HEADER_FIRST_BYTES)
        if _opens_with_comment(head):
            head += inner.read(_HEADER_MAX_BYTES - len(head))
            skip, lines = _preamble_span(head, info.filename.lower())
            head = head[skip:]
        line, ended = _first_line(head)
        while not ended and len(head) < _HEADER_MAX_BYTES:
            more = inner.read(min(len(head), _HEADER_MAX_BYTES - len(head)))
            if not more:
                break
            head += more
            line, ended = _first_line(head)
    if not line.strip():
        raise _empty_file_error(info.filename)
    return line, skip, lines


def _opens_with_comment(head: bytes) -> bool:
    """Whether a text table's opening bytes start with ``#``, past a UTF-8
    byte-order mark: the only files that can have a preamble."""
    return head.removeprefix(_UTF8_BOM)[:1] == b"#"


def _named_bytes(data: bytes, name: str) -> io.BytesIO:
    """``data`` as a buffer carrying ``name``, which the readers dispatch on."""
    buf = io.BytesIO(data)
    buf.name = name
    return buf


def _zipped_table_columns(
    file_like_or_path: _TableSource, *, kind: TableName | None = None
) -> list[str]:
    """Column names of a ``.zip``'s members, without decompressing the rows.

    A OneStop report is a single ~4 GB CSV inside its zip, so the fallback of
    reading the table and taking its columns would unpack the whole archive to
    answer a question the first line already does. Members are unioned in order,
    matching how :func:`_read_zipped_table` concatenates them.
    """
    columns: list[str] = []
    with zipfile.ZipFile(file_like_or_path) as zf:
        infos = _zip_table_members(zf)
        if not infos:
            raise ValueError(
                "the zip holds no table file (CSV, TSV, TXT, DAT, Excel, Parquet, "
                "Feather or R data)"
            )
        # The same declared-size guard the full read applies. A
        # cheaper way to learn an archive's columns must not also be a way
        # around its decompression limits.
        _check_zip_limits(infos)
        infos = _zip_split(zf, infos, kind).used_infos
        for info in infos:
            name = info.filename.lower()
            if not name.endswith((*TEXT_SUFFIXES, *R_SUFFIXES)):
                # Columnar/workbook members seek, so there is no header-only
                # read: defer to `_read_zipped_table`, which reads every member
                # under a running byte budget (declared sizes are forgeable, so
                # the check above is not sufficient on its own).
                return list(_read_zipped_table(file_like_or_path, kind=kind).columns)
            names = _zip_member_columns(zf, info, kind)
            columns.extend(c for c in names if c not in columns)
    return columns


def _rewind(file_like_or_path: object) -> None:
    """Seek an uploaded buffer back to the start, so it can be read again."""
    seek = getattr(file_like_or_path, "seek", None)
    if callable(seek):
        seek(0)


def read_mapped_table(
    file_like_or_path: _TableSource,
    *,
    kind: TableName,
    declared: dict[str, Any] | None = None,
    filter_fields: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Read one words or fixations table, parsing only the columns it needs.

    The header-then-plan-then-read pass in one call — what a loader that already
    knows which table it is reading wants. ``declared`` is a publisher's
    own mapping, used in place of auto-detection; ``filter_fields`` are extra
    source columns to keep for trial filtering.

    The frame comes back *pre-normalization*, exactly as a plain
    :func:`read_table` would return it, minus the columns nothing claims.
    """
    proposers = {
        "words": (propose_word_schema, WORD_OPTIONAL_FIELDS),
        "fixations": (propose_fixation_schema, FIX_OPTIONAL_FIELDS),
    }
    if kind not in proposers:
        raise ValueError(f"kind must be one of {sorted(proposers)}, not {kind!r}")
    propose, registry = proposers[kind]
    header = read_table_columns(file_like_or_path)
    schema = dict(declared) if declared else propose(pd.DataFrame(columns=header))
    plan = plan_table_read(header, schema, registry, filter_fields=filter_fields)
    return read_table(file_like_or_path, plan=plan)


def source_labels(paths: Sequence[str]) -> list[str]:
    """The ``source_file`` label for each path — its stem, unless that stem
    is shared with another path.

    ``reader-a/fixations.csv`` and ``reader-b/fixations.csv`` both have the
    stem ``fixations``, and a label is mapped as participant or trial identity,
    so two readers would silently become one. A shared stem is qualified by
    the fewest trailing folders that tell it apart from the paths it clashes
    with (``reader-a/fixations``) — only folders that *differ*, so the shared
    part of an absolute path (``/Users/<name>/…``) never enters a label. Paths
    in the same folder then keep their extension (``fix.csv`` / ``fix.tsv``),
    and paths that are the same get a ``#n`` occurrence number. Backslashes
    count as folder separators, so a zip made on Windows labels as one made
    elsewhere.

    A browser upload carries no folders, so two same-named uploads read
    ``fixations#1`` / ``fixations#2`` in the app where the same files read from
    disk (API, CLI) get their folders. :func:`source_file_name` recovers the
    file name from any of these forms.
    """
    split = []
    for path in paths:
        parts = [
            p for p in str(path).replace("\\", "/").split("/") if p not in ("", ".")
        ]
        parts = parts or [str(path)]
        split.append((tuple(parts[:-1]), parts[-1]))
    stems = [Path(name).stem for _, name in split]

    def shared_tail(a: tuple[Any, ...], b: tuple[Any, ...]) -> int:
        n = 0
        while n < min(len(a), len(b)) and a[-1 - n] == b[-1 - n]:
            n += 1
        return n

    labels = list(stems)
    for i, (folders, name) in enumerate(split):
        clashes = [j for j, stem in enumerate(stems) if j != i and stem == stems[i]]
        if not clashes:
            continue
        others = [split[j][0] for j in clashes if split[j][0] != folders]
        depth = min(
            len(folders), max((shared_tail(folders, o) + 1 for o in others), default=0)
        )
        same_folder = any(split[j][0] == folders for j in clashes)
        tail = Path(name).name if same_folder else stems[i]
        if same_folder and any(split[j] == split[i] for j in clashes):
            tail = stems[i]
        labels[i] = "/".join([*folders[len(folders) - depth :], tail])
    seen: dict[str, int] = {}
    counts: dict[str, int] = {}
    for label in labels:
        counts[label] = counts.get(label, 0) + 1
    for i, label in enumerate(labels):
        if counts[label] > 1:
            seen[label] = seen.get(label, 0) + 1
            labels[i] = f"{label}#{seen[label]}"
    return labels


def source_file_name(label: str) -> str:
    """The file stem inside a :func:`source_labels` label — without the folders
    that qualify it, its ``#n`` occurrence number or a kept extension — for
    code that parses identity out of a file's name (MultiplEYE uploads)."""
    name = re.sub(r"#\d+$", "", str(label).rsplit("/", 1)[-1])
    stem = Path(name).stem
    return stem if Path(name).suffix.lower().lstrip(".") in UPLOAD_FILE_TYPES else name


#: The `DataFrame.attrs` entry of a read that made one table of several in an R
#: file, whose rows name theirs in ``source_file``.
_STACKED_ATTR = "_sps_stacked"


def _tag_and_concat(
    frames: list[pd.DataFrame],
    labels: list[str],
    source_column: str | None,
    *,
    always_tag: bool = False,
    names: list[str] | None = None,
) -> pd.DataFrame:
    """Concatenate frames into one, tagging each with its source label in
    ``source_column`` (unless that frame already carries the column, or
    ``source_column`` is None) so rows stay traceable to their origin.

    By default only multi-frame reads are tagged (a lone frame needs no origin
    marker). ``always_tag=True`` tags a single frame too — used by
    :func:`read_tables` so a one-file upload still exposes its filename (as
    ``source_file``), which the upload wizard can map as the trial / participant
    id when no column carries it. Columns are aligned by name; fields absent
    from a frame become NaN for its rows."""
    if source_column and (always_tag or len(frames) > 1):
        for df, label in zip(frames, labels):
            if source_column not in df.columns:
                df[source_column] = label
            elif df.attrs.pop(_STACKED_ATTR, False) and len(frames) > 1:
                # Two files can both hold a table of this name.
                df[source_column] = f"{label}/" + df[source_column].astype(str)
    # Store per-file record counts once, without adding a column to every raw
    # words/sample table. Nested archives already know their member names.
    spans = []
    for frame, label, name in zip(frames, labels, names or labels):
        nested = frame.attrs.get(fixation_source.FILE_SPANS)
        if nested:
            spans.extend(nested)
        else:
            actual = Path(str(name).replace("\\", "/")).name
            stem = Path(actual).stem
            prefix, _, tail = str(label).rpartition(stem)
            filename = prefix + (
                stem + tail if tail.startswith(Path(actual).suffix) else actual + tail
            )
            spans.append(
                (filename if not filename.startswith("<") else None, len(frame))
            )
    if len(frames) == 1:
        frames[0].attrs[fixation_source.FILE_SPANS] = tuple(spans)
        return frames[0]
    # Each part's read notes, named by the file they are about (``names``,
    # where ``labels`` are the shortened source labels).
    notes = [
        type(note)(f"{Path(str(name)).name}: {note}")
        for df, name in zip(frames, names or labels)
        for note in pop_read_notes(df)
    ]
    # A file holding no rows reads every column as text, and concat would
    # widen the other files' columns to match: only files with rows give
    # the types, and every file's columns are kept.
    with_rows = [df for df in frames if len(df)] or frames
    out = pd.concat(with_rows, ignore_index=True, sort=False)
    if len(with_rows) < len(frames):
        out = out.reindex(
            columns=list(dict.fromkeys(c for df in frames for c in df.columns))
        )
    out.attrs[fixation_source.FILE_SPANS] = tuple(spans)
    if notes:
        out.attrs[READ_NOTES_ATTR] = notes
    return out


# Bound zip decompression. Reading every member with no ceiling lets a small
# archive of highly compressible CSV expand to many gigabytes and OOM-kill the
# process — on the ~1 GB hosted demo that takes every concurrent visitor's
# session with it. The limits are deliberately generous: real eye-tracking
# exports are large (the OneStop reports are hundreds of MB to a few GB of CSV
# per zipped table), so the absolute caps only catch the honestly-enormous
# case, and the *ratio* is what actually distinguishes a zip bomb from a big
# corpus.
#
# All three are tunable, and the absolute caps default high (32/64 GB): a full
# OneStop fixation report is a single ~8 GB CSV inside its zip, which a tight
# per-member cap would refuse outright on a workstation with the memory to read
# it. The caps are a memory guard, not a security boundary — the ratio check is
# what discriminates a bomb — so the defaults suit the machine that actually
# holds a corpus, and a memory-capped deployment tightens them with the env vars
# below (read once, at import).
ZIP_MAX_MEMBER_ENV = "SCANPATH_ZIP_MAX_MEMBER_GB"
ZIP_MAX_TOTAL_ENV = "SCANPATH_ZIP_MAX_TOTAL_GB"
ZIP_MAX_RATIO_ENV = "SCANPATH_ZIP_MAX_RATIO"


def _zip_limit_from_env(var: str, default: float) -> float:
    """Read a zip limit from the environment, falling back to ``default``.

    The value is returned in whatever unit the caller works in (the two size
    vars are read as gigabytes and scaled here; the ratio is unitless). An
    unset, unparseable or non-positive value keeps the default rather than
    failing the import — a typo in a deployment's env should not stop the app
    from reading data."""
    raw = os.environ.get(var, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES = int(
    _zip_limit_from_env(ZIP_MAX_MEMBER_ENV, 32.0) * 1024**3
)  # any single member
ZIP_MAX_TOTAL_UNCOMPRESSED_BYTES = int(
    _zip_limit_from_env(ZIP_MAX_TOTAL_ENV, 64.0) * 1024**3
)  # across the whole archive
ZIP_MAX_COMPRESSION_RATIO = _zip_limit_from_env(
    ZIP_MAX_RATIO_ENV, 200.0
)  # uncompressed / compressed
# Below this the ratio is not checked at all: a small but very repetitive table
# can legitimately compress 1000×, and expanding it costs nothing.
ZIP_RATIO_CHECK_MIN_BYTES = 256 * 1024 * 1024


def _format_bytes(n: float) -> str:
    """Human-readable byte size for a user-facing error message."""
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"


def _check_zip_limits(infos: list[zipfile.ZipInfo]) -> None:
    """Reject an archive that would decompress past the ``ZIP_MAX_*`` limits.

    Checks the *declared* sizes (``ZipInfo.file_size``) before a single member is
    opened, so an oversized archive fails fast instead of being discovered by
    exhausting RAM. Declared sizes can be forged, so :func:`_read_zipped_table`
    additionally reads each member under a hard byte budget.
    """
    total = sum(int(i.file_size) for i in infos)
    compressed = sum(int(i.compress_size) for i in infos)
    for info in infos:
        if int(info.file_size) > ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES:
            raise ValueError(
                f"{info.filename!r} in the zip unpacks to "
                f"{_format_bytes(info.file_size)}, over the "
                f"{_format_bytes(ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES)} per-file "
                "limit. Split it into smaller files, for example one per "
                f"participant. If you run the app yourself, set {ZIP_MAX_MEMBER_ENV} "
                "(in GB) to raise the limit."
            )
    if total > ZIP_MAX_TOTAL_UNCOMPRESSED_BYTES:
        raise ValueError(
            f"the zip unpacks to {_format_bytes(total)}, over the "
            f"{_format_bytes(ZIP_MAX_TOTAL_UNCOMPRESSED_BYTES)} limit. Split it "
            "into smaller uploads. If you run the app yourself, set "
            f"{ZIP_MAX_TOTAL_ENV} (in GB) to raise the limit."
        )
    if total >= ZIP_RATIO_CHECK_MIN_BYTES:
        ratio = total / max(compressed, 1)
        if ratio > ZIP_MAX_COMPRESSION_RATIO:
            raise ValueError(
                f"the zip archive expands {ratio:.0f}× (to "
                f"{_format_bytes(total)}), above the "
                f"{ZIP_MAX_COMPRESSION_RATIO:.0f}× limit, which is unusual for a "
                "data export. If the zip is genuine, unzip it and load the tables "
                "directly."
            )


#: Formats whose reader seeks or takes the file whole (columnar footers,
#: zip-container workbooks, R data), so their member can't be streamed and is read into memory whole.
_SEEKABLE_ONLY_SUFFIXES = (".parquet", ".feather", ".xlsx", ".xls", *R_SUFFIXES)
#: What a zip member must be called to be read as a table.
_TABLE_MEMBER_SUFFIXES = (*TEXT_SUFFIXES, *_SEEKABLE_ONLY_SUFFIXES)


def _zip_table_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """A zip's table files, in archive order.

    Folders and macOS/dotfile cruft (``__MACOSX``, ``.DS_Store``) are skipped,
    and so is anything that is no table at all: a ``README.md`` shipped beside
    the data would be read as one more table, its first line taken for a
    header, and the whole upload would fail to parse.
    """
    return [
        info
        for info in zf.infolist()
        if not info.is_dir()
        and not Path(info.filename).name.startswith((".", "__"))
        and info.filename.lower().endswith(_TABLE_MEMBER_SUFFIXES)
    ]


@contextlib.contextmanager
def _naming_member(name: str) -> Generator[None, None, None]:
    """Say which R file of a zip can't be read."""
    try:
        yield
    except RDataError as exc:
        raise RDataError(f"{Path(name).name} in it: {exc}") from exc


def zip_table_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """A zip's table files, refused when they would unpack past the limits."""
    infos = _zip_table_members(zf)
    _check_zip_limits(infos)
    return infos


def read_zip_text(
    zf: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int | None, *, unpacked: int = 0
) -> bytes:
    """A zip member's bytes, the first ``limit`` of them when given, unpacked
    no further than the per-file budget, nor, after the ``unpacked`` bytes of
    the members before it, than the archive's."""
    remaining = ZIP_MAX_TOTAL_UNCOMPRESSED_BYTES - unpacked
    budget = min(remaining, ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES)
    label = "per-file limit" if budget < remaining else "archive decompression limit"
    with zf.open(info) as inner:
        stream = _BudgetedZipMember(inner, budget, info.filename, limit_label=label)
        return io.BufferedReader(stream).read(-1 if limit is None else limit)


class _BudgetedZipMember(io.RawIOBase):
    """One zip member, readable only up to ``budget`` bytes.

    A zip's central directory is attacker-controlled, so the declared sizes
    :func:`_check_zip_limits` reads can be forged; this counts the bytes that
    actually arrive and raises as soon as they pass the budget. Streaming them
    (rather than ``read()``-ing the member into one big ``bytes`` first) also
    keeps an honestly enormous CSV — a full OneStop fixation report is ~8 GB
    inside its zip — from needing a second full-size copy of itself in memory
    before pandas sees a byte of it.
    """

    def __init__(
        self,
        inner: _TableSource,
        budget: int,
        name: str,
        *,
        limit_label: str = "archive decompression limit",
    ) -> None:
        self._inner = inner
        self._budget = int(budget)
        self._name = name
        self._limit_label = limit_label
        self.consumed = 0

    @property
    def name(self) -> str:
        """The member's name, which a message about its rows gives."""
        return self._name

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: WriteableBuffer) -> int:
        read = cast("int", self._inner.readinto(buffer))
        if not read:
            return 0
        self.consumed += read
        if self.consumed > self._budget:
            raise ValueError(
                f"{self._name!r} in the zip is larger than the archive says "
                f"(over the {_format_bytes(self._budget)} {self._limit_label}), "
                "so it was not read. Re-create the zip and upload it again."
            )
        return read


@contextlib.contextmanager
def _open_member(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    budget: int,
    limit_label: str,
    *,
    skip: int = 0,
    preamble_lines: int = 0,
) -> Generator[_TextReader, None, None]:
    """A fresh read of one zip member, under its byte budget, past its first
    ``skip`` bytes: a ``#`` preamble of ``preamble_lines`` lines."""
    with zf.open(info) as inner:
        reader = _TextReader(
            _BudgetedZipMember(inner, budget, info.filename, limit_label=limit_label),
            preamble_lines,
        )
        reader.read(skip)
        yield reader


#: What each table kind's members are called in the mixed-zip message.
_ZIP_KIND_NOUNS = {
    "fixations": ("fixation report", "fixation reports"),
    "words": ("interest-area report", "interest-area reports"),
}
#: The wizard row each kind belongs in, as the message names it.
_ZIP_KIND_ROWS = {"fixations": "Fixations", "words": "Words table"}


def table_kind_of_columns(columns: Iterable[str]) -> str | None:
    """Whether a header looks like a fixation table or a word (interest-area)
    table — ``"fixations"``, ``"words"`` or ``None`` when it is neither or both.

    Reuses the mapping's own detection: a fixation table has a duration column
    — or, without durations (a predicted scanpath), a fixation number — and no
    word box; a word table has a word box and no fixation duration. An EyeLink
    Fixation Report and Interest Area Report land on opposite sides. A column
    named ``dur`` says nothing here: word tables hold one too.
    """
    frame = pd.DataFrame(columns=list(dict.fromkeys(map(str, columns))))
    has_box = _WORD_BOX.met_by(propose_word_schema(frame))
    proposed = propose_fixation_schema(frame)
    duration = str(proposed.get("duration") or "")
    has_duration = duration.strip().lower() not in ("", "dur")
    if (has_duration or proposed.get("fixation_id")) and not has_box:
        return "fixations"
    if has_box and not has_duration:
        return "words"
    return None


@dataclass(frozen=True)
class ZipMemberSplit:
    """Which members of a zip one table reads.

    A ZIP of per-participant folders commonly holds both EyeLink reports. Its
    members are grouped by column set, each set classified by
    :func:`table_kind_of_columns`; when the archive holds both kinds, the table
    being read keeps the members of its own kind and the rest are *left out* —
    never concatenated into one frame, which would put a "fixation" at every
    word.
    """

    used: tuple[str, ...]
    left_out: tuple[str, ...] = ()
    kind: str | None = None
    left_out_kind: str | None = None
    used_infos: tuple[Any, ...] = ()

    @property
    def mixed(self) -> bool:
        return bool(self.left_out)

    def message(self) -> str:
        """The one-line note the upload row shows ("" when nothing was left out)."""
        if not self.left_out or self.kind not in _ZIP_KIND_NOUNS:
            return ""
        n_used, n_out = len(self.used), len(self.left_out)
        noun = _ZIP_KIND_NOUNS[self.kind][n_used != 1]
        if self.left_out_kind in _ZIP_KIND_NOUNS:
            other = _ZIP_KIND_NOUNS[self.left_out_kind][n_out != 1]
            row = _ZIP_KIND_ROWS[self.left_out_kind]
            tail = f". Add the ZIP to the {row} row too."
        else:
            other, tail = ("other file" if n_out == 1 else "other files"), "."
        verb = "was" if n_out == 1 else "were"
        return (
            f"Using the {n_used} {noun} in this ZIP; {n_out} {other} {verb} "
            f"left out{tail}"
        )


def _zip_member_columns(
    zf: zipfile.ZipFile, info: zipfile.ZipInfo, kind: TableName | None = None
) -> list[str]:
    """One member's column names — the header line for delimited text, else
    the member read (under the per-file budget) and its schema taken."""
    name = info.filename.lower()
    if name.endswith(TEXT_SUFFIXES):
        line = _member_header_line(zf, info)[0]
        return _delimited_columns(_named_bytes(line + b"\n", name), name)
    with zf.open(info) as inner:
        stream = _BudgetedZipMember(
            inner, ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES, info.filename
        )
        buf = io.BytesIO(stream.read())
    buf.name = info.filename
    with _naming_member(info.filename):
        return read_table_columns(buf, kind=kind)


def _zip_split(
    zf: zipfile.ZipFile, infos: list[zipfile.ZipInfo], kind: TableName | None
) -> ZipMemberSplit:
    """Split ``infos`` into the members ``kind`` reads and those it leaves out."""
    kept = _without_unused_r_members(zf, infos, kind)
    split = _split_by_kind(zf, kept, kind)
    if len(kept) == len(infos):
        return split
    dropped = {i.filename for i in infos} - {i.filename for i in kept}
    left_out = {*split.left_out, *dropped}
    return replace(
        split,
        left_out=tuple(i.filename for i in infos if i.filename in left_out),
        left_out_kind=None,
    )


def _without_unused_r_members(
    zf: zipfile.ZipFile, infos: list[zipfile.ZipInfo], kind: TableName | None
) -> list[zipfile.ZipInfo]:
    """``infos`` without the R files, or without the rest.

    An R file beside other tables commonly holds an analysis of them or a second
    copy, so it is read only when none of them is a ``kind`` table and it holds
    one: a README or a codebook can be the only other file."""
    r_files = [i for i in infos if is_r_file(i.filename)]
    if not r_files:
        return infos
    others = [i for i in infos if not is_r_file(i.filename)]
    if kind in _ZIP_KIND_NOUNS:
        for info in others:
            if table_kind_of_columns(_zip_member_columns(zf, info)) == kind:
                return others
        if fitting := [i for i in r_files if kind in _r_member_kinds(zf, i)]:
            return fitting
    return others or r_files


def _r_member_kinds(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> set[str | None]:
    """The kinds of the tables a zip's R file holds; none for one that can't be
    read, which is an error only if it is needed."""
    buf = _named_bytes(read_zip_text(zf, info, None), info.filename)
    try:
        return table_kinds(buf, table_kind_of_columns, _unpacked_limit)
    except RDataError:
        return set()


def _split_by_kind(
    zf: zipfile.ZipFile, infos: list[zipfile.ZipInfo], kind: TableName | None
) -> ZipMemberSplit:
    """:func:`_zip_split` by each member's columns."""
    every = ZipMemberSplit(
        used=tuple(i.filename for i in infos), kind=kind, used_infos=tuple(infos)
    )
    if kind not in _ZIP_KIND_NOUNS or len(infos) < 2:
        return every
    by_columns: dict[tuple[Any, ...], str | None] = {}
    kinds = []
    for info in infos:
        columns = tuple(_zip_member_columns(zf, info, kind))
        if columns not in by_columns:
            by_columns[columns] = table_kind_of_columns(columns)
        kinds.append(by_columns[columns])
    present = {k for k in kinds if k}
    if len(present) < 2 or kind not in present:
        return every
    used = [i for i, k in zip(infos, kinds) if k == kind]
    out_kinds = {k for k in kinds if k != kind}
    return ZipMemberSplit(
        used=tuple(i.filename for i in used),
        left_out=tuple(i.filename for i, k in zip(infos, kinds) if k != kind),
        kind=kind,
        left_out_kind=out_kinds.pop() if len(out_kinds) == 1 else None,
        used_infos=tuple(used),
    )


def zip_member_split(
    file_like_or_path: _TableSource,
    kind: TableName | None,
    *,
    text_format: TextFormat = AUTOMATIC,
) -> ZipMemberSplit:
    """Which members of a ``.zip`` the ``kind`` table reads, and which it
    leaves out — what the upload row reports. A non-zip, or a zip
    holding one kind of table, uses everything."""
    name = getattr(file_like_or_path, "name", str(file_like_or_path))
    if not name.lower().endswith(".zip"):
        return ZipMemberSplit(used=(name,), kind=kind)
    file_like_or_path = standard_source(
        file_like_or_path, text_format, limit=_HEADER_MAX_BYTES
    )
    _rewind(file_like_or_path)
    try:
        with zipfile.ZipFile(file_like_or_path) as zf:
            infos = _zip_table_members(zf)
            _check_zip_limits(infos)
            return _zip_split(zf, infos, kind)
    finally:
        _rewind(file_like_or_path)


#: Rows :func:`read_table_sample` parses, and the bytes it reads of a zip member.
_SAMPLE_ROWS = 2000
_SAMPLE_BYTES = 4 * 1024 * 1024


def read_table_sample(
    file_like_or_path: _TableSource,
    *,
    kind: TableName | None = None,
    nrows: int = _SAMPLE_ROWS,
    text_format: TextFormat = AUTOMATIC,
) -> pd.DataFrame:
    """The first rows of a delimited table, every column parsed.

    What the wizard judges an unmapped column's values by, when its planned
    read left that column out. Delimited text only — a plain file or
    a zip's first member of ``kind`` (:func:`zip_member_split`); anything else,
    or a file that will not parse, gives an empty frame, which the caller reads
    as "no evidence".
    """
    name = getattr(file_like_or_path, "name", str(file_like_or_path)).lower()
    delimited = TEXT_SUFFIXES
    file_like_or_path = standard_source(
        file_like_or_path, text_format, limit=_SAMPLE_BYTES
    )
    _rewind(file_like_or_path)
    try:
        if name.endswith(delimited):
            source = _without_preamble(file_like_or_path, name, limit=_SAMPLE_BYTES)
            sep = _sniff_delimiter(source, name)
            return _read_delimited(source, sep, None, nrows=nrows)
        if not name.endswith(".zip"):
            return pd.DataFrame()
        with zipfile.ZipFile(file_like_or_path) as zf:
            infos = _zip_table_members(zf)
            _check_zip_limits(infos)
            used = _zip_split(zf, infos, kind).used_infos
            info = next(
                (i for i in used if i.filename.lower().endswith(delimited)), None
            )
            if info is None:
                return pd.DataFrame()
            layout = _member_layout(zf, info)
            with zf.open(info) as inner:
                inner.read(layout.preamble_bytes)
                head = inner.read(_SAMPLE_BYTES)
        # Cut at the last whole line: the read stops mid-row.
        if len(head) == _SAMPLE_BYTES and b"\n" in head:
            head = head[: head.rindex(b"\n") + 1]
        return _read_delimited(io.BytesIO(head), layout.sep, None, nrows=nrows)
    except Exception:  # no evidence, not an error: the real read reports it
        return pd.DataFrame()
    finally:
        _rewind(file_like_or_path)


def looks_like_condition(values: pd.Series) -> bool:
    """Whether a column reads as a condition or an item id — a few repeated
    values, such as ``Adv`` / ``Ele`` or ``2_1`` … ``2_12``.

    Between 2 and 50 distinct values, each used at least twice on average; a
    fractional number is a measurement, never a condition."""
    filled = values.dropna()
    if filled.empty:
        return False
    if pd.api.types.is_float_dtype(filled) and not (filled % 1 == 0).all():
        return False
    distinct = filled.nunique()
    return 2 <= distinct <= 50 and distinct * 2 <= len(filled)


def _read_zipped_table(
    file_like_or_path: _TableSource,
    *,
    plan: ReadPlan | None = None,
    kind: TableName | None = None,
    nrows: int | None = None,
) -> pd.DataFrame:
    """Read table(s) from a ``.zip`` archive (e.g. ``data.csv.zip``).

    Each member is dispatched on its own extension, so a zip may wrap any
    supported format. A multi-member archive is concatenated just like a
    multi-file upload — every member's rows tagged with its stem in
    ``source_file`` (qualified by its folders when two members share a stem,
    :func:`source_labels`). With ``kind``, an archive that mixes fixation and
    interest-area reports keeps only the members that fit it
    (:func:`zip_member_split`). With ``nrows``, members are read until the
    rows read reach it, each labelled as in a read of them all. pandas infers
    compression only from string paths, not from uploaded file-like objects,
    so we open the archive ourselves. Raises ``ValueError`` if the archive
    holds no data file (macOS ``__MACOSX``/dotfile cruft is ignored), or if
    it would decompress past the size limits (``ZIP_MAX_*``) — both the
    declared sizes and the bytes actually read are bounded, so a forged
    header can't slip past."""
    with zipfile.ZipFile(file_like_or_path) as zf:
        infos = _zip_table_members(zf)
        if not infos:
            raise ValueError(
                "the zip holds no table file (CSV, TSV, TXT, DAT, Excel, Parquet, "
                "Feather or R data)"
            )
        _check_zip_limits(infos)
        infos = _zip_split(zf, infos, kind).used_infos
        remaining = ZIP_MAX_TOTAL_UNCOMPRESSED_BYTES
        frames, names = [], []
        for info in infos:
            if nrows is not None and frames and sum(map(len, frames)) >= nrows:
                break
            member = info.filename
            name = member.lower()
            member_budget = min(remaining, ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES)
            limit_label = (
                "per-file limit"
                if ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES <= remaining
                else "archive decompression limit"
            )
            with zf.open(info) as inner:
                stream = _BudgetedZipMember(
                    inner,
                    member_budget,
                    member,
                    limit_label=limit_label,
                )
                if name.endswith(_SEEKABLE_ONLY_SUFFIXES):
                    # Columnar/workbook readers seek, so these still land in
                    # memory whole — bounded by the same budget.
                    # The header pass dispatches on the name, and an unnamed
                    # buffer would read its binary member as CSV.
                    buf = _named_bytes(stream.read(), member)
                    member_plan = plan
                    with _naming_member(member):
                        if plan is not None and plan.columns:
                            member_plan = plan.narrowed_to(
                                read_table_columns(buf, kind=kind)
                            )
                            buf.seek(0)
                        frames.append(
                            read_table(buf, plan=member_plan, kind=kind, nrows=nrows)
                        )
                else:
                    # One archive can hold members with different
                    # columns, and the plan is built from their union — narrow
                    # it to this member's own header or `usecols` rejects it.
                    header, sep, skip, lines = _member_layout(zf, info)
                    member_plan = plan
                    if plan is not None and plan.columns:
                        member_plan = plan.narrowed_to(header)
                    # Past a `#` preamble, still streamed; line numbers a
                    # read reports count from the top of the member.
                    text = _TextReader(stream, lines)
                    text.read(skip)
                    try:
                        frames.append(
                            _read_by_extension(
                                text,
                                name,
                                member_plan,
                                sep=sep,
                                file_columns=header,
                                # A member stream cannot rewind: a record
                                # scan and a second read each open it again.
                                reopen=functools.partial(
                                    _open_member,
                                    zf,
                                    info,
                                    member_budget,
                                    limit_label,
                                    skip=skip,
                                    preamble_lines=lines,
                                ),
                                nrows=nrows,
                            )
                        )
                    except UnicodeDecodeError:
                        # Not UTF-8, and a member stream cannot be
                        # rewound for the encoding fallback — read it again
                        # into memory, under the same budget, where it can.
                        with zf.open(info) as again:
                            stream = _BudgetedZipMember(
                                again, member_budget, member, limit_label=limit_label
                            )
                            text = io.BufferedReader(stream)
                            text.read(skip)
                            buf = _AfterPreamble(text.read(), member, lines)
                        frames.append(
                            _read_by_extension(
                                buf,
                                name,
                                member_plan,
                                sep=sep,
                                file_columns=header,
                                nrows=nrows,
                            )
                        )
            remaining -= stream.consumed
            names.append(member)
    return _tag_and_concat(
        frames,
        source_labels([info.filename for info in infos]),
        SOURCE_FILE_COLUMN,
        always_tag=len(infos) > 1,
        names=names,
    )


# Guard the memory-constrained hosted demo against a too-large upload.
# The bytes upload fine; the OOM comes later, when pandas holds several copies of
# the table through parse + normalization: a fixation report takes roughly ten
# times its unzipped size at the peak. On Streamlit Community Cloud (2.7 GB for
# every visitor together) that kills the process with no traceback, and the app
# does not come back by itself. Above this size — unzipped, since that
# is what gets read — the wizard warns and asks for an explicit opt-in before
# parsing. A deployment's own upload limit is the hard stop
# (`check_upload_total`).
UPLOAD_SIZE_WARN_BYTES = 25 * 1024 * 1024


def unpacked_bytes(upload: object) -> int:
    """How many bytes of table a Streamlit upload holds: its own ``.size``, or
    for a ``.zip`` what its table files unpack to.

    Reads only the archive's directory, whose sizes bound what ``zipfile`` will
    unpack from a member. A zip that can't be opened counts as its own size;
    reading it says what is wrong with it."""
    size = int(getattr(upload, "size", 0) or 0)
    if not str(getattr(upload, "name", "")).lower().endswith(".zip"):
        return size
    source = cast("IO[bytes]", upload)
    position = source.tell()
    try:
        with zipfile.ZipFile(source) as zf:
            return max(size, sum(i.file_size for i in _zip_table_members(zf)))
    except Exception:  # any archive `zipfile` can't open; the read says why
        return size
    finally:
        source.seek(position)


def uploaded_files_total_bytes(uploaded: object) -> int:
    """Total unzipped size of a Streamlit upload — one ``UploadedFile`` or a list.

    ``None`` / empty → 0, so an absent upload is trivially under any threshold."""
    if not uploaded:
        return 0
    files = uploaded if isinstance(uploaded, (list, tuple)) else [uploaded]
    return sum(unpacked_bytes(f) for f in files)


def check_upload_total(files: Sequence[object], *, held: int = 0) -> None:
    """Refuse ``files`` that don't fit, unzipped, in the deployment's upload
    limit (`constants.upload_limit_mb`) beside the ``held`` bytes of the
    dataset's other files.

    The browser holds each file to that limit as sent, so without this several
    files, or one small zip, carry in many times over it. Some browsers count a
    megabyte as 1024² bytes, so that is the size here: a file the upload box
    accepted on its own is never refused."""
    limit = upload_limit_mb()
    size = held + sum(map(unpacked_bytes, files))
    if limit is None or size <= limit * 1024**2:
        return
    total = math.ceil(size / BYTES_PER_MB)
    alone = len(files) == 1 and not held
    raise TableReadError(
        ", ".join(str(getattr(f, "name", "the file")) for f in files),
        (
            f"unzips to {total} MB"
            if alone
            else f"can't be added: this dataset's files would come to {total} MB "
            "unzipped"
        )
        + f", over this server's limit of {limit} MB for a dataset",
        "Upload a subset, such as a few participants, or use the desktop "
        "app or `pip install scanpath-studio` for all of it.",
    )


def upload_exceeds_limit(
    uploaded: object, threshold_bytes: int = UPLOAD_SIZE_WARN_BYTES
) -> bool:
    """Whether a Streamlit upload's total size is over the guard threshold."""
    return uploaded_files_total_bytes(uploaded) > threshold_bytes


def read_table(
    file_like_or_path: _TableSource,
    *,
    plan: ReadPlan | None = None,
    kind: TableName | None = None,
    nrows: int | None = None,
    text_format: TextFormat = AUTOMATIC,
) -> pd.DataFrame:
    """Read a tabular file by extension: csv, tsv, parquet, feather, an R data
    file (rda, RData, rds), or a ``.zip`` wrapping one or more of those (e.g. ``data.csv.zip``). A
    multi-member zip is concatenated like a multi-file upload.

    ``plan`` is a :class:`ReadPlan` from :func:`plan_table_read`,
    narrowing the read to the columns normalization keeps. ``kind``
    (``"words"`` / ``"fixations"``) is the table being read: a zip that mixes
    the two keeps only the members that fit it (:func:`zip_member_split`), and
    of an R file's data frames the one that fits is read (:mod:`r_files`).
    ``nrows`` stops the read after that many records: a zip's members are read
    until their rows reach it, and a Parquet or Feather file reads the row
    groups or record batches that hold them (a version-1 Feather file, which
    has none, is read whole). ``text_format`` is how a text table is written,
    where the file alone does not say (:mod:`text_files`)."""
    few = nrows is not None and nrows <= _SAMPLE_ROWS
    source = _readable_source(
        file_like_or_path, kind, text_format, limit=_SAMPLE_BYTES if few else None
    )
    name = getattr(source, "name", str(source)).lower()
    stacked = isinstance(source, TableFile) and source.stacked
    if stacked and plan is not None and plan.columns:
        columns = dict.fromkeys((*plan.columns, SOURCE_FILE_COLUMN))
        plan = replace(plan, columns=tuple(columns))
    try:
        if name.endswith(".zip"):
            frame = _read_zipped_table(source, plan=plan, kind=kind, nrows=nrows)
        else:
            frame = _read_by_extension(source, name, plan, nrows=nrows)
    except pd.errors.EmptyDataError as exc:
        raise _empty_file_error(name) from exc
    for note in getattr(source, "read_notes", ()):
        _add_read_note(frame, note)
    if stacked:
        frame.attrs[_STACKED_ATTR] = True
    return frame


def expand_table_inputs(inputs: TablesInput) -> list[Any]:
    """Flatten a path / glob pattern / file-like / list-of-those into a list.

    Glob patterns are expanded in sorted order so multi-file datasets (one
    file per participant or per stimulus) can be referenced with a single
    pattern like ``scanpaths/*.tsv``. Raises ``FileNotFoundError`` for a
    pattern that matches nothing — silently loading zero files would read as
    success."""
    if not isinstance(inputs, (list, tuple)):
        inputs = [inputs]
    expanded: list[Any] = []
    for item in inputs:
        if isinstance(item, (str, os.PathLike)) and glob.has_magic(str(item)):
            matches = sorted(glob.glob(str(item), recursive=True))
            if not matches:
                raise FileNotFoundError(f"No files match pattern: {item}")
            expanded.extend(matches)
        else:
            expanded.append(item)
    return expanded


def table_input_label(item: object) -> str:
    """The name :func:`read_tables` labels one of its inputs by: a path,
    ``str`` or ``os.PathLike``, by its whole spelling, so that both spellings
    of one file keep the folders :func:`source_labels` may need; anything else
    (an upload, an open file) by its ``.name``."""
    if isinstance(item, (str, os.PathLike)):
        return os.fsdecode(item)
    return str(getattr(item, "name", item))


def read_tables(
    inputs: TablesInput,
    source_column: str | None = SOURCE_FILE_COLUMN,
    *,
    plan_for: Callable[[list[str]], ReadPlan | None] | None = None,
    kind: TableName | None = None,
    nrows: int | None = None,
    text_format: TextFormat = AUTOMATIC,
) -> pd.DataFrame:
    """Read one or many tabular files and concatenate them into one frame.

    ``inputs`` may be a single path or file-like object, a glob pattern, or a
    list mixing those (a ``.zip`` member counts as a file too). ``plan_for`` is
    called with each file's column names and returns the :class:`ReadPlan` to
    read it under; omit it to parse every column. Each part gets a
    ``source_file`` column holding the file's stem — qualified by its folders
    when two files share one (:func:`source_labels`) — (unless the data already has
    that column, or ``source_column=None``) — *including a single file*, so
    datasets that key identity in the filename can recover it (the upload wizard
    maps ``source_file`` as the trial / participant id). Columns are aligned by
    name across files; fields absent from a file become NaN for its rows.
    ``kind`` picks a mixed zip's members (:func:`zip_member_split`), and
    ``nrows`` and ``text_format`` apply to each file's read
    (:func:`read_table`)."""
    items = expand_table_inputs(inputs)
    frames, labels = [], []
    for item in items:
        # Each file is planned against its OWN header. One file per
        # participant is the common upload shape, and an export can gain or
        # lose a column between them — a shared plan would name a column some
        # file hasn't got, which `usecols` raises on.
        label = table_input_label(item)
        try:
            plan = (
                plan_for(read_table_columns(item, kind=kind, text_format=text_format))
                if plan_for is not None
                else None
            )
            frames.append(
                read_table(
                    item, plan=plan, kind=kind, nrows=nrows, text_format=text_format
                )
            )
        except (ValueError, zipfile.BadZipFile) as exc:
            # Name the one file of several that failed.
            raise explain_read_error(label, exc) from exc
        labels.append(label)
    return _tag_and_concat(
        frames, source_labels(labels), source_column, always_tag=True, names=labels
    )


def _load_bundled(folder: Path, name: str) -> pd.DataFrame:
    """Load one sample-data table from ``folder``, preferring Parquet over CSV."""
    for ext in (".parquet", ".csv"):
        path = folder / f"{name}{ext}"
        if path.is_file():
            return read_table(path)
    return pd.DataFrame()


def _resolve_sample_image_paths(df: pd.DataFrame, folder: Path) -> pd.DataFrame:
    """Expand the sample data's relative ``image_path`` (e.g.
    ``images/2_2_1_Adv__paragraph.png``) into an absolute path under the
    ``folder`` the tables were read from, so the stimulus-image background layer
    (``tabs.render_single_trial_tab`` → ``plots.make_scanpath_figure``) can load it
    via ``os.path.exists``. The tables carry a *relative* reference, the same
    in the package's folder and in a downloaded copy; this resolves it at load
    time. No-op when the column is absent or a value is already absolute."""
    if "image_path" not in df.columns:
        return df

    def _abs(value: object) -> object:
        if isinstance(value, str) and value and not os.path.isabs(value):
            return str(folder.joinpath(*value.split("/")))
        return value

    df = df.copy()
    df["image_path"] = df["image_path"].map(_abs)
    return df


def _pattern_placeholders(pattern: str) -> list[str]:
    """The row fields a filename pattern reads, in first-appearance order.

    ``"{text_id}/{trial_id:0>3}.png"`` reads ``text_id`` and ``trial_id``.
    An attribute or index suffix is trimmed back to the field the row is keyed
    by (``{a.b}`` reads ``a``), matching the row-dict lookup this feeds.
    Auto-numbered fields (``{}``) name no row field and are skipped —
    ``format_map`` raises for them whether or not they are collected.
    """
    names: list[str] = []
    for _, field_name, _, _ in string.Formatter().parse(pattern):
        if not field_name:
            continue
        name = re.split(r"[.\[]", field_name, maxsplit=1)[0]
        if name and name not in names:
            names.append(name)
    return names


def stimulus_image_source(value: object) -> dict[str, str] | None:
    """A dataset's stored stimulus-image source as ``{"folder", "pattern"}``,
    or ``None`` when ``value`` names no folder.

    What the add screen and ✏️ Edit dataset save, read back from session state
    and the recovery cache — so anything malformed is ``None`` rather than an
    error, and a blank pattern is the default one. The folder is kept as typed
    (``~`` included); `resolve_stimulus_image_paths` expands it.
    """
    if not isinstance(value, dict):
        return None
    folder = value.get("folder")
    pattern = value.get("pattern")
    if not isinstance(folder, str) or not folder.strip():
        return None
    if not isinstance(pattern, str) or not pattern.strip():
        pattern = DEFAULT_STIMULUS_IMAGE_PATTERN
    return {"folder": folder.strip(), "pattern": pattern.strip()}


@dataclass(frozen=True)
class StimulusImageMatch:
    """Where a folder + filename pattern found an image, row by row.

    ``paths`` holds, per row of the frame it was matched on, the file found
    for that row, or ``None``; ``found`` counts the rows with one. ``signature``
    names what was found — each distinct placeholder value with its file — so
    two matches that found the same files compare equal whatever the folder's
    timestamp says.
    """

    paths: np.ndarray
    found: int
    signature: str

    def apply(self, frame: pd.DataFrame) -> pd.DataFrame:
        """``frame`` with each found file as its ``image_path``; a row with
        none keeps its own. A new frame sharing every other column."""
        series = pd.Series(self.paths, index=frame.index, dtype=object)
        if "image_path" in frame.columns:
            series = series.where(series.notna(), frame["image_path"])
        # `assign` shares the other columns (copy-on-write), where `copy()`
        # would duplicate the whole frame to change one column.
        return frame.assign(image_path=series)


def match_stimulus_images(
    frame: pd.DataFrame | None,
    root: str | os.PathLike[str],
    pattern: str = DEFAULT_STIMULUS_IMAGE_PATTERN,
    *,
    require_exists: bool = True,
) -> StimulusImageMatch:
    """Find each row's stimulus image in ``root`` by ``pattern``.

    The probing half of `resolve_stimulus_image_paths`, which documents the
    rules; this answers what was found without building a frame, so the app
    can count a folder's images, or keep its frames, at the cost of one object
    array. Raises ``ValueError`` for a pattern that is absolute or that names a
    file outside ``root``.
    """
    if frame is None or frame.empty:
        return StimulusImageMatch(np.empty(0, dtype=object), 0, "")
    base = Path(root).expanduser().resolve()
    if not pattern or Path(pattern).is_absolute():
        raise ValueError("Image filename pattern must be a non-empty relative path.")

    class _Row(dict[str, Any]):
        def __missing__(self, key: str) -> NoReturn:
            raise KeyError(key)

    def _resolved(values: dict[str, str]) -> str | None:
        """One placeholder tuple to an absolute path, or None (the row keeps its
        own `image_path`)."""
        try:
            relative = pattern.format_map(_Row(values))
        except (KeyError, ValueError, AttributeError):
            return None
        # Contained by its *spelling*: a placeholder value cannot climb out of
        # the folder with `..`, while an image the user linked into it from
        # elsewhere is still theirs to use (resolving the link first would
        # refuse every such folder outright).
        candidate = Path(os.path.normpath(base / relative))
        try:
            candidate.relative_to(base)
        except ValueError as exc:
            raise ValueError(
                f"Image pattern resolves outside the selected folder: {relative!r}"
            ) from exc
        if require_exists and not candidate.is_file():
            return None
        return str(candidate)

    # Keyed by the *stringified* column label; a duplicate label keeps the
    # last column.
    by_name: dict[str, object] = {str(column): column for column in frame.columns}
    used = [by_name[name] for name in _pattern_placeholders(pattern) if name in by_name]

    names = [str(column) for column in used]
    if used:
        text, missing = _placeholder_text(frame, used)
        codes, uniques = pd.factorize(pd.MultiIndex.from_frame(text))

        per_key = [_resolved(dict(zip(names, key))) for key in uniques]
        # By its text: a missing placeholder value is a float NaN beside the
        # strings, and the two do not order.
        found_keys = sorted(
            (repr(tuple(key)), path)
            for key, path in zip(uniques, per_key, strict=True)
            if path is not None
        )
        resolved = np.asarray(per_key, dtype=object)[codes]
        # A NaN placeholder never reached the format mapping, so the row keeps
        # its own `image_path`; `astype(str)` above turned it into "nan".
        resolved[missing] = None
    else:
        only = _resolved({})
        found_keys = [((), only)] if only is not None else []
        resolved = np.full(len(frame), only, dtype=object)
    found = int(pd.notna(resolved).sum())
    signature = hashlib.blake2b(
        repr((names, found_keys)).encode(), digest_size=16
    ).hexdigest()
    return StimulusImageMatch(resolved, found, signature)


def _placeholder_text(
    frame: pd.DataFrame, used: list[object]
) -> tuple[pd.DataFrame, np.ndarray]:
    """Each row's ``used`` columns as text, one column per placeholder by
    position, and the mask of rows missing any of them."""
    text = pd.DataFrame(index=frame.index)
    missing = np.zeros(len(frame), dtype=bool)
    for position, column in enumerate(used):
        values = frame[column]
        if isinstance(values, pd.DataFrame):  # duplicate column labels
            values = values.iloc[:, -1]
        missing |= values.isna().to_numpy()
        text[position] = values.astype(str)
    return text, missing


def resolve_stimulus_image_paths(
    frame: pd.DataFrame,
    root: str | os.PathLike[str],
    pattern: str = DEFAULT_STIMULUS_IMAGE_PATTERN,
    *,
    require_exists: bool = True,
) -> pd.DataFrame:
    """Attach per-row stimulus images from a local folder and filename pattern.

    Placeholders are read from the row (for example ``{text_id}``,
    ``{trial_id}``, or ``{participant_id}``). Relative subdirectories are
    supported, but resolved files must remain under ``root``; absolute and
    parent-traversal patterns are rejected. Rows whose placeholders are missing
    or whose file does not exist keep their previous ``image_path`` value.

    This pure helper is the headless/API surface for stimulus images and is
    also used by
    the desktop-only folder controls and the CLI. It is deliberately
    **undecorated**: the CLI and the API have no Streamlit session to cache
    into, so any caching belongs at a call site rather than here.

    **One filesystem probe per distinct placeholder tuple, not per row.** A
    pattern reads a couple of columns, so a fixation frame of millions of rows
    still resolves only a few hundred distinct paths, where probing per row
    costs two syscalls each (``Path.resolve`` + ``is_file``) on *every* rerun
    that has a folder attached. The answer is still per row: the fallback is
    each row's **own** prior ``image_path``, not a shared one, and a NaN
    placeholder is absent from the format mapping rather than
    the string ``"nan"`` (which would otherwise resolve ``nan.png`` — a miss
    today, a wrong hit the day such a file exists).
    """
    if frame is None or frame.empty:
        return frame.copy() if isinstance(frame, pd.DataFrame) else pd.DataFrame()
    match = match_stimulus_images(frame, root, pattern, require_exists=require_exists)
    return match.apply(frame)


#: What a read of the sample data says before it is downloaded.
SAMPLE_DATA_MISSING = (
    "The sample data isn't downloaded yet. `scanpath_studio.download_sample_data()` "
    "downloads it (about 13 MB), as `load_sample_data()` and `scanpath-studio "
    "render --sample` do on first use."
)


def _sample_folder(folder: Path | None) -> Path:
    """``folder``, else where the sample data is; ``FileNotFoundError`` when
    it is nowhere yet (`sample_store.sample_folder`)."""
    found = folder if folder is not None else sample_store.sample_folder()
    if found is None:
        raise FileNotFoundError(SAMPLE_DATA_MISSING)
    return found


def read_sample_tables(
    folder: Path | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read the sample data's IA and fixation tables (prefer Parquet).

    From ``folder``, else wherever `sample_store.sample_folder` finds the sample
    data; this never downloads it (`datasets.download_sample_data` does). The
    tables carry per-screen stimulus-image references (``image_path`` +
    ``image_x``/``image_y`` origin) pointing at the experiment's screen images
    under ``images/``; the relative paths are resolved to absolute here so the
    optional stimulus-image background layer renders each screen behind the
    scanpath (aligned to the 2560x1440 OneStop monitor)."""
    folder = _sample_folder(folder)
    words = _resolve_sample_image_paths(_load_bundled(folder, "ia"), folder)
    fixations = _resolve_sample_image_paths(_load_bundled(folder, "fixations"), folder)
    if words.empty or fixations.empty:
        raise FileNotFoundError(f"The sample data in {folder} is incomplete.")
    return with_onestop_font(words), fixations


def with_onestop_font(words: pd.DataFrame) -> pd.DataFrame:
    """OneStop's words, declaring the font its experiment drew them in and where
    each one stood: its baseline and its middle."""
    words = with_stimulus_font(words, ONESTOP_FONT_PX, ONESTOP_FONT_FAMILY)
    words = with_onestop_baselines(with_onestop_title_weight(words))
    return with_onestop_centers(words)


#: The screen OneStop's experiment drew in bold: the article's title.
ONESTOP_BOLD_PART = "Title"
#: CSS font weights: regular and bold.
FONT_WEIGHT_REGULAR, FONT_WEIGHT_BOLD = 400, 700


def with_onestop_title_weight(words: pd.DataFrame) -> pd.DataFrame:
    """OneStop's words declaring their weight (``stimulus_font_weight``): bold
    on the Title screen, which the experiment drew in bold, regular on every
    other. Words without OneStop's ``part`` column are returned as they are."""
    if words.empty or "part" not in words.columns:
        return words
    words = words.copy()
    words["stimulus_font_weight"] = np.where(
        words["part"].astype(str).eq(ONESTOP_BOLD_PART),
        FONT_WEIGHT_BOLD,
        FONT_WEIGHT_REGULAR,
    )
    return words


def with_onestop_baselines(words: pd.DataFrame) -> pd.DataFrame:
    """OneStop's words declaring the baseline each was drawn on
    (``stimulus_baseline_px``, screen px from the top).

    The experiment spaced its lines evenly, while the interest areas of a
    text's first and last lines are cut shorter than the others. So a word's
    line is the one of the experiment's grid nearest the middle of its area.
    Words without an EyeLink report's area edges are returned as they are."""
    if words.empty or not {"IA_TOP", "IA_BOTTOM"} <= set(words.columns):
        return words
    words = words.copy()
    top = pd.to_numeric(words["IA_TOP"], errors="coerce")
    bottom = pd.to_numeric(words["IA_BOTTOM"], errors="coerce")
    line = ((top + bottom) / 2 - ONESTOP_FIRST_BASELINE_PX) / ONESTOP_LINE_PITCH_PX
    words["stimulus_baseline_px"] = (
        ONESTOP_FIRST_BASELINE_PX + line.round() * ONESTOP_LINE_PITCH_PX
    )
    return words


def with_onestop_centers(words: pd.DataFrame) -> pd.DataFrame:
    """OneStop's words declaring the middle of each one's letters
    (``stimulus_center_px``, screen px from the left).

    An interest area leaves the same space on both sides of its word, but the
    experiment started every word on a whole pixel. So where the two sides
    share an odd number of pixels, the word is half a pixel right of the area's
    middle. A paragraph's few uneven areas (at a hyphen that ends a line, or a
    double space) would put their words a few pixels off, so its words are moved
    to the nearest letter position from the paragraph's left edge. The feedback
    word is placed by its ink instead (`ONESTOP_FEEDBACK_CENTER_PX`). A table
    without OneStop's ``part`` column is a report of paragraphs alone. Words
    without an EyeLink report's area edges and labels are returned as they
    are."""
    if words.empty or not {"IA_LEFT", "IA_RIGHT", "IA_LABEL"} <= set(words.columns):
        return words
    words = words.copy()
    left = pd.to_numeric(words["IA_LEFT"], errors="coerce")
    right = pd.to_numeric(words["IA_RIGHT"], errors="coerce")
    letters = words["IA_LABEL"].astype(str).str.len() * ONESTOP_CELL_PX
    start = left + np.ceil((right - left - letters) / 2)
    part = (
        words["part"].astype(str)
        if "part" in words.columns
        else pd.Series("Paragraph", index=words.index)
    )
    cell = ((start - ONESTOP_PARAGRAPH_LEFT_PX) / ONESTOP_CELL_PX).round()
    on_grid = ONESTOP_PARAGRAPH_LEFT_PX + cell * ONESTOP_CELL_PX
    center = start.where(part.ne("Paragraph"), on_grid) + letters / 2
    from_middle = words["IA_LABEL"].map(ONESTOP_FEEDBACK_CENTER_PX).fillna(0.0)
    words["stimulus_center_px"] = center.where(
        part.ne("Feedback"), (left + right) / 2 + from_middle
    )
    return words


def declared_font_family(words: pd.DataFrame | None) -> str | None:
    """The stimulus font family the words declare (``stimulus_font_family``),
    or ``None``."""
    if words is None or "stimulus_font_family" not in words.columns:
        return None
    family = words["stimulus_font_family"].dropna().astype(str).str.strip()
    family = family[family != ""]
    return str(family.iloc[0]) if not family.empty else None


def with_stimulus_font(
    words: pd.DataFrame, font_px: float | None, family: str | None
) -> pd.DataFrame:
    """``words`` declaring the typeface its stimulus was drawn in, on every row
    (``stimulus_font_px`` / ``stimulus_font_family``).

    A declared size is exact: word labels are drawn at it, and the app's font
    family control snaps to the family on opening the dataset. Nothing is
    declared without a size."""
    if words.empty or font_px is None:
        return words
    words = words.copy()
    words["stimulus_font_px"] = float(font_px)
    if family:
        words["stimulus_font_family"] = family
    return words


def load_sample_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The sample data for app sessions: two empty frames before it is
    downloaded, which the app offers to do rather than wait on the network."""
    folder = sample_store.sample_folder()
    if folder is None:
        return pd.DataFrame(), pd.DataFrame()
    return _load_sample_from(str(folder))


@lazy_streamlit.cache_data
def _load_sample_from(folder: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The sample data's tables in ``folder``, read once per folder."""
    tables = read_sample_tables(Path(folder))
    # Labelled with the load, so the demo's tables are keyed on it rather
    # than hashed on every run (`adopt_source` in `app.main`).
    stamp_source(tables)
    return tables


def read_sample_raw_gaze(folder: Path | None = None) -> pd.DataFrame:
    """Read the demo's 1 kHz EyeLink positions, timestamps, pupil area and eye,
    from ``folder`` or wherever the sample data is (`read_sample_tables`)."""
    return _load_bundled(_sample_folder(folder), "raw_gaze")


def normalized_sample_raw_gaze() -> tuple[
    pd.DataFrame, dict[str, Any] | None, ColumnNames | None
]:
    """The sample data's samples, their mapping and what each column was read
    from, shared by both scanpaths.

    The samples are read and normalized once per process and folder: they are
    the same file for everyone, and a copy per session would cost each visitor
    ~54 MB. Each session gets its own shallow copy of that frame, which shares
    its buffers, so a column assigned, a value set or ``attrs`` edited by one
    session lands in its copy only (pandas copy-on-write). Every copy carries
    the shared frame's fingerprint, so caches keyed on it are shared too.

    Before the sample data is downloaded, or with no samples in its folder, the
    mapping and the names are ``None``; samples no mapping reads give an empty
    frame, no mapping and empty names.
    """
    folder = sample_store.sample_folder()
    if folder is None:
        return pd.DataFrame(), None, None
    shared, schema, names, ident = _shared_sample_raw_gaze(str(folder))
    if shared.empty or schema is None:
        return pd.DataFrame(), None, names

    def own_copy() -> pd.DataFrame:
        frame = shared.copy(deep=False)
        assign_fingerprint(frame, ident)
        return frame

    # Kept for the session rather than made per call: the trial index
    # `readings.extract_trial` reads is built once per frame object (~125 ms
    # on the sample data).
    frame = frame_cache("demo_raw_gaze", ident, own_copy)
    return frame, dict(schema), names


@lazy_streamlit.cache_resource(show_spinner=False)
def _shared_sample_raw_gaze(
    folder: str,
) -> tuple[pd.DataFrame, dict[str, Any] | None, ColumnNames | None, tuple[str, str]]:
    """The one normalized frame of the sample data's samples per folder,
    private to `normalized_sample_raw_gaze`."""
    # Drawn once per load, so no session hashes 400k rows to look it up.
    ident = ("source", uuid.uuid4().hex)
    try:
        sample = read_sample_raw_gaze(Path(folder))
    except FileNotFoundError:
        sample = pd.DataFrame()
    if sample.empty:
        return sample, None, None, ident
    schema = propose_raw_gaze_schema(sample)
    if validate_raw_gaze_schema(schema):
        return pd.DataFrame(), None, ColumnNames({}), ident
    frame, names = normalize(TableKind.RAW_GAZE, sample, schema)
    return frame, schema, names, ident


#: How eye columns spell the two eyes, read as ``L`` and ``R`` (the EyeLink
#: import's own letters), so one dataset's eyes are named alike and a filter on
#: ``L`` finds SMI BeGaze's ``Left`` too.
_EYE_SPELLINGS = {"l": "L", "left": "L", "r": "R", "right": "R"}


def spell_eye(value: str) -> str:
    """An eye's name as an eye column holds it: ``L`` or ``R``, any other value
    as it is."""
    return _EYE_SPELLINGS.get(value.strip().casefold(), value)


def read_eye(values: pd.Series) -> pd.Series:
    """An eye column with each spelling of the left and right eye as ``L`` and
    ``R``; any other value (``Both``, a code) is kept as it is."""
    spelled = {
        value: letter
        for value in pd.unique(values.dropna())
        if (letter := _EYE_SPELLINGS.get(str(value).strip().casefold()))
        and letter != value
    }
    return values.replace(spelled) if spelled else values


def eyes_in(frame: pd.DataFrame | None) -> tuple[str, ...]:
    """The eyes ``frame``'s rows were recorded with, sorted, or none when it
    names no eye."""
    if frame is None or "eye" not in frame.columns:
        return ()
    values = frame["eye"].dropna().astype(str).str.strip()
    return tuple(
        sorted(str(v) for v in values.unique() if v and str(v).casefold() != "nan")
    )


def binocular_eyes(frame: pd.DataFrame | None) -> tuple[str, ...]:
    """``frame``'s eyes (:func:`eyes_in`) when some reading of it has rows of
    two eyes, else none: a dataset whose readers were each tracked with one eye
    has nothing to choose within a reading."""
    eyes = eyes_in(frame)
    if len(eyes) < 2 or frame is None:
        return ()
    keys = [c for c in PARENT_KEY if c in frame.columns]
    if not keys:
        return eyes
    per_reading = frame.groupby(keys, sort=False, dropna=False)["eye"].nunique()
    return eyes if bool((per_reading > 1).any()) else ()


def eye_named(eye: str | None) -> str | None:
    """``eye`` as the eye filter spells it: ``L``, ``R`` or ``None`` for every
    eye (``None``, ``Both``, any case; ``left`` / ``right`` read as ``L`` /
    ``R``).

    Raises:
        ValueError: ``eye`` names no eye.
    """
    if eye is None or str(eye).strip().casefold() == BOTH_EYES.casefold():
        return None
    letter = _EYE_SPELLINGS.get(str(eye).strip().casefold())
    if letter is None:
        raise ValueError(
            f"eye={eye!r} names no eye: use 'L', 'R' or {BOTH_EYES!r} for every eye."
        )
    return letter


def choose_eye(frame: pd.DataFrame, eye: str | None) -> pd.DataFrame:
    """``frame``'s rows recorded with ``eye``, its fixations numbered again
    1, 2, … per reading (and per screen), or ``frame`` itself for every eye
    (``None`` or :data:`BOTH_EYES`) and for a frame that records no such eye:
    one table of a dataset can hold an eye the other lacks.

    Raises:
        ValueError: ``eye`` names no eye (:func:`eye_named`).
    """
    letter = eye_named(eye)
    if letter is None or letter not in eyes_in(frame):
        return frame
    kept = frame[frame["eye"].astype(str).str.strip().eq(letter).to_numpy()].copy()
    trial_keys = [c for c in PARENT_KEY if c in kept.columns]
    if "order_in_trial" in kept.columns and trial_keys and not kept.empty:
        kept["order_in_trial"] = _trial_order(kept, trial_keys, "order_in_trial")
    screen_keys = grouping_columns(kept)
    if "order_in_screen" in kept.columns and screen_keys and not kept.empty:
        # A row with a blank screen ID has no place in a screen; it stays
        # blank, as the load left it.
        order = kept.groupby(screen_keys, sort=False)["order_in_screen"].rank(
            method="first"
        )
        kept["order_in_screen"] = order if order.isna().any() else order.astype("int64")
    return kept


#: The raw gaze fields read as they are, when mapped, and how each is read. A
#: ``word_id`` is carried only when the export names one: the samples' table
#: holds no computed words. A chart by word number places every sample by the
#: word boxes as it is drawn (`chart_axes.with_sample_words`).
_RAW_GAZE_READS: dict[str, Callable[[pd.Series], pd.Series]] = {
    "text": lambda values: values.astype(str),
    "word_id": lambda values: values,
    "x": _to_number,
    "y": _to_number,
    "eye": read_eye,
    "pupil_area": _to_number,
    "pupil_diameter": _to_number,
}
#: The order a raw gaze map lists those fields in. A saved dataset holds its
#: map as written, so this order is part of the saved form.
_RAW_GAZE_NAMED = ("x", "y", "text", "word_id", "eye", "pupil_area", "pupil_diameter")


def _warn_raw_gaze_source(raw_gaze: pd.DataFrame, schema: dict[str, Any]) -> None:
    """Say what the load makes of samples as uploaded: files read as one
    participant, positions read as fractions of the screen."""
    _warn_unnamed_participants(raw_gaze, schema, table="Raw gaze")
    for issue in screen_fraction_issues(raw_gaze, schema, table="Raw gaze"):
        warnings.warn(issue.replace("`", "'"), UserWarning, stacklevel=4)


def _normalize_raw_gaze(
    raw_gaze: pd.DataFrame,
    schema: dict[str, Any],
    *,
    keep_columns: set[Any] | None,
    renormalizing: bool,
) -> Normalized:
    """:func:`normalize` for raw gaze samples.

    Keep every identified sample, including tracking loss. Pupil measurements
    retain their recorded units."""
    # Samples with no participant or trial id belong to no trial (the rule
    # the other two tables follow).
    if not renormalizing:
        raw_gaze = _cleaned(TableKind.RAW_GAZE, raw_gaze, schema, keep_columns)
        _warn_cleaning(
            TableKind.RAW_GAZE, raw_gaze, schema, keep_columns, table="Raw gaze"
        )
    blank, unkeyed = _rows_missing_identity(raw_gaze, schema)
    for issue in identity_issues(raw_gaze, schema, table="Raw gaze", unkeyed=unkeyed):
        warnings.warn(issue.replace("`", "'"), UserWarning, stacklevel=3)
    if not renormalizing:
        _warn_raw_gaze_source(raw_gaze, schema)
    if (blank | unkeyed).any():
        raw_gaze = raw_gaze.loc[~(blank | unkeyed)]
    df = pd.DataFrame(index=raw_gaze.index)
    # With no Text ID mapped the text id mirrors the trial id: raw gaze has no
    # text of its own, and a raw-gaze-only dataset still needs *a* text_id for
    # the trial picker (trial_picker.build_combo_options).
    df, names = _read_identity(
        df, raw_gaze, schema, kind=TableKind.RAW_GAZE, renormalizing=renormalizing
    )
    for key, read in _RAW_GAZE_READS.items():
        if column := schema.get(key):
            df[key] = read(raw_gaze[column])
        elif key == "text":
            df["text"] = ""
    names |= {
        key: SourceName((str(schema[key]),))
        for key in _RAW_GAZE_NAMED
        if schema.get(key)
    }
    _scale_screen_fractions(df, raw_gaze, schema, names, renormalizing=renormalizing)
    skip = schema_source_columns(schema)
    if onset := schema.get("timestamp"):
        unit = declared_unit(schema, "timestamp")
        df["timestamp_ms"] = _as_ms(_to_number(raw_gaze[onset]), onset, unit)
        names["timestamp_ms"] = _time_name(onset, unit)
    else:
        # No clock: the samples keep their order (1, 2, … per trial) and no
        # time. Nothing says how far apart they were recorded, so a made-up
        # `timestamp_ms` would be a sampling rate the data never stated — and
        # it would reach the plot's colour scale, hover and the exports as ms.
        df[SAMPLE_INDEX] = df.groupby(list(PARENT_KEY), sort=False).cumcount() + 1
        names[SAMPLE_INDEX] = SourceName(
            (), GENERATED, "the sample's order in its trial (no time mapped)"
        )
        # A kept extra named `timestamp_ms` would be read as that clock again.
        skip = skip | {"timestamp_ms"}
    if keep_columns is not None:
        _carry_extra_columns(df, raw_gaze, keep_columns, skip)
    df = _preserve_composite_columns(df, raw_gaze, schema["trial"])
    return Normalized(df, ColumnNames(names))


# Placeholder participant id for stimulus-level Words tables (no participant
# column — one row per word per text, shared by every reading). The marker
# column flags the frame so broadcast_stimulus_words() knows to expand it.
STIMULUS_PARTICIPANT = ""
STIMULUS_WORDS_FLAG = "_stimulus_words"

# Synthetic participant id used when a dataset has no participant column at all
# (a single anonymous reader). Distinct from STIMULUS_PARTICIPANT ("") so it
# never collides with the stimulus-word broadcast machinery — participant_id is
# always present downstream (combos/filters/annotations/export/measures groupby),
# and the UI hides the participant selector when there's only this one value.
SYNTHETIC_PARTICIPANT = "(all)"

#: The participant ids the loader assigns when no participant column is mapped.
#: They stand for no actual reader, so a participant count leaves them out.
PLACEHOLDER_PARTICIPANTS = frozenset({SYNTHETIC_PARTICIPANT, STIMULUS_PARTICIPANT})

#: The two keys a stimulus-level Words table can attach to a reading through,
#: as the wizard names them.
STIMULUS_JOIN_LABELS = {"trial_id": "Trial ID", "text_id": "Text ID"}
#: Explicit link to the source trial in stored datasets.
BASE_TRIAL_ID = "_base_trial_id"
#: On a broadcast words copy: the Words table's own trial id it was copied from
#: (the reading supplies `trial_id`). ✏️ Edit dataset keeps one copy per value
#: of it to get the stimulus table back (`remap_normalized_frame`).
AOI_TRIAL_ID = "_aoi_trial_id"
#: Whether this frame's `text_id` came from a mapped Text ID (a schema pick,
#: auto-detected or not, or a literal `unique_paragraph_id`) rather than the
#: trial-id fallback — written by `normalize` from the schema, so a mapped
#: Text ID whose values happen to equal the trial ids still counts.
TEXT_ID_MAPPED = "_text_id_mapped"
#: On a fixation whose reading's text came from the Words table, because the
#: fixations map no Text ID (`adopt_reading_texts`): the trial-id fallback
#: ``text_id`` it had, so harmonizing again (✏️ Edit dataset) takes the text
#: afresh from the Words table as it is then.
TEXT_ID_FALLBACK = "_text_id_fallback"
# A mapped blank Word ID is an explicit unassigned fixation.
FIX_WORD_ID_MAPPED = "_fix_word_id_mapped"
#: On a fixation: its `timestamp_ms` was made up by `normalize`
#: because the table mapped no onset — the reading order 0, 1, 2, …, kept so
#: fixations still sort, but not a time. Anything that needs elapsed time
#: (the summaries' reading time and speed, the replay clock) works from the
#: fixations' durations instead and says it is an estimate.
TIMESTAMP_SYNTHESIZED = "_timestamp_synthesized"
#: On a multi-screen row: its `screen_index` was derived from the order the
#: table first lists its screens, because the mapping gave no screen number —
#: so `harmonize_frames` may renumber it to match the other table
#: (`_align_derived_screen_order`).
SCREEN_ORDER_DERIVED = "_screen_order_derived"
#: On a fixation: its duration was blank or unreadable.
#: Present only on a table that has such a fixation, so the data checks can
#: tell it from a recorded 0 ms.
DURATION_MISSING = "_duration_missing"
PLACED_COORDINATES = {"x": "_estimated_x", "y": "_estimated_y"}
PLACED_FROM_LANDING = "_placed_from_landing"
#: On a fixation of a reading cut to some of its rows: whether it was at or
#: next to a blink in the whole reading (`with_near_blink`).
NEAR_BLINK = "_near_blink"
ANONYMOUS_READER = "_anonymous_reader"
SOURCE_WORD_ID = "_source_word_id"
#: Bookkeeping columns the pipeline needs and the user never sees: kept in the
#: frames and the recovery cache, dropped from exports and the Data page's
#: tables (`drop_internal_columns`), and never offered as a field — their
#: leading underscore is what the field listers skip.
INTERNAL_COLUMNS = frozenset(
    {
        STIMULUS_WORDS_FLAG,
        BASE_TRIAL_ID,
        AOI_TRIAL_ID,
        TEXT_ID_MAPPED,
        TEXT_ID_FALLBACK,
        FIX_WORD_ID_MAPPED,
        *fixation_source.PRIVATE_COLUMNS,
        TIMESTAMP_SYNTHESIZED,
        SCREEN_ORDER_DERIVED,
        DURATION_MISSING,
        ANONYMOUS_READER,
        SOURCE_WORD_ID,
        "_unmatched_participant_id",
        "_unmatched_trial_id",
        "_unmatched_text_id",
        *PLACED_COORDINATES.values(),
        PLACED_FROM_LANDING,
        NEAR_BLINK,
    }
)


def _missing_times(values: pd.Series) -> pd.Series:
    """Treat pandas nullable missing values and nonfinite numbers alike."""
    return values.isna() | ~np.isfinite(values)


def synthesized_onset_mask(fixations: pd.DataFrame) -> pd.Series:
    """Which onsets were supplied by normalization or cannot be read as time.

    A legacy frame without provenance may carry a 0,1,… counter instead of
    timestamps. Recognize only that exact sequence, and only if a fixation
    overlaps the next one on that apparent 1 ms clock. A single onset is valid.
    """
    if "timestamp_ms" not in fixations:
        return pd.Series(True, index=fixations.index)
    ts = pd.to_numeric(fixations["timestamp_ms"], errors="coerce")
    missing = _missing_times(ts)
    if TIMESTAMP_SYNTHESIZED in fixations:
        return missing | fixations[TIMESTAMP_SYNTHESIZED].fillna(False).astype(bool)
    if fixations.empty or "duration_ms" not in fixations:
        return missing
    # Normalization numbers the whole reading, including across screen changes.
    groups = [fixations[key] for key in PARENT_KEY if key in fixations]
    if not groups:
        groups = [np.zeros(len(fixations), dtype=int)]
    by_reading = ts.groupby(groups, sort=False, dropna=False)
    rank = by_reading.rank(method="first") - 1
    length = by_reading.transform("size")
    ordinal = ts.eq(rank).groupby(groups, sort=False, dropna=False).transform("all")
    durations = pd.to_numeric(fixations["duration_ms"], errors="coerce")
    overlap = (
        ((rank < length - 1) & (durations > 1))
        .groupby(groups, sort=False, dropna=False)
        .transform("any")
    )
    return missing | (ordinal & overlap)


def timestamps_synthesized(fixations: pd.DataFrame | None) -> bool:
    """Whether any fixation in the reading lacks a measured onset."""
    return fixations is not None and bool(synthesized_onset_mask(fixations).any())


def with_onset_provenance(fixations: pd.DataFrame) -> pd.DataFrame:
    """Resolve an older reading's clock before selecting screens or fixations."""
    if (
        fixations.empty
        or TIMESTAMP_SYNTHESIZED in fixations
        or "timestamp_ms" not in fixations
    ):
        return fixations
    result = fixations.assign(
        **{TIMESTAMP_SYNTHESIZED: synthesized_onset_mask(fixations)}
    )
    assign_derived(result, "fixation_onset_provenance", fixations)
    return result


#: The names a column marking the blink rows themselves can have.
BLINK_ROW_COLUMNS = ("is_blink", "blink", "blink_flag")
#: Data Viewer's column for the blinks on both sides of a fixation, by the
#: name a load gives it and the one a frame that kept it verbatim has.
_BLINK_AROUND_COLUMNS = ("blink_around", "CURRENT_FIX_BLINK_AROUND")
#: Every column that says where the blinks are, any one of which is enough.
BLINK_COLUMNS = frozenset(
    {*BLINK_ROW_COLUMNS, "blink_before", "blink_after", *_BLINK_AROUND_COLUMNS}
)
#: The `blink_around` values behind each flag. They place the blink relative to
#: the fixation (``AFTER``: the blink follows it), while the flags place the
#: fixation relative to the blink (`blink_before`: it comes before one).
_BLINK_AROUND_VALUES = {
    "blink_before": ("AFTER", "BOTH"),
    "blink_after": ("BEFORE", "BOTH"),
}


def _beside_blink_rows(
    fixations: pd.DataFrame, blink: np.ndarray
) -> dict[str, np.ndarray]:
    """Which rows come right before and right after a ``blink`` row, in onset
    order within a trial, a screen and, in a recording of both eyes, an eye."""
    keys = grouping_columns(fixations)
    order = [c for c in ("timestamp_ms", "order_in_trial") if c in fixations]
    timeline = fixations[[*keys, *order]].reset_index(drop=True)
    groups = [*keys]
    if "eye" in fixations:
        eye = read_eye(fixations["eye"]).reset_index(drop=True)
        if eye.nunique() > 1:
            timeline["_eye"] = eye
            groups.append("_eye")
    timeline = in_fixation_order(timeline.assign(_blink=blink))
    blinks = timeline["_blink"]
    by_stream = (
        blinks.groupby([timeline[key] for key in groups], dropna=False)
        if groups
        else blinks
    )
    return {
        column: by_stream.shift(step, fill_value=False)
        .sort_index()
        .to_numpy(dtype=bool)
        for column, step in (("blink_before", -1), ("blink_after", 1))
    }


def blink_flags(fixations: pd.DataFrame) -> pd.DataFrame:
    """Which rows of a loaded table are a blink (`is_blink`), come right before
    one (`blink_before`) and come right after one (`blink_after`).

    A row counts as beside a blink when the table says so, in a column of that
    name or in `blink_around`, or when the row next to it is a blink. A table
    with none of :data:`BLINK_COLUMNS` has no flag set."""
    none = np.zeros(len(fixations), dtype=bool)
    flags = {"is_blink": none, "blink_before": none, "blink_after": none}
    rows = next((c for c in BLINK_ROW_COLUMNS if c in fixations), None)
    if rows is not None:
        blink = coerce_flag(fixations[rows]).to_numpy(dtype=bool)
        flags = {"is_blink": blink, **_beside_blink_rows(fixations, blink)}
    around = next((c for c in _BLINK_AROUND_COLUMNS if c in fixations), None)
    for column, values in _BLINK_AROUND_VALUES.items():
        if column in fixations:
            recorded = coerce_flag(fixations[column]).to_numpy(dtype=bool)
            flags[column] = flags[column] | recorded
        if around is not None:
            side = fixations[around].astype(str).str.strip().str.upper()
            flags[column] = flags[column] | side.isin(values).to_numpy(dtype=bool)
    return pd.DataFrame(flags, index=fixations.index)


def near_blink(fixations: pd.DataFrame) -> pd.Series:
    """Which fixations are at or next to a blink, in the whole reading when
    ``fixations`` is a part of one (:func:`with_near_blink`)."""
    if NEAR_BLINK in fixations:
        return fixations[NEAR_BLINK].fillna(value=False).astype(bool)
    return blink_flags(fixations).any(axis=1)


def with_near_blink(fixations: pd.DataFrame) -> pd.DataFrame:
    """Settle which fixations are near a blink before leaving some rows out:
    without the blink's own row, or with new neighbors, the rows left can't
    tell. Only a table that marks its blink rows needs it."""
    if (
        fixations.empty
        or NEAR_BLINK in fixations
        or not set(BLINK_ROW_COLUMNS).intersection(fixations.columns)
    ):
        return fixations
    result = fixations.assign(**{NEAR_BLINK: near_blink(fixations)})
    assign_derived(result, "near_blink", fixations)
    return result


#: Scratch column the stimulus broadcast merges through.
_STIMULUS_KEY = "_stimulus_key"


def user_columns(frame: pd.DataFrame) -> list[Any]:
    """``frame``'s columns a user can pick — every one but :data:`INTERNAL_COLUMNS`.

    The one list every widget offering a frame's fields should draw from, so a
    bookkeeping column can never surface as a hover field, a Q&A field, a
    comparison field or a mapping option."""
    return [c for c in frame.columns if c not in INTERNAL_COLUMNS]


def drop_internal_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` without :data:`INTERNAL_COLUMNS` (the same object if none)."""
    present = [c for c in INTERNAL_COLUMNS if c in frame.columns]
    return frame.drop(columns=present) if present else frame


def recorded_fixations(frame: pd.DataFrame) -> pd.DataFrame:
    """Restore missing measurements before a display frame leaves the app."""
    marks = {"duration_ms": DURATION_MISSING, **PLACED_COORDINATES}
    restored = {
        field: frame[field].mask(frame[mark].fillna(False).astype(bool))
        for field, mark in marks.items()
        if field in frame and mark in frame
    }
    return frame.assign(**restored) if restored else frame


def shareable_frame(frame: pd.DataFrame, *, table: str | None = None) -> pd.DataFrame:
    """``frame`` as it leaves the app: no bookkeeping, no made-up clock.

    :func:`drop_internal_columns`, and also ``timestamp_ms`` when normalization
    numbered the fixations itself (:func:`timestamps_synthesized`): those
    numbers are a sort order, and a file that carried them under that name
    would read back as recorded milliseconds."""
    if (
        "timestamp_ms" in frame
        and not frame.empty
        and table in (None, "fixations", "raw_gaze")
    ):
        if table == "raw_gaze":
            # A sample every millisecond can be a real clock. Only fixations
            # were ever given an ordinal in place of a timestamp.
            synthesized = _missing_times(
                pd.to_numeric(frame["timestamp_ms"], errors="coerce")
            )
        else:
            synthesized = synthesized_onset_mask(frame)
        if synthesized.all() and table != "raw_gaze":
            frame = frame.drop(columns="timestamp_ms")
        elif synthesized.any():
            frame = frame.assign(timestamp_ms=frame["timestamp_ms"].mask(synthesized))
    if table in (None, "fixations"):
        frame = recorded_fixations(frame)
        # On reload, an absent assignment column permits geometry and a
        # supplied blank remains unassigned, even on an all-blank reading.
        if (
            FIX_WORD_ID_MAPPED in frame
            and "word_id" in frame
            and not frame[FIX_WORD_ID_MAPPED].fillna(False).any()
            and frame["word_id"].isna().all()
        ):
            frame = frame.drop(columns="word_id")
    return drop_internal_columns(frame)


class StimulusJoinError(ValueError):
    """A stimulus-level Words table that the readings in the fixations can't use.

    Raised by :func:`broadcast_stimulus_words` — so by ``harmonize_frames`` and
    every loader built on it — instead of returning a dataset with no word
    boxes: the add-dataset wizard and ✏️ Edit dataset block on it, the headless
    API raises it, and the CLI prints it."""


class StimulusJoinWarning(UserWarning):
    """Some readings found no stimulus-level word boxes; the rest did.

    A ``UserWarning``, like the normalizers' load warnings, so the API and the
    CLI see it; its own class so ✏️ Edit dataset can catch it during a save and
    show it on the page."""


def _count(n: int, singular: str, plural: str) -> str:
    return f"{n:,} {singular if n == 1 else plural}"


@dataclass(frozen=True)
class StimulusJoin:
    """How a stimulus-level Words table attached to the readings.

    A *reading* is one ``(participant_id, trial_id)`` of the fixations — one
    ``(participant_id, trial_id, screen_id)`` on a multipart dataset, where the
    counts are of *reading screens*. Each takes the boxes of the Words table's
    trial it is matched to by the first of these that finds one: its own trial
    id, the explicit legacy base trial id
    (``_base_trial_id``), or its Text ID. ``by_trial`` were matched the first
    two ways, ``by_text`` the third. A trial-id match always stands; when both
    tables map a real Text ID and the reading's disagrees with the matched AOI
    trial's, it is counted in ``text_mismatches`` (``mismatch_example`` =
    ``(reading's, AOI trial's)``) and warned about, never redirected.
    ``ambiguous_texts`` are Text IDs the Words table gives to more than one of its
    trials; ``ambiguous_readings`` of the unmatched readings name one of them,
    and ``missing_screen_readings`` match an AOI trial that has no boxes for
    their screen (``missing_screens``, examples)."""

    readings: int
    by_trial: int
    by_text: int
    ambiguous_texts: tuple[str, ...] = ()
    ambiguous_readings: int = 0
    missing_screen_readings: int = 0
    missing_screens: tuple[str, ...] = ()
    text_mismatches: int = 0
    mismatch_example: tuple[str, str] | None = None
    multipart: bool = False

    @property
    def matched(self) -> int:
        """Readings (reading screens) that got word boxes."""
        return self.by_trial + self.by_text

    @property
    def unmatched(self) -> int:
        return self.readings - self.matched

    @property
    def needs_warning(self) -> bool:
        """Whether :meth:`describe` reports something to act on: readings with
        no boxes, or readings whose Text IDs disagree with their boxes'."""
        return bool(self.unmatched or self.text_mismatches)

    @property
    def key(self) -> str | None:
        """``"trial_id"`` / ``"text_id"`` when every matched reading took the
        same route, ``"mixed"`` when both were used, ``None`` for no match."""
        if not self.matched:
            return None
        if not self.by_text:
            return "trial_id"
        return "text_id" if not self.by_trial else "mixed"

    @property
    def label(self) -> str:
        """The route as the wizard's fields name it (``"Text ID"``)."""
        if self.key == "mixed":
            return f"Trial ID ({self.by_trial:,}) and by Text ID ({self.by_text:,})"
        return STIMULUS_JOIN_LABELS.get(self.key or "", "")

    def _unit(self, n: int) -> str:
        return (
            _count(n, "trial screen", "trial screens")
            if self.multipart
            else _count(n, "trial", "trials")
        )

    def _why_unmatched(self) -> str:
        """Why the unmatched readings found nothing, split by the reason."""
        parts = []
        plain = self.unmatched - self.ambiguous_readings - self.missing_screen_readings
        if plain:
            verb = "shares" if plain == 1 else "share"
            parts.append(
                f" {self._unit(plain)} {verb} neither a Trial ID nor a Text ID "
                "with the Words table."
            )
        if self.missing_screen_readings:
            screens = ", ".join(repr(s) for s in self.missing_screens[:3])
            verb = "matches" if self.missing_screen_readings == 1 else "match"
            which = "that screen" if len(self.missing_screens) == 1 else "those screens"
            parts.append(
                f" {self._unit(self.missing_screen_readings)} {verb} a Words-table trial "
                f"with no boxes for {which} ({screens})."
            )
        if self.ambiguous_readings:
            shown = ", ".join(repr(t) for t in self.ambiguous_texts[:3])
            more = len(self.ambiguous_texts) - 3
            if more > 0:
                shown += f" and {more:,} more"
            verb = "names" if self.ambiguous_readings == 1 else "name"
            parts.append(
                f" {self._unit(self.ambiguous_readings)} {verb} a Text ID that the "
                f"Words table gives to more than one trial ({shown}), so the app "
                "cannot tell which trial's boxes to use."
            )
        return "".join(parts)

    def _mismatch_note(self) -> str:
        if not self.text_mismatches:
            return ""
        match, verb = (
            ("matches", "has") if self.text_mismatches == 1 else ("match", "have")
        )
        example = ""
        if self.mismatch_example is not None:
            reading, aoi = self.mismatch_example
            example = f" (e.g. {reading!r} against {aoi!r})"
        return (
            f" {self._unit(self.text_mismatches)} {match} a Words-table trial by "
            f"Trial ID but {verb} a different Text ID{example}. Check that Text ID "
            "names the same texts in both tables."
        )

    def describe(self) -> str:
        """One sentence for the wizard and the log: the route and its coverage."""
        if self.key is None:
            return self.problem()
        unit = "trial screens" if self.multipart else "trials"
        lead = f"Words attach to {unit} by {self.label}"
        if not self.unmatched:
            return (
                f"{lead}: all {self.readings:,} {unit} have word boxes."
                f"{self._mismatch_note()}"
            )
        return (
            f"{lead}: {self.matched:,} of {self._unit(self.readings)} have word "
            f"boxes.{self._why_unmatched()}{self._mismatch_note()}"
        )

    def problem(self) -> str:
        """Why the join is refused, and what to map instead."""
        advice = (
            " Map **Text ID** in both tables to the column that names each "
            "row's text, or give the Words table the fixations' Trial IDs."
        )
        return (
            "The Words table has no Participant ID, so its word boxes are shared by "
            f"every trial of a text. None of the {self._unit(self.readings)} "
            "in the fixations finds them, so the dataset would have no word boxes."
            f"{self._why_unmatched()}{advice}"
        )


def _as_key(values: pd.Series) -> pd.Series:
    """An id column as the strings the join compares, missing ids kept missing
    (``astype(str)`` alone would spell them ``"nan"`` and match each other)."""
    return values.astype(str).where(values.notna())


def _text_is_fallback(frame: pd.DataFrame) -> bool:
    """Whether ``text_id`` is only the trial-id fallback on this frame.

    Read from ``_text_id_mapped``, which ``normalize`` writes from the schema,
    so a mapped Text ID is mapped even when its values equal the trial ids.
    Only a frame normalized without it (a dataset stored by an older version,
    frames built by hand) falls back to the values: with no Text ID mapped,
    ``normalize`` copies the trial id into ``text_id``, so a
    ``text_id`` equal to that id on every row says nothing about texts.
    Compared over distinct pairs, so it is cheap on a million rows."""
    if TEXT_ID_MAPPED in frame.columns:
        return not bool(frame[TEXT_ID_MAPPED].fillna(False).astype(bool).any())
    columns = ["text_id", "trial_id"] + [BASE_TRIAL_ID] * (BASE_TRIAL_ID in frame)
    pairs = frame[columns].drop_duplicates()
    trial = pairs["trial_id"]
    if BASE_TRIAL_ID in pairs:
        trial = pairs[BASE_TRIAL_ID].where(pairs[BASE_TRIAL_ID].notna(), trial)
    return bool(
        (
            _as_key(pairs["text_id"]).fillna("\x00") == _as_key(trial).fillna("\x00")
        ).all()
    )


#: What a fixations ``text_id`` the Words table filled adds to its note.
_ADOPTED_TEXT_NOTE = ", replaced by each reading's text from the Words table"


def note_reading_texts(names: ColumnNames, fixations: pd.DataFrame) -> ColumnNames:
    """The fixations' ``names`` with ``text_id``'s note saying whether its
    texts came from the Words table (`adopt_reading_texts`), as ``fixations``
    holds them now — so a load, a restore and every ✏️ Edit dataset save,
    which may take them or put them back, all leave it true."""
    entry = names.source("text_id")
    if entry is None or entry.kind != GENERATED:
        return names
    note = entry.note.removesuffix(_ADOPTED_TEXT_NOTE)
    if TEXT_ID_FALLBACK in fixations.columns:
        note += _ADOPTED_TEXT_NOTE
    if note == entry.note:
        return names
    return ColumnNames({**names.entries, "text_id": SourceName((), GENERATED, note)})


def _as_text_ids(values: pd.Series, like: pd.Series) -> pd.Series:
    """``values`` in the dtype of the ``text_id`` column ``like`` when that is a
    string dtype, so swapping texts in and out does not change the column's
    dtype (or its fingerprint after a parquet round trip); else as they are."""
    dtype = like.dtype
    return values.astype(dtype) if isinstance(dtype, pd.StringDtype) else values


def _drop_adopted_texts(fixations: pd.DataFrame) -> pd.DataFrame:
    """``fixations`` with the texts `adopt_reading_texts` took from the Words
    table put back to the trial-id fallback they replaced."""
    if TEXT_ID_FALLBACK not in fixations.columns:
        return fixations
    fallback = fixations[TEXT_ID_FALLBACK]
    adopted = fallback.notna()
    fixations = fixations.drop(columns=[TEXT_ID_FALLBACK])
    if adopted.any():
        text = fixations["text_id"]
        fixations["text_id"] = _as_text_ids(
            text.astype(object).where(~adopted, fallback), text
        )
        if TEXT_ID_MAPPED in fixations.columns:
            mapped = fixations[TEXT_ID_MAPPED].fillna(False).astype(bool)
            fixations[TEXT_ID_MAPPED] = mapped & ~adopted
    return fixations


def adopt_reading_texts(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, bool]:
    """``fixations`` with each reading's text taken from the Words table, and
    whether they were.

    Only when the fixations map no Text ID (their ``text_id`` is the trial-id
    fallback) and the Words table does — a fixation report beside an
    interest-area report — so every view that reads texts off the fixations or
    the trial picker's rows (`text_column`) sees the texts the Words table
    names. All or nothing: every reading's words must name exactly one text,
    since `text_column` reads a table's texts as one column, and a reading left
    on its trial id would then pass for a text of that name. The fallback is
    kept in ``_text_id_fallback`` (`_drop_adopted_texts`). Keyed on participant
    and trial: run after the stimulus-level words are broadcast onto the
    readers."""
    key = ["participant_id", "trial_id"]
    needed = {*key, "text_id"}
    if (
        words.empty
        or fixations.empty
        or not needed <= set(words.columns)
        or not needed <= set(fixations.columns)
        or not _text_is_fallback(fixations)
    ):
        return fixations, False
    if TEXT_ID_MAPPED in words.columns:
        words = words[words[TEXT_ID_MAPPED].fillna(False).astype(bool)]
    elif _text_is_fallback(words):
        return fixations, False
    texts = words[[*key, "text_id"]].dropna().drop_duplicates()
    texts = texts.assign(**{c: _as_key(texts[c]) for c in key}).drop_duplicates()
    texts = texts[~texts.duplicated(key, keep=False)]
    if texts.empty:
        return fixations, False
    codes, readings = _group_key_codes(fixations, tuple(key))
    found = pd.MultiIndex.from_frame(texts[key]).get_indexer(readings)
    if (found < 0).any():
        return fixations, False
    fixations = fixations.copy()
    text = fixations["text_id"]
    fixations[TEXT_ID_FALLBACK] = text
    adopted = texts["text_id"].to_numpy(dtype=object)[found[codes]]
    fixations["text_id"] = _as_text_ids(pd.Series(adopted, index=fixations.index), text)
    fixations[TEXT_ID_MAPPED] = True
    return fixations, True


def _lookup(
    readings: pd.DataFrame,
    keys: pd.Series,
    table: pd.DataFrame,
    screen: list[Any],
    value: str = _STIMULUS_KEY,
) -> np.ndarray:
    """For each reading, ``table[value]`` where ``table["_key"]`` equals ``keys``.

    ``table`` is unique on ``_key`` + ``screen``; a left merge keeps the
    readings' order, so the result lines up with them (missing = no match).
    A blank screen id pairs with a blank one (pandas merges NaN keys
    together)."""
    probe = pd.DataFrame(
        {"_key": keys.to_numpy(), **{c: readings[c].to_numpy() for c in screen}}
    )
    hits = probe.merge(
        table[["_key", *screen, value]], on=["_key", *screen], how="left"
    )
    return hits[value].to_numpy()


def _plan_stimulus_join(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[StimulusJoin, pd.DataFrame, list[str]]:
    """The join, the fixations' distinct readings, and the reading key.

    Each reading's ``_STIMULUS_KEY`` is the Words table trial whose boxes it
    takes (missing when none): its exact trial id, else its ``BASE_TRIAL_ID``,
    else — only when the fixations map a real Text ID — its Text ID's one
    trial. Vectorised over *distinct* keys (one ``drop_duplicates`` per frame
    and one merge per route), so it costs the same on a million-row corpus as
    the broadcast."""
    screen = [SCREEN_ID] * (
        SCREEN_ID in words.columns and SCREEN_ID in fixations.columns
    )
    reading_key = ["participant_id", "trial_id", *screen]
    has_text = "text_id" in words.columns and "text_id" in fixations.columns
    # A fixations Text ID that is only its own trial id names no text, so it
    # can neither find a text's boxes nor contradict them; the Words table's
    # fallback text *is* its stimulus id, which a real reading Text ID can use.
    reading_text_real = has_text and not _text_is_fallback(fixations)
    aoi_text_real = has_text and not _text_is_fallback(words)
    extra = ["text_id"] * has_text + [BASE_TRIAL_ID] * (
        BASE_TRIAL_ID in fixations.columns
    )
    readings = fixations[reading_key + extra].drop_duplicates(reading_key)
    readings = readings.reset_index(drop=True)
    trials = words[["trial_id", *screen, *["text_id"] * has_text]]
    trials = trials.dropna(subset=["trial_id"]).drop_duplicates(["trial_id", *screen])
    trials = trials.assign(_key=_as_key(trials["trial_id"]))
    trials[_STIMULUS_KEY] = trials["_key"]

    stimulus = _by_trial_routes(readings, trials, screen)
    by_trial = int(pd.notna(stimulus).sum())

    ambiguous: tuple[str, ...] = ()
    ambiguous_readings = mismatches = 0
    mismatch_example = None
    texts = None
    if has_text:
        reading_text = _as_key(readings["text_id"])
        if reading_text_real and aoi_text_real:
            mismatches, mismatch_example = _text_mismatches(
                readings, reading_text, stimulus, trials, screen
            )
        if reading_text_real:
            ambiguous, texts, by_text_id = _text_id_route(
                words, readings, reading_text, screen
            )
            stimulus = np.where(pd.isna(stimulus), by_text_id, stimulus)
            if ambiguous:
                ambiguous_readings = int(
                    (pd.isna(stimulus) & reading_text.isin(ambiguous).to_numpy()).sum()
                )
    matched = int(pd.notna(stimulus).sum())

    missing_screen_readings = 0
    missing_screens: tuple[str, ...] = ()
    if screen and matched < len(readings):
        missing_screen_readings, missing_screens, ambiguous_readings = (
            _missing_screen_readings(
                readings,
                stimulus,
                trials,
                texts=texts,
                ambiguous=ambiguous,
                ambiguous_readings=ambiguous_readings,
            )
        )
    join = StimulusJoin(
        readings=len(readings),
        by_trial=by_trial,
        by_text=matched - by_trial,
        ambiguous_texts=ambiguous,
        ambiguous_readings=ambiguous_readings,
        missing_screen_readings=missing_screen_readings,
        missing_screens=missing_screens,
        text_mismatches=mismatches,
        mismatch_example=mismatch_example,
        multipart=bool(screen),
    )
    readings[_STIMULUS_KEY] = stimulus
    return join, readings, reading_key


def _by_trial_routes(
    readings: pd.DataFrame, table: pd.DataFrame, on_screen: list[Any]
) -> np.ndarray:
    """Each reading's stimulus key in ``table`` by its trial id, else by the
    trial id a repeat was recorded under."""
    found = _lookup(readings, _as_key(readings["trial_id"]), table, on_screen)
    if BASE_TRIAL_ID in readings.columns:
        # A legacy recording may store an explicit reference to its source trial.
        base = _lookup(readings, _as_key(readings[BASE_TRIAL_ID]), table, on_screen)
        found = np.where(pd.isna(found), base, found)
    return found


def _text_mismatches(
    readings: pd.DataFrame,
    reading_text: pd.Series,
    stimulus: np.ndarray,
    trials: pd.DataFrame,
    screen: list[str],
) -> tuple[int, tuple[str, str] | None]:
    """How many readings matched by trial id name another Text ID than the
    Words trial they matched, and the first such pair (reading's, words')."""
    # An exact trial-id match always stands (a Text ID mapped at another
    # grain, or on one side only, must never move a reading's boxes);
    # when both tables name real texts and they disagree, say so.
    matched_text = _lookup(
        readings,
        pd.Series(stimulus),
        trials.assign(_text=_as_key(trials["text_id"])),
        screen,
        value="_text",
    )
    disagree = (
        pd.notna(stimulus)
        & pd.notna(matched_text)
        & reading_text.notna().to_numpy()
        & (matched_text != reading_text.to_numpy())
    )
    mismatches = int(disagree.sum())
    mismatch_example = None
    if mismatches:
        i = int(np.flatnonzero(disagree)[0])
        mismatch_example = (str(reading_text.iloc[i]), str(matched_text[i]))
    return mismatches, mismatch_example


def _text_id_route(
    words: pd.DataFrame,
    readings: pd.DataFrame,
    reading_text: pd.Series,
    screen: list[str],
) -> tuple[tuple[str, ...], pd.DataFrame, np.ndarray]:
    """The Text IDs the Words table gives to several trials, the table of
    Text IDs that name one, and each reading's stimulus key by its Text ID."""
    text_key = ["text_id", *screen]
    # A Text ID stands in for the trial only where it names one set of
    # boxes: one the Words table gives to several of its trials (two
    # versions of a paragraph, an article id over paragraph boxes) would
    # hand a reading all of them. Only those texts are left out.
    per_text = words[[*text_key, "trial_id"]]
    per_text = per_text.dropna(subset=["text_id", "trial_id"]).drop_duplicates()
    shared = per_text.duplicated(text_key, keep=False)
    ambiguous = tuple(sorted(per_text.loc[shared, "text_id"].astype(str).unique()))
    chosen = per_text[~shared]
    texts = pd.DataFrame(
        {
            "_key": _as_key(chosen["text_id"]).to_numpy(),
            **{c: chosen[c].to_numpy() for c in screen},
            _STIMULUS_KEY: _as_key(chosen["trial_id"]).to_numpy(),
        }
    )
    return ambiguous, texts, _lookup(readings, reading_text, texts, screen)


def _missing_screen_readings(
    readings: pd.DataFrame,
    stimulus: np.ndarray,
    trials: pd.DataFrame,
    *,
    texts: pd.DataFrame | None,
    ambiguous: tuple[str, ...],
    ambiguous_readings: int,
) -> tuple[int, tuple[str, ...], int]:
    """How many unmatched readings match an AOI trial on another screen, those
    readings' screens, and the ambiguous-text readings left once they are
    counted apart."""
    # Matched an AOI trial, just not on this screen: say which screen.
    anywhere = _by_trial_routes(readings, trials.drop_duplicates(["trial_id"]), [])
    if texts is not None:
        anywhere = np.where(
            pd.isna(anywhere),
            _lookup(
                readings,
                _as_key(readings["text_id"]),
                texts.drop_duplicates(["_key"]),
                [],
            ),
            anywhere,
        )
    missing = pd.isna(stimulus) & pd.notna(anywhere)
    missing_screen_readings = int(missing.sum())
    missing_screens = tuple(
        dict.fromkeys(str(s) for s in readings.loc[missing, SCREEN_ID])
    )
    if ambiguous_readings:
        ambiguous_readings = int(
            (
                pd.isna(stimulus)
                & ~missing
                & _as_key(readings["text_id"]).isin(ambiguous).to_numpy()
            ).sum()
        )
    return missing_screen_readings, missing_screens, ambiguous_readings


def _broadcast_stimulus_words(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, StimulusJoin | None]:
    """:func:`broadcast_stimulus_words`, plus the join it made (``None`` when
    it made none: per-reader words, or nothing to broadcast against)."""
    if STIMULUS_WORDS_FLAG not in words.columns:
        return words, None
    if words.empty or fixations.empty:
        words = words.drop(columns=[STIMULUS_WORDS_FLAG])
        # No fixations to broadcast across (e.g. a words-only dataset): there's a
        # single anonymous reader, so give the placeholder a real synthetic id.
        if not words.empty:
            words = words.copy()
            words["participant_id"] = SYNTHETIC_PARTICIPANT
            words[ANONYMOUS_READER] = True
        return words, None
    join, readings, reading_key = _plan_stimulus_join(words, fixations)
    if join.key is None:
        raise StimulusJoinError(join.problem())
    if join.needs_warning:
        # The API and the CLI have no page to put this on, and a script would
        # otherwise get readings with no boxes, or boxes whose Text ID
        # disagrees with the reading's, without a word.
        warnings.warn(join.describe(), StimulusJoinWarning, stacklevel=4)
    else:
        _LOGGER.info(join.describe())
    screen = reading_key[2:]
    on = [_STIMULUS_KEY, *screen]
    # The Words table supplies the boxes (and its own Text ID); the reading
    # supplies its identity — the Words table's trial id is the stimulus', not
    # the reading's, and it stays on each copy as `_aoi_trial_id`.
    stimulus = words.drop(
        columns=[c for c in (STIMULUS_WORDS_FLAG, AOI_TRIAL_ID) if c in words]
        + ["participant_id"]
    ).rename(columns={"trial_id": _STIMULUS_KEY})
    # Only the key must be present: a blank screen pairs with a blank screen.
    stimulus = stimulus.dropna(subset=[_STIMULUS_KEY])
    stimulus[_STIMULUS_KEY] = stimulus[_STIMULUS_KEY].astype(str)
    pairs = readings[[*reading_key, _STIMULUS_KEY]].dropna(subset=[_STIMULUS_KEY])
    pairs = pairs.assign(
        participant_id=pairs["participant_id"].astype(str),
        trial_id=pairs["trial_id"].astype(str),
    )
    out = stimulus.merge(pairs, on=on, how="inner").rename(
        columns={_STIMULUS_KEY: AOI_TRIAL_ID}
    )
    if "unique_trial_id" in out.columns:
        # The reading's id *is* its unique trial id.
        out["unique_trial_id"] = out["trial_id"]
    if anonymous_recording(fixations):
        out[ANONYMOUS_READER] = True
    return out, join


def broadcast_stimulus_words(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> pd.DataFrame:
    """Give every reading its own copy of the stimulus-level boxes of its text.

    Datasets like PoTeC ship Words tables per *text* (no participant
    column) while fixations are per participant × text. After normalization,
    such words carry the ``_stimulus_words`` flag; this gives each reading —
    each ``(participant_id, trial_id[, screen_id])`` of the fixations — the
    boxes of the Words table's trial it belongs to, stamped with that reading's
    own ids (the AOI trial it came from kept as ``_aoi_trial_id``), so
    downstream (participant, trial) filtering works unchanged. Words for texts
    nobody read are dropped.

    One rule, per reading, whatever the trial ids look like. A reading
    takes the boxes of the first AOI trial it finds by its own trial id (ids
    shared across readers), by the explicit legacy base trial id
    (``_base_trial_id``), or by its **Text ID** (trial ids that embed
    the reader). The Text-ID route needs a real fixations Text ID (mapped, not
    the trial-id fallback — ``_text_id_mapped``), and never uses one the AOI
    table gives to several trials. A trial-id match always stands; mapped Text
    IDs that disagree with it are counted and warned about, never redirected.
    When no reading finds any it raises :class:`StimulusJoinError` rather than
    return a dataset without them, and when only some do it warns
    (:class:`StimulusJoinWarning`). One vectorised merge — it runs on
    million-row corpora.

    No-op for ordinary per-participant word tables. With no fixations to
    broadcast across (a words-only dataset) the rows get the synthetic reader."""
    return _broadcast_stimulus_words(words, fixations)[0]


def _box_centers(
    words: pd.DataFrame,
    bounds: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
) -> tuple[np.ndarray, np.ndarray]:
    """Choose an actual central rectangle when a word spans a gap."""
    from ..analysis.measures import word_box_rectangles

    if "word_rectangles" not in words:
        x0, y0, x1, y1 = bounds
        return (x0 + x1) / 2, (y0 + y1) / 2
    (left, top, right, bottom), owners = word_box_rectangles(words)
    counts = np.bincount(owners)
    middle = np.cumsum(counts, dtype=np.int64) - 1 - counts // 2
    return (left[middle] + right[middle]) / 2, (top[middle] + bottom[middle]) / 2


def fill_fixation_xy_from_words(
    fixations: pd.DataFrame, words: pd.DataFrame
) -> pd.DataFrame:
    """Fill missing fixation coordinates from the fixated word's box center.

    AOI-sequence datasets record *which* word/character each fixation landed
    on but not the pixel position. When normalized fixations have NaN x/y and
    a ``word_id``, place them at the center of the matching word box (keyed by
    participant_id + trial_id + word_id). Fixations whose word_id matches no
    box keep NaN coordinates. Rows that already have coordinates are left
    untouched.

    A missing key is no key: pandas joins NaN to NaN, so a fixation with no
    ``word_id`` — a blank Word ID, or a text one that names no word of its
    trial — would land on the first box that has none either, and a table of
    such fixations would put every one of them on one word. Rows missing any
    key are left out on both sides, so they keep NaN coordinates. Text Word
    IDs have their numbers by now (:func:`match_text_word_ids`)."""
    if fixations.empty or words.empty:
        return fixations
    missing = fixations["x"].isna() | fixations["y"].isna()
    if not missing.any() or "word_id" not in fixations.columns:
        return fixations
    keys = grouping_columns(words, include_word=True)
    fill = (missing & fixations[keys].notna().all(axis=1)).to_numpy()
    if not fill.any():
        return fixations
    from ..analysis.measures import (
        word_box_bounds,
        word_char_advance,
        word_char_counts,
        word_glyph_span,
    )

    # The interest area's own centre, which is inside the box the
    # assignment will then test it against.
    x0, y0, x1, y1 = word_box_bounds(words)
    centers = words[keys].copy()
    centers["_word_cx"], centers["_word_cy"] = _box_centers(words, (x0, y0, x1, y1))
    centers["_word_x0"] = x0
    centers["_word_x1"] = x1
    centers["_word_y0"] = y0
    centers["_word_y1"] = y1
    if LANDING_LETTER in fixations.columns and "text" in words.columns:
        letters = word_char_counts(words)
        centers["_glyph_start"] = word_glyph_span(words)[0]
        centers["_advance"] = word_char_advance(words, chars=letters)
        centers["_letters"] = letters
        centers["_rtl"] = (
            words["right_to_left"].fillna(False).astype(bool).to_numpy()
            if "right_to_left" in words.columns
            else False
        )
    centers = centers.dropna(subset=keys).drop_duplicates(keys)
    merged = fixations[keys].merge(centers, on=keys, how="left")
    x = merged["_word_cx"].to_numpy(dtype=float)
    within = _within_word_x(fixations, merged)
    if within is not None:
        placed, fell_back = within
        x = np.where(np.isnan(placed), x, placed)
        fell_back &= fill & fixations["x"].isna().to_numpy() & np.isfinite(x)
        if fell_back.any():
            n = int(fell_back.sum())
            warnings.warn(
                f"Fixations: {n} fixation{'s' if n != 1 else ''} with a within-word "
                "position that is blank or outside its word "
                f"{'were' if n != 1 else 'was'} placed at the word's center.",
                UserWarning,
                stacklevel=3,
            )
    fixations = fixations.copy()
    # A centre can be fractional, and an axis read as whole numbers (or as
    # float32) cannot hold it: positions written here are float64.
    fixations[["x", "y"]] = fixations[["x", "y"]].astype("float64")
    for axis, values in (("x", x), ("y", merged["_word_cy"].to_numpy())):
        placed = fill & fixations[axis].isna().to_numpy() & np.isfinite(values)
        if placed.any():
            _mark_placement(fixations, PLACED_COORDINATES[axis], placed)
            fixations.loc[placed, axis] = values[placed]
            if axis == "x" and within is not None:
                _mark_placement(
                    fixations, PLACED_FROM_LANDING, placed & np.isfinite(within[0])
                )
    return fixations


def _mark_placement(frame: pd.DataFrame, flag: str, rows: np.ndarray) -> None:
    """Keep the provenance of earlier placements when filling another axis."""
    if flag not in frame:
        frame[flag] = False
    frame.loc[rows, flag] = True


def landing_fixations(frame: pd.DataFrame) -> pd.DataFrame:
    """Exclude display-only box centres, retaining measured axes and supplied landings."""
    axes = {}
    for axis, flag in PLACED_COORDINATES.items():
        if flag not in frame or axis not in frame:
            continue
        centre = frame[flag].fillna(False).astype(bool)
        if axis == "x" and PLACED_FROM_LANDING in frame:
            centre &= ~frame[PLACED_FROM_LANDING].fillna(False).astype(bool)
        axes[axis] = frame[axis].mask(centre)
    return frame.assign(**axes) if axes else frame


#: The within-word positions a fixation table can give for fixations placed
#: by their Word ID alone: the landing letter (1 = the word's first letter, in
#: reading order) and the offset in px from the box's left edge.
LANDING_LETTER = "landing_letter"
LANDING_OFFSET = "landing_offset_px"


def _within_word_x(
    fixations: pd.DataFrame, boxes: pd.DataFrame
) -> tuple[np.ndarray, np.ndarray] | None:
    """Each fixation's x within its word box, from the within-word column it
    carries (``NaN`` where it gives none it can use), and which rows gave one
    that is blank or outside the word; ``None`` when it carries neither.

    A letter is placed at its centre on the word's glyph run
    (``measures.word_glyph_span``), counted from the right on an RTL word; an
    offset is read from the box's left edge. With both mapped, the letter is
    used."""
    from ..analysis.measures import word_box_contains

    if LANDING_LETTER in fixations.columns:
        letter = pd.to_numeric(fixations[LANDING_LETTER], errors="coerce").to_numpy(
            dtype=float
        )
        if "_letters" not in boxes.columns:
            # Words without their text have no letters to count.
            return np.full(len(boxes), np.nan), np.ones(len(boxes), dtype=bool)
        letters = boxes["_letters"].to_numpy(dtype=float)
        advance = boxes["_advance"].to_numpy(dtype=float)
        start = boxes["_glyph_start"].to_numpy(dtype=float)
        rtl = boxes["_rtl"].fillna(False).to_numpy(dtype=bool)
        into = (letter - 0.5) * advance
        x = np.where(rtl, start + letters * advance - into, start + into)
        usable = (letter >= 1) & (letter <= letters) & np.isfinite(x)
    elif LANDING_OFFSET in fixations.columns:
        offset = pd.to_numeric(fixations[LANDING_OFFSET], errors="coerce").to_numpy(
            dtype=float
        )
        x0, y0, x1, y1, cy = (
            boxes[c].to_numpy(dtype=float)
            for c in ("_word_x0", "_word_y0", "_word_x1", "_word_y1", "_word_cy")
        )
        x = x0 + offset
        usable = word_box_contains(x, cy, (x0, y0, x1, y1))
    else:
        return None
    return np.where(usable, x, np.nan), ~usable


#: How the column-name map says a Word ID read as text was numbered
#: (`column_names.ColumnNames.with_rewrites`): the rewrite names
#: :data:`~scanpath_studio.shared.constants.WORD_KEY`, which takes the Word ID
#: column's name, and ``word_id`` becomes the app's number.
WORD_KEY_NUMBERED = {
    "words": ", numbered by its order in the text",
    "fixations": ", numbered as the Words table numbers it",
    # Text ids against a Words table of numbers (or none) name no word.
    "unmatched": ", not used: the Words table has no text Word IDs",
}
#: The rewrite of the fixations' ``word_id`` when :func:`match_text_word_ids`
#: sets numeric fixation ids aside against a Words table of text ids.
WORD_IDS_SET_ASIDE = (
    "fixations",
    "word_id",
    ", set aside: the Words table's Word IDs are text",
)


def word_ids_set_aside(rewrites: Iterable[Rewrite] | None) -> bool:
    """Whether a load's rewrites say it set numeric fixation Word IDs aside
    (:data:`WORD_IDS_SET_ASIDE`) — what the add-dataset wizard reads, since
    the harmonized frame no longer holds them."""
    return WORD_IDS_SET_ASIDE in tuple(rewrites or ())


def _text_keyed(frame: pd.DataFrame | None) -> bool:
    """Whether ``frame``'s Word IDs were read as text (:func:`read_word_ids`)."""
    return (
        isinstance(frame, pd.DataFrame)
        and WORD_KEY in frame.columns
        and bool(frame[WORD_KEY].notna().any())
    )


def _mixed_word_keys(frame: pd.DataFrame) -> bool:
    """Whether text keys also contain numeric spellings."""
    return bool(_to_number(frame[WORD_KEY].dropna().drop_duplicates()).notna().any())


def _use_position_keys(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """Keep literal matches when the Words table supplies a separate order."""
    if "word_id" not in fixations or (
        "word_order" not in words and not _mixed_word_keys(words)
    ):
        return fixations
    raw = fixations.get(SOURCE_WORD_ID, fixations["word_id"])
    _, spellings = read_word_ids(raw, as_keys=True)
    if spellings is None or not spellings.notna().any():
        return fixations
    return fixations.assign(**{WORD_KEY: spellings})


def match_text_word_ids(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, tuple[Rewrite, ...]]:
    """Give each fixation with a text Word ID the number its word has.

    A text Word ID is a key. A fixation's ``word_id`` is the number
    :func:`normalize` gave the word with exactly that key in the same
    trial (and screen) — never a near spelling — so a key its trial does not
    list leaves the fixation on no word, as a numeric id that names no box
    does. The fixation keeps its key.

    A number is never matched to a text id, nor a text id to a number: either
    would be a guess. Text ids in the fixations against numeric ones in the
    Words table name no word. Numeric fixation ids against a Words table of
    text ids are set aside (``word_id`` blank), since read against the words'
    numbers they would name positions they never meant; with X and Y, each of
    those fixations is matched to the box it falls in instead
    (``measures.assign_fixations_to_words``).

    Also returns the :data:`Rewrite` entries for the column-name map: each
    table whose Word IDs are text, and fixation ids set aside.
    """
    rewrites: list[Rewrite] = []
    words_text, fixations_text = _text_keyed(words), _text_keyed(fixations)
    if words_text:
        rewrites.append(("words", WORD_KEY, WORD_KEY_NUMBERED["words"]))
    if words_text and not fixations_text:
        fixations = _use_position_keys(words, fixations)
        fixations_text = _text_keyed(fixations)
    if fixations_text:
        how = WORD_KEY_NUMBERED["fixations" if words_text else "unmatched"]
        rewrites.append(("fixations", WORD_KEY, how))
    if fixations.empty or "word_id" not in fixations.columns:
        return fixations, tuple(rewrites)
    if (
        fixations_text
        and not words_text
        and "word_id" in words
        and _mixed_word_keys(fixations)
    ):
        # Match only literal keys. A mixed fixation column may include
        # unknown text alongside IDs present in a numeric word vocabulary.
        words = words.copy(deep=False)
        raw = words.get(SOURCE_WORD_ID, words["word_id"])
        words[WORD_KEY] = (
            raw.astype(str).str.strip() if SOURCE_WORD_ID in words else stable_id(raw)
        ).where(words["word_id"].notna())
        words_text = True
    if fixations_text:
        number = np.full(len(fixations), np.nan)
        keys = grouping_columns(fixations)
        if words_text and keys == grouping_columns(words):
            on = [*keys, WORD_KEY]
            # Missing keys dropped first: pandas joins NaN to NaN.
            lookup = words.loc[
                words[WORD_KEY].notna() & words["word_id"].notna(),
                [*on, "word_id"],
            ].drop_duplicates(on)
            known = fixations[WORD_KEY].notna().to_numpy()
            merged = fixations.loc[known, on].merge(lookup, on=on, how="left")
            number[known] = merged["word_id"].to_numpy(dtype=float)
        fixations = fixations.copy()
        fixations["word_id"] = number
        if not words_text:
            # An incompatible text key cannot identify a numbered word.
            # The source's blank keys still mean that no word was assigned.
            fixations.loc[fixations[WORD_KEY].notna(), FIX_WORD_ID_MAPPED] = False
    elif words_text and fixations["word_id"].notna().any():
        fixations = fixations.copy()
        fixations.loc[fixations["word_id"].notna(), FIX_WORD_ID_MAPPED] = False
        fixations["word_id"] = np.nan
        rewrites.append(WORD_IDS_SET_ASIDE)
    return fixations, tuple(rewrites)


def _key_examples(values: pd.Series, limit: int = 2) -> str:
    """``'w1', 'w2'`` — a few distinct ids, quoted, for a message. Only those
    few are turned into text, not the column."""
    shown = pd.unique(pd.Series(values).dropna().to_numpy())[:limit]
    return ", ".join(f"'{v}'" for v in shown)


def position_summary(fixations: pd.DataFrame, *, imported: bool = True) -> str | None:
    """Count drawable rows after harmonization, including word-center placements."""
    if fixations.empty:
        return None
    count = 0
    if {"x", "y"} <= set(fixations):
        count = int(
            (
                (fixations["x"].abs() <= DRAWABLE_PX_LIMIT)
                & (fixations["y"].abs() <= DRAWABLE_PX_LIMIT)
            ).sum()
        )
    if count == len(fixations):
        return None
    noun = "fixation" if len(fixations) == 1 else "fixations"
    verb = "has" if count == 1 else "have"
    return f"{len(fixations):,} {noun}{' imported' if imported else ''} · {count:,} {verb} usable positions"


def _positioned(fixations: pd.DataFrame) -> pd.Series:
    """The fixations that have an X and a Y."""
    if not {"x", "y"} <= set(fixations.columns):
        return pd.Series(False, index=fixations.index)
    return fixations["x"].notna() & fixations["y"].notna()


_UNPLACED_TAIL = (
    " Without X and Y, a fixation is placed at the center of the word box its "
    "Word ID names, so none of these fixations can be placed. Map the "
    "fixations' X and Y, or use the same Word IDs in both tables."
)


def unplaced_fixations_issue(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    set_aside: bool = False,
    table: str = "Fixations",
) -> str | None:
    """The :class:`UnplacedFixationsError` message for a harmonized pair.

    ``None`` unless text Word IDs are involved — the fixations', or the Words
    table's against numeric fixation ids :func:`match_text_word_ids` set aside
    (``set_aside``) — and not one fixation has a position. Numeric ids on both
    sides are never refused here.
    """
    fixations_text = _text_keyed(fixations)
    if not (fixations_text or set_aside):
        return None
    if fixations.empty or _positioned(fixations).any():
        return None
    words_text = _text_keyed(words)
    if fixations_text:
        ids = _key_examples(fixations[WORD_KEY])
        if words_text:
            said = (
                f"{table}: no fixation's Word ID (e.g. {ids}) names a word of its "
                "trial in the Words table (its Word IDs are e.g. "
                f"{_key_examples(words[WORD_KEY])})."
            )
        elif words is None or words.empty:
            said = (
                f"{table}: the Word IDs are text (e.g. {ids}), and there is no "
                "Words table to find them in."
            )
        else:
            said = (
                f"{table}: the Word IDs are text (e.g. {ids}), but the Words "
                "table's are numbers, and a text ID never names a numbered word."
            )
        return said + _UNPLACED_TAIL
    if set_aside and words_text:
        return (
            f"{table}: the Word IDs are numbers, but the Words table's are text "
            f"(e.g. {_key_examples(words[WORD_KEY])}), and a number never names "
            "a word that has a text ID." + _UNPLACED_TAIL
        )
    return None


def text_word_id_issues(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    set_aside: bool = False,
    table: str = "Fixations",
) -> list[str]:
    """Warnings about a harmonized pair's text Word IDs, for the load to say.

    Fixations whose text id names no word of their trial — a misspelling, or
    ids the Words table does not share — and Word IDs of one kind against a
    Words table of the other: text ids against numbers, or numeric ids set
    aside against text ones (``set_aside``: :func:`word_ids_set_aside` of the
    load's rewrites, the same answer the load warned on). Each line says what
    became of those fixations; a pair :func:`unplaced_fixations_issue`
    refuses gets that error instead.
    """
    if fixations is None or fixations.empty:
        return []
    words_text, fixations_text = _text_keyed(words), _text_keyed(fixations)
    issues: list[str] = []
    if fixations_text and not words_text and not _mixed_word_keys(fixations):
        if words is not None and not words.empty and _positioned(fixations).any():
            issues.append(
                f"{table}: the Word IDs are text (e.g. "
                f"{_key_examples(fixations[WORD_KEY])}), but the Words table's are "
                "numbers, and a text ID never names a numbered word, so they are "
                "not used: each fixation is matched to the word box it falls in "
                "instead."
            )
    elif fixations_text:
        keyed = fixations[WORD_KEY].notna()
        unmatched = keyed & fixations["word_id"].isna()
        if unmatched.any():
            count, total = int(unmatched.sum()), int(keyed.sum())
            one = count == 1
            examples = _key_examples(fixations.loc[unmatched, WORD_KEY])
            line = (
                f"{table}: {count:,} of {total:,} Word IDs "
                + ("names no word of its" if one else "name no word of their")
                + f" trial in the Words table (e.g. {examples}), so "
                + ("that fixation is" if one else "those fixations are")
                + " on no word"
            )
            positioned = _positioned(fixations[unmatched])
            if not positioned.any():
                line += ", and left off the plot"
            elif not positioned.all():
                line += ", and those without X and Y are left off the plot"
            issues.append(line + ". Check that both tables spell them the same way.")
    elif set_aside and words_text and _positioned(fixations).any():
        issues.append(
            f"{table}: the Word IDs are numbers, but the Words table's are text "
            f"(e.g. {_key_examples(words[WORD_KEY])}), and a number never names a "
            "word that has a text ID, so they are not used: each fixation is "
            "matched to the word box it falls in instead."
        )
    return issues


def anonymous_recording(frame: pd.DataFrame) -> bool:
    """Only an omitted participant mapping makes the recording anonymous."""
    return ANONYMOUS_READER in frame and bool(
        frame[ANONYMOUS_READER].fillna(False).all()
    )


def participant_placeholders(*frames: pd.DataFrame) -> frozenset[str]:
    """A literal participant named (all) counts like every other supplied ID."""
    for frame in frames:
        if (
            "participant_id" in frame
            and not anonymous_recording(frame)
            and SYNTHETIC_PARTICIPANT in frame["participant_id"].unique()
        ):
            return frozenset({STIMULUS_PARTICIPANT})
    return PLACEHOLDER_PARTICIPANTS


def _reconcile_participant_asymmetry(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> pd.DataFrame:
    """Anonymous fixations can use a single unambiguous layout per trial."""
    if (
        words.empty
        or fixations.empty
        or "participant_id" not in words
        or not anonymous_recording(fixations)
        or anonymous_recording(words)
    ):
        return words
    # Only collapse genuine copies. Reader-specific values cannot be attributed
    # to a recording whose participant was never supplied.
    shared = words.assign(participant_id=SYNTHETIC_PARTICIPANT)
    if words["participant_id"].nunique() > 1:
        shared = shared.drop_duplicates()
        if shared.duplicated(grouping_columns(shared, include_word=True)).any():
            raise StimulusJoinError(
                "The Words table has different rows for the same word across readers. "
                "Map Participant ID in Fixations or provide one shared Words table."
            )
    return shared.assign(**{ANONYMOUS_READER: True})


def _key_frame(frame: pd.DataFrame, ids: pd.Series) -> pd.DataFrame:
    """``(participant_id, trial_id, _id)`` view of ``frame``, aligned to ``ids``.

    ``ids`` is a NaN-dropped numeric word-id series taken from ``frame``, so the
    id columns are re-indexed onto its (subset) index.
    """
    data = {
        column: frame[column].reindex(ids.index) for column in grouping_columns(frame)
    }
    data["_id"] = ids
    return pd.DataFrame(data)


def detect_word_id_offset(words: pd.DataFrame, fixations: pd.DataFrame) -> int:
    """Detect a 1-based fixation ``word_id`` against 0-based word boxes.

    Some exports number the fixation report's word column ``1..N``
    while the Words table numbers its rows
    ``0..N-1``, so every fixation's pre-assigned ``word_id`` points at the *next*
    word. ``measures.assign_fixations_to_words`` keeps existing ids, so the
    computed reading measures then attach to the wrong words.

    Returns the offset to **subtract** from the fixation word ids: ``1`` when the
    shift is unambiguous, ``0`` (by far the common case) otherwise. A false
    positive silently corrupts a correct dataset, so the test is deliberately
    strict — every condition below must hold across the whole dataset:

    * both frames carry whole-number ``word_id`` values,
    * the words ids start at ``0`` and the fixation ids start at ``1``,
    * *every* trial present in both frames has 0-based, gap-free word ids and no
      fixation id below ``1`` or more than one past its last word, and
    * at least one trial actually overflows by exactly one
      (``max fixation id == max word id + 1``) — without that there is no
      evidence of a shift, just a reader who never looked at the first word.
    """
    found = _shifted_word_ids(words, fixations)
    if found is None:
        return 0
    keys, w_ids, f_ids = found
    # Project onto (keys + id) rather than .assign()-ing onto the source frames:
    # the OneStop words/fixations tables are wide, and this runs on every load.
    w_stats = (
        _key_frame(words, w_ids)
        .groupby(keys, sort=False)["_id"]
        .agg(["min", "max", "nunique"])
    )
    f_stats = (
        _key_frame(fixations, f_ids)
        .groupby(keys, sort=False)["_id"]
        .agg(["min", "max"])
    )
    joined = w_stats.join(f_stats, how="inner", suffixes=("_w", "_f"))
    if joined.empty:
        return 0
    zero_based = joined["min_w"] == 0
    gap_free = joined["nunique"] == joined["max_w"] + 1
    in_range = joined["min_f"] >= 1
    overflow = joined["max_f"] == joined["max_w"] + 1
    runaway = joined["max_f"] > joined["max_w"] + 1
    if not (zero_based.all() and gap_free.all() and in_range.all()):
        return 0
    if runaway.any() or not overflow.any():
        return 0
    return 1


def _shifted_word_ids(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[list[str], pd.Series, pd.Series] | None:
    """The grouping keys and the numeric words and fixation word ids, when both
    frames carry whole-number ids starting at ``0`` and ``1`` under the same
    keys — the dataset-wide conditions of :func:`detect_word_id_offset`;
    ``None`` otherwise."""
    if words is None or fixations is None or words.empty or fixations.empty:
        return None
    keys = grouping_columns(words)
    if keys != grouping_columns(fixations):
        return None
    needed = set(keys) | {"word_id"}
    if not needed.issubset(words.columns) or not needed.issubset(fixations.columns):
        return None
    w_ids = pd.to_numeric(words["word_id"], errors="coerce").dropna()
    f_ids = pd.to_numeric(fixations["word_id"], errors="coerce").dropna()
    if w_ids.empty or f_ids.empty:
        return None
    # Fractional ids (character-level indices, say) aren't a word numbering we
    # can reason about.
    if (
        not (w_ids % 1 == 0).all()
        or not (f_ids % 1 == 0).all()
        or float(w_ids.min()) != 0.0
        or float(f_ids.min()) != 1.0
    ):
        return None
    return keys, w_ids, f_ids


def correct_word_id_offset(
    words: pd.DataFrame, fixations: pd.DataFrame, *, offset: int | None = None
) -> pd.DataFrame:
    """Shift fixation ``word_id`` back onto the words table when it's 1-based.

    No-op unless :func:`detect_word_id_offset` finds an unambiguous shift.
    Renumbering someone's ids is never silent — it's logged at INFO, which
    `debug_log.install_log_capture` surfaces in the in-app 🐛 Debug panel. Not a
    `st.warning`, and not a WARNING either: the bundled demo corpus trips this
    on *every* load, so a banner would be permanent furniture on the landing
    view, and a WARNING would be the first line `render --sample`,
    `load_sample_data()` and the README quickstart print to a new user's
    terminal — about a correction that needs nothing from them.

    ``offset`` is :func:`detect_word_id_offset`'s answer when the caller
    already asked it (as :func:`harmonize_frames_reporting` does).
    """
    if offset is None:
        offset = detect_word_id_offset(words, fixations)
    if not offset:
        return fixations
    fixations = fixations.copy()
    if SOURCE_WORD_ID not in fixations:
        fixations[SOURCE_WORD_ID] = fixations["word_id"]
    fixations["word_id"] = pd.to_numeric(fixations["word_id"], errors="coerce") - offset
    _LOGGER.info(
        "The fixation report's word ids are numbered from 1 while the word "
        "boxes are numbered from 0, so every fixation pointed at the next word. "
        "Shifted the fixation word ids down by %d to line the two tables up.",
        offset,
    )
    return fixations


def _pad_ids(frame: pd.DataFrame, column: str, mapping: dict[str, Any]) -> pd.DataFrame:
    """``frame`` with ``column`` respelled by a zero-padding ``mapping``.

    Padding a trial id also pads what was copied from it: a repeat's
    ``_base_trial_id``, and a fallback ``text_id`` (no Text ID mapped, so it
    *is* the trial id) — left at "7" beside a trial "007" it would read as a
    real Text ID of its own."""
    frame = frame.copy()
    original = f"_unmatched_{column}"
    if original not in frame:
        frame[original] = frame[column]
    if column == "trial_id":
        if "text_id" in frame.columns:
            copied = _as_key(frame["text_id"]) == _as_key(frame["trial_id"])
            if TEXT_ID_MAPPED in frame.columns:
                copied &= ~frame[TEXT_ID_MAPPED].fillna(False).astype(bool)
            frame.loc[copied, "text_id"] = frame.loc[copied, "text_id"].replace(mapping)
        if BASE_TRIAL_ID in frame.columns:
            # A repeat is joined by the id it was suffixed from.
            frame[BASE_TRIAL_ID] = frame[BASE_TRIAL_ID].replace(mapping)
    frame[column] = frame[column].replace(mapping)
    return frame


def _restore_zero_padding(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    padded: list[tuple[str, str]] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Spell a zero-padded id the same way in both frames.

    When a CSV reads ``007`` as 7 while a Parquet table keeps "007", the two
    tables share no participant — every fixation draws over no text. When
    padding is the only difference (:func:`zero_padding_map`), the side that
    lost its zeros is given them back, and the rename is logged — and recorded
    in ``padded`` as ``(table, column)`` when given.
    """
    if words.empty or fixations.empty:
        return words, fixations
    columns = ["trial_id", "text_id"]
    if STIMULUS_WORDS_FLAG not in words.columns:
        columns.insert(0, "participant_id")
    for column in columns:
        if column not in words.columns or column not in fixations.columns:
            continue
        w_ids, f_ids = words[column].unique(), fixations[column].unique()
        for frame_name, ids, reference in (
            ("words", w_ids, f_ids),
            ("fixations", f_ids, w_ids),
        ):
            mapping = zero_padding_map(ids, reference)
            if not mapping:
                continue
            if frame_name == "words":
                words = _pad_ids(words, column, mapping)
            else:
                fixations = _pad_ids(fixations, column, mapping)
            if padded is not None:
                padded.append((frame_name, column))
            _LOGGER.info(
                "The %s table spelled %d %s value(s) without the zero-padding "
                "the other table uses (e.g. %r for %r); matched them up.",
                frame_name,
                len(mapping),
                column,
                *next(iter(mapping.items()))[::-1],
            )
            break
    return words, fixations


def _screen_order_derived(frame: pd.DataFrame) -> bool:
    """Whether every screen number in ``frame`` was derived, not mapped."""
    if SCREEN_ORDER_DERIVED not in frame.columns:
        return False
    return bool(frame[SCREEN_ORDER_DERIVED].fillna(False).astype(bool).all())


def _renumber_screens_like(
    target: pd.DataFrame, reference: pd.DataFrame
) -> pd.DataFrame:
    """``target`` with each screen numbered as ``reference`` numbers it.

    A screen ``reference`` lacks comes after the reading's last one, in the
    order ``target`` gave it."""
    part_key = [*PARENT_KEY, SCREEN_ID]
    ref = (
        reference[[*part_key, SCREEN_INDEX]]
        .drop_duplicates(part_key)
        .rename(columns={SCREEN_INDEX: "_ref_index"})
    )
    screens = (
        target[[*part_key, SCREEN_INDEX]]
        .drop_duplicates(part_key)
        .merge(ref, on=part_key, how="left")
    )
    last = screens.groupby(list(PARENT_KEY), dropna=False)["_ref_index"].transform(
        "max"
    )
    extra = (
        screens["_ref_index"]
        .isna()
        .groupby([screens[c] for c in PARENT_KEY], dropna=False)
        .cumsum()
    )
    screens["_new_index"] = screens["_ref_index"].fillna(last.fillna(0) + extra)
    numbers = screens.set_index(part_key)["_new_index"]
    keys = pd.MultiIndex.from_frame(target[part_key])
    out = target.copy()
    out[SCREEN_INDEX] = numbers.reindex(keys).to_numpy().astype(int)
    return out


def _interleave_screen_orders(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Number both tables' screens in one order when neither mapped one.

    The fixations' order is the reader's, so it leads. A screen only the words
    list (one the recording missed) goes right after the screen the words list
    before it, so a missed middle page stays in the middle rather than after
    the reading's last screen. Rows with no Screen ID keep their number."""
    part_key = [*PARENT_KEY, SCREEN_ID]
    ref = (
        fixations.loc[fixations[SCREEN_ID].notna(), [*part_key, SCREEN_INDEX]]
        .drop_duplicates(part_key)
        .rename(columns={SCREEN_INDEX: "_ref_index"})
    )
    ref["_ref_index"] = ref["_ref_index"].astype(float)
    own = (
        words.loc[words[SCREEN_ID].notna(), [*part_key, SCREEN_INDEX]]
        .drop_duplicates(part_key)
        .sort_values([*PARENT_KEY, SCREEN_INDEX], kind="stable")
        .merge(ref, on=part_key, how="left")
    )
    if not own["_ref_index"].isna().any():
        return _renumber_screens_like(words, fixations), fixations
    # The last fixated screen before each one, in the words' own order; a
    # missed screen sorts just after it, missed neighbours in their own order.
    groups = [own[c] for c in PARENT_KEY]
    before = own["_ref_index"].groupby(groups, dropna=False).ffill().fillna(0.0)
    step = own["_ref_index"].isna().groupby(groups, dropna=False).cumsum()
    own["_key"] = own["_ref_index"].fillna(before + step / (len(own) + 1))
    keys = pd.concat(
        [own[[*part_key, "_key"]], ref.rename(columns={"_ref_index": "_key"})]
    ).drop_duplicates(part_key)
    keys[SCREEN_INDEX] = (
        keys.groupby(list(PARENT_KEY), dropna=False)["_key"]
        .rank(method="dense")
        .astype(int)
    )
    numbers = keys.set_index(part_key)[SCREEN_INDEX]

    def renumbered(frame: pd.DataFrame) -> pd.DataFrame:
        out = frame.copy()
        index = pd.MultiIndex.from_frame(frame[part_key])
        found = pd.Series(numbers.reindex(index).to_numpy(), index=frame.index)
        out[SCREEN_INDEX] = found.where(found.notna(), frame[SCREEN_INDEX]).astype(
            frame[SCREEN_INDEX].dtype
        )
        return out

    return renumbered(words), renumbered(fixations)


def _align_derived_screen_order(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Number the screens alike in both tables when one table's order is derived.

    A table whose mapping names no screen number has its screens numbered in
    the order its rows first list them (`normalize_screen_identity`), and two
    tables can list them differently: a stimulus table in file order
    (``page_1, page_10, page_2, …``), the fixations in the order the reader
    saw them. The two numbers for one screen would then conflict
    (`multipart.part_catalog`). So a derived order takes the other table's
    numbers, and when neither table mapped one, the fixations' order wins,
    since it is the reader's own. Two mapped orders are left as they are, so a
    real disagreement is still refused. A screen only the derived table has
    goes after the reading's last screen when the other table's order was
    mapped, and between its neighbours when neither was."""
    if not (
        SCREEN_ID in words.columns
        and SCREEN_ID in fixations.columns
        and SCREEN_INDEX in words.columns
        and SCREEN_INDEX in fixations.columns
    ):
        return words, fixations
    if words.empty or fixations.empty:
        return words, fixations
    if _screen_order_derived(words) and _screen_order_derived(fixations):
        return _interleave_screen_orders(words, fixations)
    if _screen_order_derived(words):
        return _renumber_screens_like(words, fixations), fixations
    if _screen_order_derived(fixations):
        return words, _renumber_screens_like(fixations, words)
    return words, fixations


def harmonize_frames_with_join(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, StimulusJoin | None]:
    """Cross-frame fixups applied right after normalization.

    Match zero-padded ids the two tables spell differently, broadcast
    stimulus-level words across participants, reconcile a participant-less
    fixations table with participant-bearing words, correct a 1-based fixation
    ``word_id``, then fill missing fixation coordinates from word-box
    centers. Call whenever both frames are available (the API and the app both
    route through this). Also returns the :class:`StimulusJoin` a
    stimulus-level Words table was attached by — ``None`` for a per-reader one —
    which the add-dataset wizard states."""
    words, fixations, join, _rewrites = harmonize_frames_reporting(words, fixations)
    return words, fixations, join


#: A column whose values normalization or the fixups changed, as
#: ``(table, column, how)`` — ``how`` follows the source column's name in its
#: label ("CURRENT_FIX_INTEREST_AREA_ID − 1"), since a header the file used must
#: not sit over values the file never held. ``column_names.with_rewrites``
#: applies them.
Rewrite = tuple[str, str, str]


def _placement_rewrites(fixations: pd.DataFrame) -> list[Rewrite]:
    descriptions = {"x": "word box center", "y": "word box center"}
    if LANDING_LETTER in fixations:
        descriptions["x"] = "landing letter"
    elif LANDING_OFFSET in fixations:
        descriptions["x"] = "landing offset"
    return [
        ("fixations", axis, f", {descriptions[axis]} where {axis.upper()} was blank")
        for axis, flag in PLACED_COORDINATES.items()
        if flag in fixations and fixations[flag].any()
    ]


def harmonize_frames_reporting(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, StimulusJoin | None, tuple[Rewrite, ...]]:
    """:func:`harmonize_frames_with_join`, also saying which columns' values it
    changed (:data:`Rewrite`): ids it zero-padded, text Word IDs numbered, a
    fixation ``word_id`` shifted onto 0-based boxes, fixation positions filled
    from word boxes.

    Raises :class:`UnplacedFixationsError` when text Word IDs leave every
    fixation without a position, and warns (``UserWarning``) about the
    fixations a text Word ID leaves on no word (:func:`text_word_id_issues`)."""
    from ..analysis.preprocessing import add_text_direction

    rewrites: list[Rewrite] = []
    padded: list[tuple[str, str]] = []
    original = fixations
    fixations = _drop_adopted_texts(fixations)
    words, fixations = _restore_zero_padding(words, fixations, padded)
    rewrites += [
        (table, column, ", respelled to match the other table")
        for table, column in padded
    ]
    words, join = _broadcast_stimulus_words(words, fixations)
    words = add_text_direction(words)
    words = _reconcile_participant_asymmetry(words, fixations)
    words = normalize_screen_identity(words)
    fixations = normalize_screen_identity(fixations)
    words, fixations = _align_derived_screen_order(words, fixations)
    # A partial join has counted the screens without boxes in its own warning.
    validate_matching_parts(
        words, fixations, words_noted=join is not None and bool(join.unmatched)
    )
    fixations, _adopted = adopt_reading_texts(words, fixations)
    fixations, keyed = match_text_word_ids(words, fixations)
    rewrites += keyed
    offset = detect_word_id_offset(words, fixations)
    fixations = correct_word_id_offset(words, fixations, offset=offset)
    if offset:
        rewrites.append(("fixations", "word_id", f" − {offset}"))
    fixations = fill_fixation_xy_from_words(fixations, words)
    rewrites.extend(_placement_rewrites(fixations))
    set_aside = word_ids_set_aside(keyed)
    if (
        unplaced := unplaced_fixations_issue(words, fixations, set_aside=set_aside)
    ) is not None:
        raise UnplacedFixationsError(unplaced)
    for issue in text_word_id_issues(words, fixations, set_aside=set_aside):
        warnings.warn(issue, UserWarning, stacklevel=2)
    _preserve_screen_report(original, fixations)
    return words, fixations, join, tuple(rewrites)


def harmonize_frames(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """:func:`harmonize_frames_with_join` without the join report."""
    words, fixations, _join = harmonize_frames_with_join(words, fixations)
    return words, fixations


class NormalizedPair(NamedTuple):
    """A (words, fixations) pair normalized and harmonized, with what each
    mapped table's columns were read from.

    A tuple, so `frame_cache` fingerprints the words as its part 0 and the
    fixations as its part 1."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    #: Each mapped table's names, the fixups' rewrites applied; an absent
    #: table has none.
    names: dict[str, ColumnNames]
    join: StimulusJoin | None
    rewrites: tuple[Rewrite, ...]


def harmonize_pair(
    words: Normalized | None, fixations: Normalized | None
) -> NormalizedPair:
    """:func:`harmonize_frames_reporting` over two normalized tables, ``None``
    for a table the dataset does not have (a canonical empty frame), and each
    table's names marked with the values the fixups changed
    (:meth:`ColumnNames.with_rewrites`)."""
    words_frame, fixations_frame, join, rewrites = harmonize_frames_reporting(
        words.frame if words is not None else empty_words_frame(),
        fixations.frame if fixations is not None else empty_fixations_frame(),
    )
    names = {
        table: part.names.with_rewrites(table, rewrites)
        for table, part in (("words", words), ("fixations", fixations))
        if part is not None
    }
    if "fixations" in names:
        names["fixations"] = note_reading_texts(names["fixations"], fixations_frame)
    return NormalizedPair(words_frame, fixations_frame, names, join, rewrites)


def has_explicit_trial_index(frame: pd.DataFrame) -> bool:
    """True when the data already carries a per-trial index column."""
    return any(c in frame.columns for c in ("trial_index", "TRIAL_INDEX"))


def trial_order_label(frame: pd.DataFrame) -> str:
    """The axis title for :func:`derive_trial_index`'s values: the column it
    reads, or how it ordered the trials without one (the demo carries both
    ``trial_index`` and ``TRIAL_INDEX``, which differ)."""
    for col in ("trial_index", "TRIAL_INDEX"):
        if col in frame.columns:
            return f"Trial order ({col})"
    if "timestamp_ms" in frame.columns:
        return "Trial order (by fixation time)"
    return "Trial order (as listed)"


def derive_trial_index(frame: pd.DataFrame) -> pd.Series:
    """Per-participant 1-based trial order, aligned to ``frame``'s rows.

    Prefers an existing ``trial_index`` / ``TRIAL_INDEX`` column (the order the
    data already records). Otherwise it ranks each participant's trials by their
    earliest ``timestamp_ms`` (falling back to first-appearance order when no
    timestamps) and numbers them 1, 2, 3, …. Used by the Corpus Analysis tab to
    plot a metric as a function of where the trial fell in the session. Returns a
    float Series (NaN where the index can't be determined)."""
    if frame.empty or not {"participant_id", "trial_id"} <= set(frame.columns):
        return pd.Series([np.nan] * len(frame), index=frame.index, dtype="float64")
    for col in ("trial_index", "TRIAL_INDEX"):
        if col in frame.columns:
            return pd.to_numeric(frame[col], errors="coerce")
    if "timestamp_ms" in frame.columns:
        order_key = frame.groupby(["participant_id", "trial_id"])[
            "timestamp_ms"
        ].transform("min")
    else:
        # First-appearance order: row position of each trial's first row.
        order_key = pd.Series(range(len(frame)), index=frame.index)
        order_key = (
            frame.assign(_k=order_key)
            .groupby(["participant_id", "trial_id"])["_k"]
            .transform("min")
        )
    per_trial = (
        frame[["participant_id", "trial_id"]]
        .assign(_k=pd.to_numeric(order_key, errors="coerce"))
        .drop_duplicates(["participant_id", "trial_id"])
        .sort_values(["participant_id", "_k"])
    )
    per_trial["_idx"] = per_trial.groupby("participant_id").cumcount() + 1
    merged = frame[["participant_id", "trial_id"]].merge(
        per_trial[["participant_id", "trial_id", "_idx"]],
        on=["participant_id", "trial_id"],
        how="left",
    )
    return pd.Series(
        pd.to_numeric(merged["_idx"], errors="coerce").to_numpy(),
        index=frame.index,
        dtype="float64",
    )


#: A study's design, said on every row of a reading: the reader's group, the
#: reading's condition, and the text's title and language. Trial-level, so the
#: trial filters, chips and Corpus Analysis groups offer them. Read as they are,
#: never converted: a study may code its conditions or groups as numbers, and a
#: filter or a ``condition == 1`` on them should still see numbers.
_STUDY_DESIGN_FIELDS = (
    ("reader_group", "reader_group", "passthrough", "meta"),
    ("condition", "condition", "passthrough", "meta"),
    ("text_title", "text_title", "passthrough", "meta"),
    ("text_language", "text_language", "passthrough", "meta"),
)

# ---------------------------------------------------------------------------
# Optional-field registry. Drives (a) which known optional source columns are
# carried into the normalized frame and (b) the setup wizard's opt-out checklist.
# Each entry: (source, dest, kind, category) where `kind` ∈
# {numeric, string, boolean, passthrough} and `category` ∈
# {measure, linguistic, meta} groups the fields in the UI. Matched by exact
# source name.
# ---------------------------------------------------------------------------
WORD_OPTIONAL_FIELDS = [
    ("word_rectangles", "word_rectangles", "passthrough", "meta"),
    ("word_block", "word_block", "passthrough", "meta"),
    ("block_word_id", "block_word_id", "passthrough", "meta"),
    ("IA_FIRST_FIXATION_DURATION", "first_fixation_duration_ms", "numeric", "measure"),
    ("IA_DWELL_TIME", "total_fixation_duration_ms", "numeric", "measure"),
    ("IA_FIRST_RUN_DWELL_TIME", "first_pass_gaze_duration_ms", "numeric", "measure"),
    (
        "IA_SECOND_RUN_DWELL_TIME",
        "second_pass_duration_ms",
        "numeric",
        "measure",
    ),
    # Compatibility aliases kept for existing datasets/API consumers; the
    # canonical field above is the one measure computation consults.
    (
        "IA_SECOND_RUN_DWELL_TIME",
        "higher_pass_fixation_duration_ms",
        "numeric",
        "measure",
    ),
    ("IA_LAST_RUN_DWELL_TIME", "last_run_dwell_time_ms", "numeric", "measure"),
    ("IA_FIXATION_COUNT", "n_fixations", "numeric", "measure"),
    ("IA_SKIP", "first_pass_skip_flag", "boolean", "measure"),
    ("IA_REGRESSION_IN_COUNT", "regression_in_count", "numeric", "measure"),
    ("IA_REGRESSION_OUT_COUNT", "regression_out_count", "numeric", "measure"),
    ("IA_REGRESSION_IN", "regression_in_flag", "boolean", "measure"),
    ("IA_REGRESSION_OUT", "regression_out_flag", "boolean", "measure"),
    (
        "IA_REGRESSION_PATH_DURATION",
        "regression_path_duration_ms",
        "numeric",
        "measure",
    ),
    ("TRIAL_DWELL_TIME", "trial_dwell_time_ms", "numeric", "measure"),
    ("TRIAL_FIXATION_COUNT", "trial_fixation_count", "numeric", "measure"),
    ("TRIAL_IA_COUNT", "trial_ia_count", "numeric", "measure"),
    # A property of the word, not of the reading — and Corpus Analysis' "Word
    # length" feature, so it stays pre-kept with the other linguistic fields.
    ("word_length", "word_length", "numeric", "linguistic"),
    (
        "word_length_no_punctuation",
        "word_length_no_punctuation",
        "numeric",
        "linguistic",
    ),
    ("gpt2_surprisal", "gpt2_surprisal", "numeric", "linguistic"),
    ("wordfreq_frequency", "wordfreq_frequency", "numeric", "linguistic"),
    ("subtlex_frequency", "subtlex_frequency", "numeric", "linguistic"),
    ("universal_pos", "universal_pos", "string", "linguistic"),
    ("ptb_pos", "ptb_pos", "string", "linguistic"),
    ("Reduced_POS", "reduced_pos", "string", "linguistic"),
    ("dependency_relation", "dependency_relation", "string", "linguistic"),
    ("morphological_features", "morphological_features", "string", "linguistic"),
    ("entity_type", "entity_type", "string", "linguistic"),
    ("head_word_index", "head_word_index", "numeric", "linguistic"),
    ("distance_to_head", "distance_to_head", "numeric", "linguistic"),
    ("left_dependents_count", "left_dependents_count", "numeric", "linguistic"),
    ("right_dependents_count", "right_dependents_count", "numeric", "linguistic"),
    ("sentence_id", "sentence_id", "passthrough", "linguistic"),
    ("SENTENCE_ID", "sentence_id", "passthrough", "linguistic"),
    ("right_to_left", "right_to_left", "boolean", "meta"),
    ("RIGHT_TO_LEFT", "right_to_left", "boolean", "meta"),
    (SOURCE_FILE_COLUMN, SOURCE_FILE_COLUMN, "passthrough", "meta"),
    ("TRIAL_INDEX", "TRIAL_INDEX", "passthrough", "meta"),
    ("trial_index", "trial_index", "passthrough", "meta"),
    ("article_batch", "article_batch", "passthrough", "meta"),
    ("article_id", "article_id", "passthrough", "meta"),
    ("difficulty_level", "difficulty_level", "passthrough", "meta"),
    ("article_title", "article_title", "passthrough", "meta"),
    ("question", "question", "passthrough", "meta"),
    ("question_preview", "question_preview", "boolean", "meta"),
    ("selected_answer", "selected_answer", "passthrough", "meta"),
    ("is_correct", "is_correct", "passthrough", "meta"),
    ("repeated_reading_trial", "repeated_reading_trial", "boolean", "meta"),
    ("critical_span_indices", "critical_span_indices", "passthrough", "meta"),
    ("distractor_span_indices", "distractor_span_indices", "passthrough", "meta"),
    ("aspan_ind_start", "aspan_ind_start", "passthrough", "meta"),
    ("aspan_ind_end", "aspan_ind_end", "passthrough", "meta"),
    ("dspan_ind_start", "dspan_ind_start", "passthrough", "meta"),
    ("dspan_ind_end", "dspan_ind_end", "passthrough", "meta"),
    ("is_in_aspan", "is_in_aspan", "boolean", "meta"),
    ("is_in_dspan", "is_in_dspan", "boolean", "meta"),
    # MultiplEYE side-data (also see FIX_OPTIONAL_FIELDS): the comprehension
    # questions JSON + the per-trial stimulus-image path + the genre facet, kept
    # so the panels / image layer can read them off the word frame too.
    ("comprehension_questions", "comprehension_questions", "passthrough", "meta"),
    ("image_path", "image_path", "passthrough", "meta"),
    ("image_x", "image_x", "numeric", "meta"),
    ("image_y", "image_y", "numeric", "meta"),
    # Stimulus typeface (size in monitor px + CSS family) the images were rendered
    # with — the app snaps its font controls to these so the reading text matches.
    ("stimulus_font_px", "stimulus_font_px", "numeric", "meta"),
    ("stimulus_font_family", "stimulus_font_family", "passthrough", "meta"),
    # The weight each word was drawn in (a CSS weight, 400 regular and 700
    # bold, or the words "normal" / "bold"): per word, since one screen of a
    # trial can be bold where the rest are not (OneStop's article title).
    ("stimulus_font_weight", "stimulus_font_weight", "passthrough", "meta"),
    # The height each word's baseline was drawn at, in screen px from the top.
    ("stimulus_baseline_px", "stimulus_baseline_px", "numeric", "meta"),
    # The middle of each word's letters, in screen px from the left.
    ("stimulus_center_px", "stimulus_center_px", "numeric", "meta"),
    ("genre", "genre", "string", "meta"),
    *_STUDY_DESIGN_FIELDS,
    # Multipart screens: what a screen *is* (`reading` / `question` on
    # MultiplEYE — a trial mixes both, and their fixations have different
    # provenance), and which block of a question screen a word belongs to
    # (`stem` / `target` / `distractor_a`… — a per-word facet).
    ("screen_kind", "screen_kind", "passthrough", "meta"),
    ("aoi_block", "aoi_block", "passthrough", "meta"),
]

#: The recorded saccade leaving each fixation (`RECORDED_SACCADE_COLUMNS`),
#: each under Data Viewer's fixation-report name and under its own, which a
#: later entry wins over when both are present.
RECORDED_SACCADE_FIELDS = [
    entry
    for source, column in zip(
        (
            "NEXT_SAC_START_X",
            "NEXT_SAC_START_Y",
            "NEXT_SAC_END_X",
            "NEXT_SAC_END_Y",
            "NEXT_SAC_DURATION",
            "NEXT_SAC_PEAK_VELOCITY",
        ),
        RECORDED_SACCADE_COLUMNS,
        strict=True,
    )
    for entry in (
        (source, column, "numeric", "fixation"),
        (column, column, "numeric", "fixation"),
    )
]

FIX_OPTIONAL_FIELDS = [
    ("screen_order_source", "screen_order_source", "passthrough", "meta"),
    ("position_source", "position_source", "passthrough", "meta"),
    ("character_aoi", "character_aoi", "passthrough", "meta"),
    # The study corrected where this fixation counts, so its line is its word's,
    # not the nearest one (`measures.assign_fixation_lines`).
    ("is_fixation_adjusted", "is_fixation_adjusted", "boolean", "fixation"),
    ("path_source", "path_source", "passthrough", "meta"),
    ("timing_source", "timing_source", "passthrough", "meta"),
    (SOURCE_FILE_COLUMN, SOURCE_FILE_COLUMN, "passthrough", "meta"),
    ("TRIAL_INDEX", "TRIAL_INDEX", "passthrough", "meta"),
    ("trial_index", "trial_index", "passthrough", "meta"),
    ("article_batch", "article_batch", "passthrough", "meta"),
    ("article_id", "article_id", "passthrough", "meta"),
    ("difficulty_level", "difficulty_level", "passthrough", "meta"),
    ("article_title", "article_title", "passthrough", "meta"),
    ("question", "question", "passthrough", "meta"),
    ("selected_answer", "selected_answer", "passthrough", "meta"),
    ("is_correct", "is_correct", "passthrough", "meta"),
    ("repeated_reading_trial", "repeated_reading_trial", "boolean", "meta"),
    ("question_preview", "question_preview", "boolean", "meta"),
    # Per-fixation extras — auto-detected + kept (renamed to canonical so the
    # colour-by / per-fixation filters still find them), but not schema mapping
    # fields. saccade_amplitude is also recomputed from X/Y by measures when
    # absent, so it's never lost.
    ("pass_index", "pass_index", "numeric", "fixation"),
    ("reread", "pass_index", "numeric", "fixation"),
    ("saccade_type", "saccade_type", "string", "fixation"),
    ("NEXT_SAC_DIRECTION", "saccade_type", "string", "fixation"),
    # `saccade_amplitude` is *pixels* — either the source column of that
    # name, or (when absent) the euclidean distance measures.py computes from
    # X/Y. EyeLink's two amplitude columns are **degrees of visual angle**, and
    # they are two *different* saccades — the one leaving this fixation and the
    # one that arrived at it — so each keeps its own canonical name with the unit
    # in it. They are deliberately NOT aliased onto `saccade_amplitude`: that
    # would make one column mean px or deg depending on which columns the
    # export happened to carry (~78x apart on the bundled demo), under a
    # hard-coded "px" label. Converting instead would need `pixels_per_degree`, which is
    # ASSUMED on every built-in corpus.
    ("saccade_amplitude", "saccade_amplitude", "numeric", "fixation"),
    ("NEXT_SAC_AMPLITUDE", "next_saccade_amplitude_deg", "numeric", "fixation"),
    ("PREVIOUS_SAC_AMPLITUDE", "prev_saccade_amplitude_deg", "numeric", "fixation"),
    # The recorded saccade leaving each fixation, as Data Viewer's fixation
    # report names it and as the EyeLink import writes it: its own start and
    # end points (screen px, like x / y), duration, amplitude and peak
    # velocity. The figure's "recorded" saccades and `saccade_table` read them.
    *RECORDED_SACCADE_FIELDS,
    ("next_saccade_amplitude_deg", "next_saccade_amplitude_deg", "numeric", "fixation"),
    ("eye", "eye", "eye", "fixation"),
    ("EYE_USED", "eye", "eye", "fixation"),
    ("EYE_TRACKED", "eye", "eye", "fixation"),
    ("Eye L/R", "eye", "eye", "fixation"),  # SMI BeGaze
    ("is_blink", "is_blink", "boolean", "fixation"),
    ("blink", "is_blink", "boolean", "fixation"),
    ("blink_flag", "is_blink", "boolean", "fixation"),
    ("BLINK", "is_blink", "boolean", "fixation"),
    # A blink right after / right before the fixation, for a table that leaves
    # the blinks themselves out.
    ("blink_before", "blink_before", "boolean", "fixation"),
    ("blink_after", "blink_after", "boolean", "fixation"),
    # Data Viewer's one column for both sides, kept as recorded: NONE, BEFORE,
    # AFTER or BOTH, where the blink is relative to the fixation.
    ("blink_around", "blink_around", "string", "fixation"),
    ("CURRENT_FIX_BLINK_AROUND", "blink_around", "string", "fixation"),
    # MultiplEYE trial-level facets + side-data → Trial Info chips / filter
    # facets / the comprehension panel / the stimulus-image layer. All are
    # MultiplEYE-specific source names (carried only when the loader emits them),
    # so they're inert for other corpora.
    ("genre", "genre", "string", "meta"),
    ("session", "session", "string", "meta"),
    ("participant", "participant", "string", "meta"),
    ("is_practice", "is_practice", "boolean", "meta"),
    ("trial_num", "trial_num", "numeric", "meta"),
    ("comprehension_questions", "comprehension_questions", "passthrough", "meta"),
    ("image_path", "image_path", "passthrough", "meta"),
    ("image_x", "image_x", "numeric", "meta"),
    ("image_y", "image_y", "numeric", "meta"),
    ("stimulus_font_px", "stimulus_font_px", "numeric", "meta"),
    ("stimulus_font_family", "stimulus_font_family", "passthrough", "meta"),
    *_STUDY_DESIGN_FIELDS,
    # Reader metadata merged from participant_data.csv (namespaced pp_*).
    ("pp_age", "pp_age", "numeric", "meta"),
    ("pp_gender", "pp_gender", "string", "meta"),
    ("pp_native_language", "pp_native_language", "string", "meta"),
    ("pp_years_education", "pp_years_education", "numeric", "meta"),
    ("pp_education_level", "pp_education_level", "string", "meta"),
    # Which kind of screen a fixation happened on (see the word table).
    ("screen_kind", "screen_kind", "passthrough", "meta"),
]


def schema_source_columns(schema: dict[str, Any]) -> set[Any]:
    """Set of raw source column names a normalization schema references."""
    cols: set[Any] = set()
    for value in column_fields(schema).values():
        if not value:
            continue
        if isinstance(value, list):
            cols.update(value)
        else:
            cols.add(value)
    return cols


def dropped_columns(
    raw: pd.DataFrame,
    *,
    keep: set[Any] | None = None,
    schema: dict[str, Any] | None = None,
) -> list[str]:
    """Original source columns discarded during normalization (sorted).

    Pass ``keep`` (the set handed to :func:`normalize` for words or fixations,
    i.e. a ``compute_keep_columns`` result) for the union-keep tables, or
    ``schema`` for raw gaze (:func:`normalize` keeps the schema-referenced
    columns plus any ``unique_trial_id`` it consults directly). With neither,
    returns ``[]``."""
    if keep is None and schema is not None:
        keep = schema_source_columns(schema) | {"unique_trial_id"}
    if keep is None:
        return []
    return sorted(c for c in raw.columns if c not in keep)


# EyeLink writes a missing value as the string ``'.'`` and booleans as ``'0'`` /
# ``'1'``, so a whole flag column arrives as *strings*. A plain
# ``astype(bool)`` then reads every non-empty string as True — including ``'0'``
# and ``'.'`` — which would make `regression_in_flag` True for every row in the
# bundled demo. Anything a reader would write for "false" or "missing" has to be
# recognised before the cast.
_FALSEY_FLAG_STRINGS = {"", ".", "0", "0.0", "false", "f", "no", "n", "na", "nan", "-"}


def coerce_flag(col: pd.Series) -> pd.Series:
    """Coerce a flag-like column to real booleans.

    Numbers go by ``!= 0``; strings are matched against the sentinels above
    (case-insensitively) rather than by truthiness. NaN / missing is ``False``,
    which is what every downstream flag consumer assumes.
    """
    if pd.api.types.is_bool_dtype(col):
        return col.fillna(False).astype(bool)
    numeric = pd.to_numeric(col, errors="coerce")
    if numeric.notna().any():
        # A numeric-looking column ('0'/'1', 0/1, 0.0/1.0): non-zero is True.
        # Values that didn't parse fall through to the string test below, so a
        # mixed '0'/'1'/'.' column doesn't lose its '.' rows to True.
        parsed = numeric.notna()
        # Build the boolean array positionally: assigning a bool ndarray into a
        # bool Series by mask is deprecated in pandas as a dtype-incompatible set.
        values = (numeric.to_numpy() != 0) & parsed.to_numpy()
        unparsed = (~parsed & col.notna()).to_numpy()
        if unparsed.any():
            values[unparsed] = ~(
                col[unparsed]
                .astype(str)
                .str.strip()
                .str.lower()
                .isin(_FALSEY_FLAG_STRINGS)
            ).to_numpy()
        result = pd.Series(values, index=col.index, dtype=bool)
        return result
    spelled = col.astype(str).str.strip().str.lower()
    return (col.notna() & ~spelled.isin(_FALSEY_FLAG_STRINGS)).astype(bool)


#: What a supplied reading-measure flag writes for "not recorded" — EyeLink's
#: `.` for a word with no first pass, an empty cell, a spelled-out NA.
_MISSING_FLAG_STRINGS = {"", ".", "na", "nan", "n/a", "-", "none", "null", "<na>"}


_TRUE_FLAG_SPELLINGS = {"true", "t", "yes", "y", "1", "1.0"}
_FALSE_FLAG_SPELLINGS = {"false", "f", "no", "n", "0", "0.0"}
_FLAG_SPELLINGS = {
    **dict.fromkeys(_TRUE_FLAG_SPELLINGS, True),
    **dict.fromkeys(_FALSE_FLAG_SPELLINGS, False),
}


def coerce_bool_or_na(col: pd.Series) -> pd.Series:
    """A user-supplied true/false column as a nullable boolean.

    Real booleans stay as they are, numbers go by ``!= 0``, and the strings
    ``true/false``, ``t/f``, ``yes/no``, ``y/n``, ``1/0`` (any case, trimmed)
    are read by their meaning — never by truthiness, under which the string
    ``"False"`` is true. Missing cells and any other spelling are ``<NA>``, so
    a caller decides what an unknown means.
    """
    if pd.api.types.is_bool_dtype(col):
        return col.astype("boolean")
    if pd.api.types.is_numeric_dtype(col):
        return (col != 0).astype("boolean").mask(col.isna())
    out = pd.Series(pd.NA, index=col.index, dtype="boolean")
    is_str = cast("Callable[[type], pd.Series]", col.map(type).eq)(str).to_numpy()
    is_bool = cast("Callable[[type], pd.Series]", col.map(type).eq)(bool).to_numpy()
    if is_bool.any():
        out[is_bool] = col[is_bool].astype(bool).to_numpy()
    numeric = pd.to_numeric(col.where(~is_str & ~is_bool), errors="coerce")
    is_number = numeric.notna().to_numpy()
    out[is_number] = (numeric[is_number] != 0).to_numpy()
    if is_str.any():
        spelled = col[is_str].str.strip().str.lower()
        out[is_str] = spelled.map(_FLAG_SPELLINGS).astype("boolean").to_numpy()
    return out


def display_mask(series: pd.Series) -> pd.Series:
    """A span / flag column as a plain mask: true only where the value means
    true — the string ``"False"`` is false, and an unknown spelling is not true
    (``astype(bool)`` would read every non-empty string as true)."""
    return coerce_bool_or_na(series).fillna(value=False).astype(bool)


def coerce_measure_flag(col: pd.Series) -> pd.Series:
    """A supplied reading-measure flag (skip, regression in/out) as a nullable
    boolean: true, false, or missing.

    :func:`coerce_flag` reads a missing cell as ``False``, which is right for an
    operational flag (blink, excluded) and wrong for a measure: EyeLink writes
    ``.`` in ``IA_REGRESSION_IN`` for a word with no first pass, where the
    measure is undefined, not "no regression". As ``False`` those rows would
    lower every rate and count as readers behind it."""
    flags: pd.Series = coerce_flag(col).astype("boolean")
    if pd.api.types.is_bool_dtype(col) and not col.isna().any():
        return flags
    missing = col.isna() | col.astype(str).str.strip().str.lower().isin(
        _MISSING_FLAG_STRINGS
    )
    flags[missing.to_numpy()] = pd.NA
    return flags


def _apply_optional_fields(
    df: pd.DataFrame,
    source: pd.DataFrame,
    registry: list[Any],
    keep: set[Any] | None,
    names: dict[str, SourceName],
) -> set[Any]:
    """Carry registry-listed optional source columns into ``df`` (renamed +
    dtype-coerced). ``keep`` is ``None`` (carry every detected field — the
    backward-compatible default) or a set of *source* column names to limit to.
    A renamed field goes into ``names`` under its new name; a later entry for
    the same destination overwrites an earlier one, in the frame and in
    ``names``. Returns the set of source columns actually emitted."""
    emitted: set[Any] = set()
    for src, dest, kind, category in registry:
        if src not in source.columns:
            continue
        if keep is not None and src not in keep:
            continue
        emitted.add(src)
        if dest != src:
            names[dest] = SourceName((src,))
        col = source[src]
        if kind == "numeric":
            df[dest] = _to_number(col)
        elif kind == "string":
            df[dest] = col.astype(str)
        elif kind == "eye":
            df[dest] = read_eye(col.astype(str))
        elif kind == "boolean" and category == "measure":
            # A reading measure keeps "not recorded" apart from "false".
            df[dest] = coerce_measure_flag(col)
        elif kind == "boolean":
            df[dest] = coerce_flag(col)
        else:
            df[dest] = col
    return emitted


def _carry_extra_columns(
    df: pd.DataFrame, source: pd.DataFrame, keep: set[Any] | None, skip: set[Any]
) -> None:
    """Carry user-chosen extra ``keep`` source columns through verbatim, skipping
    those already emitted (canonical / registry) or in ``skip``."""
    if not keep:
        return
    for col in keep:
        if col in source.columns and col not in skip and col not in df.columns:
            df[col] = source[col].to_numpy()


def categorize_columns(
    raw: pd.DataFrame, schema: dict[str, Any], registry: list[Any]
) -> dict[str, Any]:
    """Split a raw frame's columns into {mapped, detected_optional, unclaimed}.

    ``mapped`` = source columns the schema references; ``detected_optional`` =
    registry entries present in the frame (each ``{source, dest, category}``);
    ``unclaimed`` = everything else (offered as filter fields / extra keeps),
    but for the combined-screen flag, which every load carries.

    A registry column mapped as a *reading measure* is not also a detected
    extra (otherwise `IA_DWELL_TIME` mapped as TFD would be offered again,
    pre-kept, as `total_fixation_duration_ms`), and a source the registry lists
    twice (a compatibility alias) is detected once, under its first entry. Only the
    measure mapping claims a column here: a registry column the Trial ID is
    composed from (`repeated_reading_trial`) is still a detected trial
    condition, which is what offers it as a trial filter."""
    mapped = {c for c in schema_source_columns(schema) if c in raw.columns}
    as_measure = {schema.get(key) for key in READING_MEASURE_KEYS if schema.get(key)}
    detected: list[Any] = []
    seen: set[Any] = set()
    for src, dest, _kind, category in registry:
        if src in raw.columns and src not in as_measure and src not in seen:
            seen.add(src)
            detected.append({"source": src, "dest": dest, "category": category})
    detected_sources = {d["source"] for d in detected}
    unclaimed = [
        c
        for c in raw.columns
        if c not in mapped and c not in detected_sources and c != COMBINED_SCREEN
    ]
    return {"mapped": mapped, "detected_optional": detected, "unclaimed": unclaimed}


def with_optional_fields(
    kind: TableName, keep_columns: Iterable[str] | None
) -> set[str] | None:
    """Keep named extras alongside all recognized word or fixation fields.

    Normalization takes None to keep every recognized field. An explicit set
    would otherwise narrow the selection. Raw gaze keeps its own fields.
    """
    if not keep_columns or kind == TableKind.RAW_GAZE:
        return None
    if isinstance(keep_columns, str):
        keep_columns = [keep_columns]
    registry = WORD_OPTIONAL_FIELDS if kind == TableKind.WORDS else FIX_OPTIONAL_FIELDS
    return {str(c) for c in keep_columns} | {entry[0] for entry in registry}


def compute_keep_columns(
    schema: dict[str, Any],
    *,
    optional_sources: Iterable[str] | None = None,
    filter_fields: Iterable[str] | None = None,
    keep_columns: Iterable[str] | None = None,
) -> set[Any]:
    """Source columns to retain before normalization (everything else is dropped
    for speed). Union of: schema-mapped sources, always-kept structural columns,
    chosen optional fields, chosen filter fields, and extra keep columns."""
    keep = set(schema_source_columns(schema))
    # Structural columns consulted directly by normalize (not via schema).
    for col in (
        SOURCE_FILE_COLUMN,
        "unique_trial_id",
        "unique_paragraph_id",
        "TRIAL_INDEX",
        "trial_index",
        COMBINED_SCREEN,
    ):
        keep.add(col)
    for group in (optional_sources, filter_fields, keep_columns):
        if group:
            keep.update(group)
    return keep


def _copy_screen_fields(
    df: pd.DataFrame,
    source: pd.DataFrame,
    schema: dict[str, Any],
    names: dict[str, SourceName],
) -> pd.DataFrame:
    """Copy mapped part identity/metadata and normalize it in one place."""
    fields = (
        ("screen_id", SCREEN_ID, False),
        ("screen_index", SCREEN_INDEX, True),
        ("screen_timestamp", SCREEN_TIMESTAMP, True),
        ("screen_fixation_id", SCREEN_FIXATION_ID, False),
        ("canvas_width", CANVAS_WIDTH, True),
        ("canvas_height", CANVAS_HEIGHT, True),
    )
    for schema_key, destination, numeric in fields:
        column = schema.get(schema_key)
        if not column:
            continue
        values = source[column]
        names[destination] = SourceName((str(column),))
        if schema_key == "screen_timestamp":
            df[destination] = _as_ms(
                _to_number(values), column, declared_unit(schema, schema_key)
            )
        else:
            df[destination] = _to_number(values) if numeric else values
    # This function rebuilds the frame from the mapping, so a `screen_index`
    # the public corpora stamp onto their frames would otherwise be dropped and
    # screen order re-derived from row order: AOI-file order on the words, each
    # reader's onset order on the fixations — which conflict on MultiplEYE's
    # per-reader question order. So a canonical `screen_index` rides through —
    # but only onto a frame the mapping made multipart. With no screen field
    # mapped, a raw `screen_index` column is just a column: riding it through
    # would derive a `screen_id` from it, so clearing the screen fields in the
    # mapping would still make the Words table multipart while the fixations were
    # not, and the pair would be refused.
    if (
        SCREEN_ID in df.columns
        and SCREEN_INDEX not in df.columns
        and SCREEN_INDEX in source.columns
    ):
        df[SCREEN_INDEX] = _to_number(source[SCREEN_INDEX])
    # Only a table with screens can have a combined one.
    if SCREEN_ID in df.columns and COMBINED_SCREEN in source.columns:
        df[COMBINED_SCREEN] = coerce_flag(source[COMBINED_SCREEN])
    derived = SCREEN_ID in df.columns and SCREEN_INDEX not in df.columns
    df = normalize_screen_identity(df)
    if derived:
        df[SCREEN_ORDER_DERIVED] = True
    return df


def _id_name(mapping: str | Sequence[str]) -> SourceName:
    """What an id field was read from: one column, or several joined into a
    composite id (:func:`trial_id_series`)."""
    columns = tuple(str(c) for c in trial_mapping_columns(mapping))
    return SourceName(columns, COMPOSITE if len(columns) > 1 else MAPPED)


def _time_name(column: str, declared: str | None = None) -> SourceName:
    """What a time column was read from: converted when :func:`_as_ms` changes
    its unit, else as it is."""
    if declared:
        # The declared unit is said in the note, since the header does not.
        name = TIME_UNITS[str(declared).lower()]
        return SourceName((str(column),), CONVERTED, f"{column} ({name}), in ms")
    if time_unit_ms(column) != 1.0:
        return SourceName((str(column),), CONVERTED, f"{column}, in ms")
    return SourceName((str(column),))


def declared_unit_of(entry: SourceName | None) -> str | None:
    """The unit a time ``entry`` was read in when the mapping declared it
    (:func:`_time_name` notes it), else ``None``."""
    if entry is None or entry.kind != CONVERTED or len(entry.sources) != 1:
        return None
    for unit, name in TIME_UNITS.items():
        if entry.note == f"{entry.sources[0]} ({name}), in ms":
            return unit
    return None


def source_time_unit(entry: SourceName | None) -> float:
    """Milliseconds per unit of the column a time ``entry`` was read from: the
    unit :func:`_time_name` noted as declared, else its header's."""
    if entry is None or not entry.sources:
        return 1.0
    return time_unit_ms(entry.sources[0], declared_unit_of(entry))


#: What a table with no Participant ID calls its one reader.
_ONE_PARTICIPANT = SourceName((), GENERATED, "one participant for the whole table")


def _read_participant(
    df: pd.DataFrame, source: pd.DataFrame, schema: dict[str, Any], *, kind: TableKind
) -> SourceName:
    """Write ``participant_id`` onto ``df``; return what it was read from.

    Without a Participant ID a Words table is stimulus-level — one row per word
    per text, shared by every reading — which `broadcast_stimulus_words`
    expands across the participants in the fixations; any other table is one
    anonymous reader."""
    participant = schema.get("participant")
    if participant:
        # str or list (a composite participant id, joined like the trial id).
        df["participant_id"] = trial_id_series(source, participant)
        return _id_name(participant)
    if kind == TableKind.WORDS:
        df["participant_id"] = STIMULUS_PARTICIPANT
        df[STIMULUS_WORDS_FLAG] = True
    else:
        df["participant_id"] = SYNTHETIC_PARTICIPANT
        df[ANONYMOUS_READER] = True
    return _ONE_PARTICIPANT


def _read_trial(
    df: pd.DataFrame, source: pd.DataFrame, mapping: str | Sequence[str]
) -> pd.Series:
    """Use exactly the selected columns in every table, including raw gaze."""
    trial = trial_mapping_columns(mapping)
    df["trial_id"] = trial_id_series(source, trial)
    if len(trial) > 1 or "unique_trial_id" in source.columns:
        df["unique_trial_id"] = df["trial_id"]
    return df["trial_id"]


def _text_ids(
    source: pd.DataFrame,
    schema: dict[str, Any],
    trial_ids: pd.Series,
    *,
    paragraph: bool,
) -> tuple[pd.Series, dict[str, SourceName]]:
    """The canonical ``text_id`` and what it, and ``unique_text_id``, were read
    from (:func:`_text_id_names`): the mapped Text ID, else a literal
    ``unique_paragraph_id`` (``paragraph``: words and fixations), else the trial
    id — the text a stimulus-level Words table knows
    it by.

    The mapped column, always — the Trial ID's rule, applied to the Text ID.
    If a literal ``unique_paragraph_id`` column won over whatever the mapping
    named, a Text ID picked by hand would be silently replaced on any table
    that carried one, and a stimulus-level Words table would join to its
    fixations on the wrong text. Auto-detection proposes
    ``unique_paragraph_id`` first, so it is the text id by default."""
    text = schema.get("text_id")
    if text:
        # str or list (a composite text id, joined like the trial id).
        values = trial_id_series(source, text)
    elif paragraph:
        values = stable_id(source["unique_paragraph_id"])
    else:
        values = trial_ids
    return values, _text_id_names(schema, source.columns, paragraph=paragraph)


def _text_id_names(
    schema: dict[str, Any], columns: Iterable[Hashable], *, paragraph: bool
) -> dict[str, SourceName]:
    """What ``text_id`` and ``unique_text_id`` were read from, in a table of
    ``columns`` (:func:`_text_ids`).

    ``unique_text_id`` is named after the mapped Text ID even where the table
    has no such column: a remap fills it from the mapped Text ID when the stored
    frame held one (`remap_normalized_frame`), and an entry for an absent column
    names nothing. A ``unique_text_id`` the table itself has is the user's own
    column, under its own name."""
    text = schema.get("text_id")
    if text:
        name = _id_name(text)
    elif paragraph:
        name = SourceName(("unique_paragraph_id",))
    else:
        name = SourceName((), GENERATED, "the trial ID")
    names = {"text_id": name}
    if paragraph or (text and "unique_text_id" not in set(columns)):
        names["unique_text_id"] = name
    return names


def _text_id_mapped_flag(
    source: pd.DataFrame,
    schema: dict[str, Any],
    *,
    renormalizing: bool,
    paragraph: bool,
) -> bool | np.ndarray | None:
    """What ``normalize`` writes to ``_text_id_mapped`` (``None``: nothing).

    A schema Text ID — auto-detected or picked — or a literal
    ``unique_paragraph_id`` fallback (``paragraph``) is mapped. On ✏️ Edit
    dataset the proposal maps Text ID to the stored ``text_id`` column itself,
    which says nothing new: the stored frame's own flag is kept, and a frame
    stored without one gets none (so its values decide)."""
    text = schema.get("text_id")
    if renormalizing and text and trial_mapping_columns(text) == ["text_id"]:
        if TEXT_ID_MAPPED in source.columns:
            return source[TEXT_ID_MAPPED].fillna(False).astype(bool).to_numpy()
        return None
    return bool(text) or paragraph


def _read_identity(
    df: pd.DataFrame,
    source: pd.DataFrame,
    schema: dict[str, Any],
    *,
    kind: TableKind,
    renormalizing: bool,
) -> tuple[pd.DataFrame, dict[str, SourceName]]:
    """``df`` with the ids every table has — participant, trial, text, screen —
    and what each was read from."""
    names = {"participant_id": _read_participant(df, source, schema, kind=kind)}
    if (
        renormalizing
        and schema.get("participant") == "participant_id"
        and anonymous_recording(source)
    ):
        df[ANONYMOUS_READER] = True
    trial_ids = _read_trial(df, source, schema["trial"])
    names["trial_id"] = names["unique_trial_id"] = _id_name(schema["trial"])
    paragraph = kind != TableKind.RAW_GAZE and "unique_paragraph_id" in source.columns
    text_id, text_names = _text_ids(source, schema, trial_ids, paragraph=paragraph)
    names |= text_names
    # The text id it resolved to, never the raw column's own values when
    # another Text ID is mapped: `unique_text_id` is read ahead of `text_id`
    # (`trial_picker.build_combo_options`).
    if paragraph and kind == TableKind.WORDS:
        df["unique_text_id"] = text_id
    df["text_id"] = text_id
    mapped = _text_id_mapped_flag(
        source, schema, renormalizing=renormalizing, paragraph=paragraph
    )
    if mapped is not None:
        df[TEXT_ID_MAPPED] = mapped
    if paragraph and kind == TableKind.FIXATIONS:
        df["unique_text_id"] = text_id
    return _copy_screen_fields(df, source, schema, names), names


def _drop_reserved_columns(
    raw: pd.DataFrame, schema: dict[str, Any], *, table: str
) -> pd.DataFrame:
    """Drop incoming columns named like :data:`INTERNAL_COLUMNS`, quietly.

    The pipeline reads those names as its own bookkeeping — a join route, the
    stimulus flag, the Edit-dataset collapse key — so an incoming column that
    carries one must not reach any of them; normalization rebuilds
    them. :data:`~scanpath_studio.shared.constants.WORD_KEY` too: it is the mapped
    Word ID's text, and one left over from another mapping would match
    fixations to words by ids the mapping no longer names. The names are the
    pipeline's own, so the usual source is a table
    Scanpath Studio wrote being loaded again, a normal round-trip: logged at
    INFO, not warned about. One the mapping names is the user's data and is
    left alone."""
    referenced = schema_source_columns(schema)
    clash = sorted(
        c
        for c in (*INTERNAL_COLUMNS, WORD_KEY)
        if c in raw.columns and c not in referenced
    )
    if not clash:
        return raw
    _LOGGER.info(
        "%s: dropped %s, Scanpath Studio's own bookkeeping column(s); they are "
        "rebuilt on load.",
        table,
        ", ".join(repr(c) for c in clash),
    )
    return raw.drop(columns=clash)


def fixation_word_mapping(
    schema: dict[str, Any], words: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Match the Words table's chosen key interpretation without saving a second choice."""
    if words and words.get("word_order") and schema.get("word_id"):
        return {**schema, "word_order": ROW_WORD_ORDER}
    return schema


def read_word_ids(
    values: pd.Series, *, as_keys: bool = False
) -> tuple[pd.Series, pd.Series | None]:
    """Use the automatic numeric rule unless the user specified word order."""
    parsed = _read_column(values)
    if not as_keys and not parsed.holds_no_number:
        return parsed.parsed, None
    number = pd.Series(np.nan, index=values.index, dtype=float)
    if pd.api.types.is_numeric_dtype(values):
        return number, stable_id(values).where(parsed.parsed.notna())
    # By position, never by label: a concatenated frame repeats its labels.
    present = values.notna().to_numpy()
    text = values[present].astype(str).str.strip()
    filled = ((text != "") & (text != MISSING_MARKER)).to_numpy()
    if not filled.any():
        return number, None
    keys = np.full(len(values), np.nan, dtype=object)
    keys[np.flatnonzero(present)[filled]] = text.to_numpy()[filled]
    return number, pd.Series(keys, index=values.index, dtype=object)


def _mapped_word_order(
    df: pd.DataFrame, keys: pd.Series, values: pd.Series
) -> pd.Series:
    """A mapped position must identify exactly one word on each screen."""
    positions = _to_number(values)
    if (positions.isna() | ~np.isfinite(positions) | positions.mod(1).ne(0)).any():
        raise ValueError("Word order needs a whole number for every word.")
    group = grouping_columns(df)
    pairs = (
        df[group]
        .assign(_key=keys.to_numpy(), _position=positions.to_numpy())
        .dropna(subset=["_key"])
        .drop_duplicates()
    )
    if (
        pairs.duplicated([*group, "_key"]).any()
        or pairs.duplicated([*group, "_position"]).any()
    ):
        raise ValueError(
            "Word order must give each Word ID one distinct position within a trial and screen."
        )
    return positions


def _word_positions_in_file(df: pd.DataFrame, keys: pd.Series) -> pd.Series:
    """Number distinct keys in the order each reader sees them on each screen."""
    by = grouping_columns(df)
    # Group numbers follow first occurrence. Dense ranks within each screen
    # keep duplicate boxes together without counting blanks or other readers.
    rows = df[by].assign(_key=keys.to_numpy())
    ids = (
        rows.groupby([*by, "_key"], sort=False, dropna=False)
        .ngroup()
        .where(keys.notna())
    )
    return ids.groupby([rows[c] for c in by], sort=False, dropna=False).rank(
        method="dense"
    )


def _number_word_keys(df: pd.DataFrame, keys: pd.Series) -> pd.Series:
    """Each text Word ID's number in its text (and screen): one key, one
    number, for every reading of that text.

    Readings are pooled by ``text_id`` — the mapped Text ID, else the trial ID
    — which is how the consumers pool the readers of a text (a word's measure
    across readers, its tint, NLD), so a key names one word for all of them
    however each reader's table lists it. A row with no text id is numbered
    within its own reading.

    The order is a reading's own, since a text id carries none and the table's
    row order is the word order: the reading that lists the most of the text's
    keys (the first such) numbers them 1, 2, … in its row order, and a key only
    other readings list follows, in the order the table first lists it. When
    every reader's table lists the whole text — an interest-area report does —
    that is each reader's own row order. A key a reading lists twice is one
    word, numbered where it first appears, as two rows of one numeric id are
    one word that *Data checks* reports twice. A row with no key has no number.
    """
    number = np.full(len(df), np.nan)
    known = keys.notna().to_numpy()
    if not known.any():
        return pd.Series(number, index=df.index)
    rows = df.loc[known].reset_index(drop=True)
    reading = rows["participant_id"].astype(str) + "\x1f" + rows["trial_id"].astype(str)
    if "text_id" in rows.columns:
        text = rows["text_id"].astype(object)
        named = text.notna() & text.astype(str).str.strip().ne("")
    else:
        text = pd.Series(np.nan, index=rows.index, dtype=object)
        named = pd.Series(False, index=rows.index)
    # A row with no text id is a text of its own reading; the separator never
    # starts a real id.
    frame = pd.DataFrame(
        {
            "_text": cast("pd.Series", text).where(named, "\x1e" + reading),
            "_reading": reading,
            WORD_KEY: keys.to_numpy()[known],
        }
    )
    group = ["_text"]
    if SCREEN_ID in df.columns:
        frame["_screen"] = rows[SCREEN_ID].to_numpy()
        group.append("_screen")
    # Each reading's distinct keys, in the order its rows list them.
    listed = frame.drop_duplicates([*group, "_reading", WORD_KEY])
    counts = (
        listed.groupby([*group, "_reading"], sort=False, dropna=False)
        .size()
        .rename("_listed")
        .reset_index()
    )
    # The reading that lists the most keys of its text; the stable sort keeps
    # the first of a tie first.
    fullest = counts.sort_values("_listed", ascending=False, kind="stable")
    fullest = fullest.drop_duplicates(group)[[*group, "_reading"]]
    order = pd.concat(
        [
            listed.merge(fullest, on=[*group, "_reading"])[[*group, WORD_KEY]],
            listed[[*group, WORD_KEY]],
        ],
        ignore_index=True,
    ).drop_duplicates([*group, WORD_KEY])
    order["_number"] = order.groupby(group, sort=False, dropna=False).cumcount() + 1
    numbered = frame.merge(order, on=[*group, WORD_KEY], how="left")
    number[known] = numbered["_number"].to_numpy(dtype=float)
    return pd.Series(number, index=df.index)


class Normalized(NamedTuple):
    """A table in canonical columns, and what each canonical column was read
    from — decided in the one place that reads it.

    A tuple, so `frame_cache` fingerprints the frame as its first part."""

    frame: pd.DataFrame
    names: ColumnNames


def normalize(
    kind: TableKind,
    raw: pd.DataFrame,
    schema: dict[str, Any],
    *,
    keep_columns: set[Any] | None = None,
    keep_source_cells: bool = False,
    renormalizing: bool = False,
) -> Normalized:
    """Read ``raw`` into canonical columns under its column mapping.

    ``keep_columns`` is ``None`` (carry every detected optional field) or the
    source columns to keep: the optional fields among them, and any other
    column verbatim. ``keep_source_cells`` records each fixation's source row
    and cells for the source-cell lookup (:mod:`fixation_source`).
    ``renormalizing`` reads a frame this function already made, under a new
    mapping (:func:`remap_normalized_frame`): its own bookkeeping columns are
    read back, not dropped.

    Unreadable cells are raised as ``UserWarning`` s; rows with no participant
    or trial id are dropped."""
    match kind:
        case TableKind.WORDS:
            return _normalize_words(
                raw, schema, keep_columns=keep_columns, renormalizing=renormalizing
            )
        case TableKind.FIXATIONS:
            return _normalize_fixations(
                recorded_fixations(raw) if renormalizing else raw,
                schema,
                keep_columns=keep_columns,
                keep_source_cells=keep_source_cells,
                renormalizing=renormalizing,
            )
        case TableKind.RAW_GAZE:
            return _normalize_raw_gaze(
                raw, schema, keep_columns=keep_columns, renormalizing=renormalizing
            )
        case _:
            assert_never(kind)


def _read_word_boxes(
    df: pd.DataFrame,
    words: pd.DataFrame,
    schema: dict[str, Any],
    names: dict[str, SourceName],
) -> None:
    """Write each word's box — ``x`` / ``y`` / ``width`` / ``height`` — onto
    ``df``, from its origin and size, or else from its four edges, and name
    what each was read from."""
    if all(schema.get(k) for k in _BOX_ORIGIN):
        for key in ("x", "y", "width", "height"):
            df[key] = _to_number(words[schema[key]])
            names[key] = SourceName((str(schema[key]),))
        return
    edges = {edge: str(schema[edge]) for edge in ("left", "right", "top", "bottom")}
    left, right, top, bottom = (_to_number(words[c]) for c in edges.values())
    df["x"] = left
    df["y"] = top
    df["width"] = right - left
    df["height"] = bottom - top
    names["x"] = SourceName((edges["left"],))
    names["y"] = SourceName((edges["top"],))
    for size, (far, near) in (
        ("width", ("right", "left")),
        ("height", ("bottom", "top")),
    ):
        names[size] = SourceName(
            (edges[far], edges[near]), CONVERTED, f"{edges[far]} − {edges[near]}"
        )


def _read_word_text(
    df: pd.DataFrame,
    words: pd.DataFrame,
    schema: dict[str, Any],
    word_key: pd.Series | None,
    names: dict[str, SourceName],
) -> None:
    """Write each word's ``text`` onto ``df``: the mapped Text, else a text
    Word ID, else ``w`` and the word's number; whitespace runs folded to one
    space."""
    if schema.get("text"):
        # A missing cell is an empty word, never NaN — pandas 3's
        # `astype(str)` keeps NaN as NaN, and every " ".join over a trial's text
        # downstream then raises on the float.
        text = words[schema["text"]]
        df["text"] = text.where(text.notna(), "").astype(str)
        names["text"] = SourceName((str(schema["text"]),))
    else:
        if word_key is not None:
            df["text"] = word_key.where(word_key.notna(), "").astype(str)
        else:
            df["text"] = df["word_id"].apply(
                lambda v: f"w{int(v)}" if pd.notna(v) else ""
            )
        names["text"] = SourceName((), GENERATED, "w0, w1 … from the word id")
    df["text"] = df["text"].str.replace(r"\s+", " ", regex=True).str.strip()


def _normalize_words(
    words: pd.DataFrame,
    schema: dict[str, Any],
    *,
    keep_columns: set[Any] | None,
    renormalizing: bool,
) -> Normalized:
    """:func:`normalize` for a Words table."""
    if not renormalizing:
        words = _drop_reserved_columns(words, schema, table="Words table")
        words = _cleaned(TableKind.WORDS, words, schema, keep_columns)
        _warn_cleaning(
            TableKind.WORDS, words, schema, keep_columns, table="Words table"
        )
    _warn_normalization_issues(words, schema, table="Words table")
    words = _drop_rows_missing_identity(words, schema)
    # The explicit index makes scalar assignments (e.g. the stimulus-level
    # participant placeholder) fill every row even when assigned first.
    df = pd.DataFrame(index=words.index)
    df, names = _read_identity(
        df, words, schema, kind=TableKind.WORDS, renormalizing=renormalizing
    )
    source_ids = words[schema["word_id"]]
    order = schema.get("word_order")
    word_id, word_key = read_word_ids(source_ids, as_keys=bool(order))
    if order and word_key is not None:
        if order == ROW_WORD_ORDER:
            df["word_order"] = _word_positions_in_file(df, word_key)
            names["word_order"] = SourceName(
                (), GENERATED, "the order of the words in the file"
            )
        else:
            df["word_order"] = _mapped_word_order(df, word_key, words[order])
            names["word_order"] = SourceName((str(order),))
        df["word_id"] = df["word_order"].where(word_key.notna())
        df[WORD_KEY] = word_key
    elif word_key is None:
        df["word_id"] = word_id
        if not pd.api.types.is_numeric_dtype(words[schema["word_id"]]):
            df[SOURCE_WORD_ID] = words[schema["word_id"]]
    else:
        # Text ids: the number every consumer joins and orders on is the
        # word's place in its text, and the id itself is kept beside it.
        df["word_id"] = _number_word_keys(df, word_key)
        df[WORD_KEY] = word_key
    names["word_id"] = SourceName((str(schema["word_id"]),))
    _read_word_text(df, words, schema, word_key, names)
    if line := schema.get("line"):
        df["line_idx"] = _to_number(words[line])
        names["line_idx"] = SourceName((str(line),))
    else:
        df["line_idx"] = 1
        names["line_idx"] = SourceName((), GENERATED, "1, a single line")
    _read_word_boxes(df, words, schema, names)

    emitted = _apply_optional_fields(
        df, words, WORD_OPTIONAL_FIELDS, keep_columns, names
    )
    if keep_columns is not None:
        # Never a `word_key` the mapping did not just read: a stored one
        # re-normalized under another Word ID would match by stale ids.
        _carry_extra_columns(
            df,
            words,
            keep_columns,
            schema_source_columns(schema) | emitted | {WORD_KEY},
        )
    # After the passthrough and the extras, so the mapping has the last
    # word on every measure it names.
    _apply_reading_measures(df, words, schema, names)
    _blank_unfixated_measures(df)
    _derive_total_skip(df, words, names, renormalizing=renormalizing)

    df = _preserve_composite_columns(df, words, schema["trial"])
    return Normalized(df, ColumnNames(names))


def _read_fixation_times(
    df: pd.DataFrame,
    fixations: pd.DataFrame,
    schema: dict[str, Any],
    names: dict[str, SourceName],
    *,
    renormalizing: bool,
) -> None:
    """Write each fixation's ``duration_ms`` and ``timestamp_ms`` onto ``df``.

    An unreadable duration or onset stays missing.
    `_warn_normalization_issues` names the column. A duration / onset in
    seconds (Gazepoint), microseconds (Tobii) or nanoseconds (Pupil Labs Neon)
    is read in milliseconds. With no onset mapped, a fixation's time is its
    order in its trial."""
    duration = schema.get("duration")
    if not duration:
        # No durations at all (a predicted or hand-placed scanpath): every
        # duration stays missing, never 0 ms, so nothing reads it as data.
        df["duration_ms"] = np.nan
        names["duration_ms"] = SourceName((), GENERATED, "not in the data")
        _read_fixation_onsets(df, fixations, schema, names)
        return
    unit = declared_unit(schema, "duration")
    duration_ms = _as_ms(_to_number(fixations[duration]), duration, unit)
    missing = duration_ms.isna()
    if renormalizing and duration == "duration_ms" and DURATION_MISSING in fixations:
        # Older caches stored missing durations as 0 ms with this mark.
        missing |= fixations[DURATION_MISSING].fillna(False).astype(bool)
    if missing.any():
        df[DURATION_MISSING] = missing
    df["duration_ms"] = duration_ms.mask(missing)
    names["duration_ms"] = _time_name(duration, unit)
    _read_fixation_onsets(df, fixations, schema, names)


def _read_fixation_onsets(
    df: pd.DataFrame,
    fixations: pd.DataFrame,
    schema: dict[str, Any],
    names: dict[str, SourceName],
) -> None:
    """Write each fixation's ``timestamp_ms``: its mapped onset, or its order."""
    if onset := schema.get("timestamp"):
        unit = declared_unit(schema, "timestamp")
        df["timestamp_ms"] = _as_ms(_to_number(fixations[onset]), onset, unit)
        names["timestamp_ms"] = _time_name(onset, unit)
    else:
        df["timestamp_ms"] = df.groupby(list(PARENT_KEY), sort=False).cumcount()
        names["timestamp_ms"] = SourceName(
            (), GENERATED, "the fixation's order in its trial"
        )


def _read_fixation_ids(
    df: pd.DataFrame,
    fixations: pd.DataFrame,
    schema: dict[str, Any],
    names: dict[str, SourceName],
) -> None:
    """Write each fixation's ``fixation_id`` (and ``screen_fixation_id``) and
    the ``word_id`` it was mapped to onto ``df``."""
    if fixation := schema.get("fixation_id"):
        df["fixation_id"] = fixations[fixation]
        names["fixation_id"] = SourceName((str(fixation),))
    else:
        df["fixation_id"] = df.groupby(list(PARENT_KEY), sort=False).cumcount().add(1)
        names["fixation_id"] = SourceName((), GENERATED, "1, 2, … per trial")

    if SCREEN_ID in df.columns:
        part_keys = grouping_columns(df)
        if SCREEN_FIXATION_ID not in df.columns:
            df[SCREEN_FIXATION_ID] = df.groupby(part_keys, sort=False).cumcount().add(1)

    if word := schema.get("word_id"):
        # Text ids are looked up in the Words table by harmonize_frames
        # (`match_text_word_ids`), which numbers them; until then, no number.
        df["word_id"], word_key = read_word_ids(
            fixations[word], as_keys=word == WORD_KEY or bool(schema.get("word_order"))
        )
        if word_key is not None:
            df[WORD_KEY] = word_key
        elif not pd.api.types.is_numeric_dtype(fixations[word]):
            # When only a subset of a mixed key vocabulary was fixated,
            # "01" and "1" must remain distinguishable until the join.
            df[SOURCE_WORD_ID] = fixations[word]
        names["word_id"] = SourceName((str(word),))
    else:
        df["word_id"] = np.nan
        names["word_id"] = SourceName((), COMPUTED, "assigned from the word boxes")


def _placed_from(schema: dict[str, Any], coord: str) -> str:
    """What an unmapped fixation ``coord`` is filled from (:func:`_within_word_x`)."""
    if coord == "x" and schema.get("landing_letter"):
        return "the fixated word's landing letter"
    if coord == "x" and schema.get("landing_offset"):
        return "the fixated word's box, at its landing offset"
    return "the fixated word's box center"


def _read_landing_positions(
    df: pd.DataFrame,
    fixations: pd.DataFrame,
    schema: dict[str, Any],
    names: dict[str, SourceName],
) -> None:
    """Write where in its word a fixation placed by Word ID alone landed
    (:func:`_within_word_x`), for each such column the mapping names."""
    for key, canonical in (
        ("landing_letter", LANDING_LETTER),
        ("landing_offset", LANDING_OFFSET),
    ):
        if column := schema.get(key):
            df[canonical] = _to_number(fixations[column])
            names[canonical] = SourceName((str(column),))


def in_fixation_order(frame: pd.DataFrame) -> pd.DataFrame:
    """Order one reading without moving a gap in its clock to the front or end."""
    if "timestamp_ms" not in frame or frame.empty:
        return frame
    if frame["timestamp_ms"].isna().any():
        if "order_in_trial" not in frame:
            return frame
        return frame.sort_values("order_in_trial", kind="stable")
    return frame.sort_values("timestamp_ms", kind="stable")


def _event_order(frame: pd.DataFrame, keys: list[str], clock: str) -> pd.Series:
    """Keep tied events stable, and keep file order only in groups with gaps."""
    groups = frame.groupby(keys, sort=False)
    order = groups[clock].rank(method="first", na_option="bottom")
    partial = _clock_gaps(frame, keys, clock)
    if partial.any():
        order = order.where(~partial, groups.cumcount().add(1))
    # A blank screen ID does not start a screen of its own.
    return order if order.isna().any() else order.astype("int64")


def _clock_gaps(frame: pd.DataFrame, keys: list[str], clock: str) -> pd.Series:
    """Which rows are in a ``keys`` group with a missing ``clock`` value."""
    missing = _missing_times(frame[clock])
    if not missing.any():
        return missing
    return missing.groupby([frame[key] for key in keys], sort=False).transform("any")


def _trial_order(frame: pd.DataFrame, keys: list[str], clock: str) -> pd.Series:
    """Each fixation's place in its trial (the ``keys`` group), from 1.

    A combined screen (`multipart.COMBINED_SCREEN`) holds the separate screens'
    fixations again, so the separate screens are numbered as if it were not
    there. Its own run on from the last fixation before it began: the combined
    question-and-answers screen starts at the question's first number."""
    combined = combined_rows(frame)
    if not combined.any():
        return _event_order(frame, keys, clock)
    # By position: a caller's row labels can repeat.
    labels, frame = frame.index, frame.reset_index(drop=True)
    combined = combined.set_axis(frame.index)
    apart = ~combined
    order = pd.Series(0, index=frame.index, dtype="int64")
    order[apart] = _event_order(frame[apart], keys, clock)
    screens = [*keys, SCREEN_ID] if SCREEN_ID in frame else keys
    # Both kinds of screen in time order (file order in a trial with gaps in
    # its clock), the combined one first where the two start together.
    placed = frame[keys].assign(
        _at=frame[clock].where(
            ~_clock_gaps(frame, keys, clock), _event_order(frame, keys, clock)
        ),
        _apart=apart,
    )
    placed = placed.sort_values(["_at", "_apart"], kind="stable")
    before = placed.groupby(keys, sort=False)["_apart"].cumsum().reindex(frame.index)
    shown = frame.loc[combined, screens].assign(_before=before[combined])
    offset = shown.groupby(screens, sort=False)["_before"].transform("min")
    order[combined] = _event_order(frame[combined], screens, clock) + offset
    return order.set_axis(labels)


def _preserve_screen_report(source: pd.DataFrame, target: pd.DataFrame) -> None:
    if omitted := source.attrs.get("omitted_screens"):
        target.attrs["omitted_screens"] = omitted


def _fixation_rows_read(fixations: pd.DataFrame, schema: dict[str, Any]) -> pd.Series:
    """The rows of a Fixations table the load reads: those with a participant
    and trial id that are fixations by the *Event type* mapping."""
    blank, unkeyed = _rows_missing_identity(fixations, schema)
    # On a stored frame too: an Edit that maps Event type to a column the
    # frame carried reads what an Add with that mapping reads.
    return (
        ~(blank | unkeyed) & fixation_events(fixations, schema, table="Fixations").keep
    )


def _cleaned_fixations(
    raw: pd.DataFrame, schema: dict[str, Any], keep_columns: set[Any] | None
) -> tuple[pd.DataFrame, Cleaned]:
    """A Fixations table as uploaded, without the pipeline's own columns, and
    cleaned as its mapping says; what is left to say of it is warned."""
    from .table_cleaning import clean

    raw = _drop_reserved_columns(raw, schema, table="Fixations")
    _warn_unnamed_participants(raw, schema, table="Fixations")
    cleaned = clean(TableKind.FIXATIONS, raw, schema, keep_columns)
    _warn_cleaning(
        TableKind.FIXATIONS, cleaned.frame, schema, keep_columns, table="Fixations"
    )
    return raw, cleaned


def _normalize_fixations(
    fixations: pd.DataFrame,
    schema: dict[str, Any],
    *,
    keep_columns: set[Any] | None,
    keep_source_cells: bool,
    renormalizing: bool,
) -> Normalized:
    """:func:`normalize` for a Fixations table."""
    source, rows = fixations, np.arange(len(fixations))
    if not renormalizing:
        source, cleaned = _cleaned_fixations(fixations, schema, keep_columns)
        fixations, rows = cleaned.frame, cleaned.rows
    _warn_normalization_issues(
        fixations,
        schema,
        table="Fixations",
        fixations=True,
        scaling=not renormalizing,
    )
    keep = _fixation_rows_read(fixations, schema)
    if not keep.all():
        rows = rows[keep.to_numpy()]
        fixations = fixations.loc[keep]
    # Explicit index so a constant participant placeholder fills every row.
    df = pd.DataFrame(index=fixations.index)
    if keep_source_cells:
        fixation_source.record_rows(df, source, rows, remap=renormalizing)
    df, names = _read_identity(
        df, fixations, schema, kind=TableKind.FIXATIONS, renormalizing=renormalizing
    )
    # X/Y may be unmapped for AOI-sequence datasets (no pixel coordinates) —
    # left NaN here and filled from word-box centers by harmonize_frames().
    for coord in ("x", "y"):
        if column := schema.get(coord):
            df[coord] = _to_number(fixations[column])
            names[coord] = SourceName((str(column),))
        else:
            df[coord] = np.nan
            names[coord] = SourceName((), COMPUTED, _placed_from(schema, coord))
    _scale_screen_fractions(df, fixations, schema, names, renormalizing=renormalizing)
    _read_fixation_times(df, fixations, schema, names, renormalizing=renormalizing)
    _read_fixation_ids(df, fixations, schema, names)
    _read_landing_positions(df, fixations, schema, names)

    # pass_index / saccade_type / saccade_amplitude / eye are not schema
    # fields — they ride through _apply_optional_fields (FIX_OPTIONAL_FIELDS) when
    # the data carries them. saccade_amplitude is also recomputed from X/Y by
    # measures.enrich_fixations when absent.
    emitted = _apply_optional_fields(
        df, fixations, FIX_OPTIONAL_FIELDS, keep_columns, names
    )
    if keep_columns is not None:
        _carry_extra_columns(  # never a stale `word_key` — see _normalize_words
            df,
            fixations,
            keep_columns,
            schema_source_columns(schema)
            | emitted
            | {
                WORD_KEY,
                DURATION_MISSING,
                *PLACED_COORDINATES.values(),
                PLACED_FROM_LANDING,
            }
            # Placement follows the mapping: an unmapped landing column of
            # the same name is never carried into the frame that places.
            | {LANDING_LETTER, LANDING_OFFSET}
            | fixation_source.PRIVATE_COLUMNS,
        )

    if keep_source_cells:
        fixation_source.record_cells(df, source.iloc[rows], schema, remap=renormalizing)
    df = _preserve_composite_columns(df, fixations, schema["trial"])
    word_source = schema.get("word_id")
    if renormalizing and word_source == "word_id" and FIX_WORD_ID_MAPPED in fixations:
        df[FIX_WORD_ID_MAPPED] = (
            fixations[FIX_WORD_ID_MAPPED].fillna(False).astype(bool)
        )
    else:
        df[FIX_WORD_ID_MAPPED] = bool(word_source)
    synthesized = _synthesized_timestamps(
        fixations, schema, renormalizing=renormalizing
    )
    df[TIMESTAMP_SYNTHESIZED] = False if synthesized is None else synthesized

    _preserve_screen_report(fixations, df)
    df["order_in_trial"] = _trial_order(df, list(PARENT_KEY), "timestamp_ms")
    if SCREEN_ID in df.columns:
        clock = SCREEN_TIMESTAMP if SCREEN_TIMESTAMP in df else "order_in_trial"
        df["order_in_screen"] = _event_order(df, grouping_columns(df), clock)
    return Normalized(df, ColumnNames(names))


# Canonical columns normalize produces for words / fixations. Used to
# build typed empty frames when a dataset ships only one of the two reports,
# so every downstream consumer can keep selecting columns unconditionally.
WORDS_CANONICAL_COLUMNS: dict[str, str] = {
    "participant_id": "object",
    "trial_id": "object",
    "text_id": "object",
    "word_id": "float64",
    "text": "object",
    "line_idx": "float64",
    "x": "float64",
    "y": "float64",
    "width": "float64",
    "height": "float64",
}
FIX_CANONICAL_COLUMNS: dict[str, str] = {
    "participant_id": "object",
    "trial_id": "object",
    "text_id": "object",
    "x": "float64",
    "y": "float64",
    "duration_ms": "float64",
    "timestamp_ms": "float64",
    "fixation_id": "float64",
    "word_id": "float64",
    "order_in_trial": "int64",
}


def empty_words_frame() -> pd.DataFrame:
    """An empty words frame with the canonical post-normalization columns."""
    return pd.DataFrame(
        {col: pd.Series(dtype=dt) for col, dt in WORDS_CANONICAL_COLUMNS.items()}
    )


def empty_fixations_frame() -> pd.DataFrame:
    """An empty fixations frame with the canonical post-normalization columns."""
    return pd.DataFrame(
        {col: pd.Series(dtype=dt) for col, dt in FIX_CANONICAL_COLUMNS.items()}
    )


# Identity columns recomputed (not carried) by a remap — see remap_normalized_frame.
# `unique_paragraph_id` is the files' own column, kept as an add keeps it: a
# mapped Text ID wins over it, and it is the text id only where none is mapped.
_REMAP_DERIVED_IDS = ("unique_trial_id", "unique_text_id")


def _composite_copies(
    frame: pd.DataFrame, stored_schema: dict[str, Any] | None, schema: dict[str, Any]
) -> list[str]:
    """The stored composite Trial ID's part columns that only copy a column
    the new mapping still uses (`remap_normalized_frame`): no field of the new
    mapping names the part, and one names a column with the same values row
    for row (a Participant column in the Trial ID). Decided by the values, so
    it holds whether the stored mapping names the files' columns (after an
    add) or the stored frame's (after an edit), and a part whose field the new
    mapping clears stays, as the only copy of its values."""
    if not stored_schema:
        return []
    parts = trial_mapping_columns(stored_schema.get("trial") or [])
    if len(parts) < 2:
        return []
    referenced = set(schema_source_columns(schema))
    used = [
        value
        for field, value in column_fields(schema).items()
        if field != "trial" and isinstance(value, str) and value in frame.columns
    ]

    def copies(part: str) -> bool:
        values = frame[part].astype(str)
        return any(
            column != part and frame[column].astype(str).equals(values)
            for column in used
        )

    return [
        part
        for part in parts
        if part in frame.columns and part not in referenced and copies(part)
    ]


def repeat_bases(fixations: pd.DataFrame | None) -> dict[Any, Any]:
    """Base IDs explicitly recorded in a saved dataset. Treat every literal ID as opaque."""
    if fixations is None or fixations.empty or "trial_id" not in fixations:
        return {}
    if "participant_id" not in fixations.columns:
        return {}
    if BASE_TRIAL_ID in fixations.columns:
        pairs = fixations[["participant_id", "trial_id", BASE_TRIAL_ID]]
        pairs = pairs.dropna().drop_duplicates().astype(str)
        pairs = pairs[pairs["trial_id"] != pairs[BASE_TRIAL_ID]]
        return dict(
            zip(
                zip(pairs["participant_id"], pairs["trial_id"]),
                pairs[BASE_TRIAL_ID],
            )
        )
    return {}


def _map_repeats(frame: pd.DataFrame, repeat_of: dict[Any, Any]) -> pd.Series:
    """``frame``'s trial ids with each repeat replaced by its base, looked up
    per ``(reader, trial)`` in a :func:`repeat_bases` mapping."""
    ids = frame["trial_id"].astype(str)
    if not repeat_of or "participant_id" not in frame.columns:
        return ids
    table = pd.Series(
        list(repeat_of.values()), index=pd.MultiIndex.from_tuples(list(repeat_of))
    )
    wanted = pd.MultiIndex.from_arrays([frame["participant_id"].astype(str), ids])
    found = table.reindex(wanted).to_numpy()
    return pd.Series(np.where(pd.isna(found), ids.to_numpy(), found), index=frame.index)


def _synthesized_timestamps(
    fixations: pd.DataFrame, schema: dict[str, Any], *, renormalizing: bool
) -> pd.Series | None:
    """The :data:`TIMESTAMP_SYNTHESIZED` flags for a normalized fixations frame.

    Every row when no onset is mapped, otherwise the missing or nonfinite cells.
    A remap that keeps the stored
    ``timestamp_ms`` as the onset keeps the stored flags — those numbers are
    still the ones normalization made up. ``None`` when the timestamps are
    the data's own."""
    onset = schema.get("timestamp")
    if not onset:
        return pd.Series(True, index=fixations.index)
    missing = (
        synthesized_onset_mask(fixations)
        if renormalizing and onset == "timestamp_ms"
        else _missing_times(_to_number(fixations[onset]))
    )
    return missing if missing.any() else None


def remap_normalized_frame(
    frame: pd.DataFrame,
    schema: dict[str, str | None],
    *,
    kind: TableName,
    repeat_of: dict[str, Any] | None = None,
    stored_schema: dict[str, Any] | None = None,
) -> Normalized:
    """Re-derive an already-normalized frame under a new column mapping.

    Stored datasets keep only their post-normalization frames — canonical column
    names (``duration_ms``, ``x``, ``word_id``, …) plus any kept extras; the
    original upload columns are gone. To change the mapping without re-uploading,
    re-run :func:`normalize` over the *normalized* frame, treating its
    current columns as the source universe. ``schema`` therefore references
    canonical/extra column names (e.g. ``{"duration": "duration_ms",
    "trial": "trial_id", ...}``), and the names that come back name the stored
    frame's columns (:meth:`ColumnNames.through` reads them back to the files').

    The precomputed identity columns (``unique_trial_id`` etc.) are dropped first
    so the new Trial/Text mapping is authoritative: otherwise :func:`normalize`
    would keep deriving ``trial_id`` from the existing ``unique_trial_id`` and
    silently ignore a changed Trial ID pick. A derived-id column the new schema
    *references* is NOT dropped, though: dropping a chosen component would make
    ``trial_id_series`` raise ``KeyError``. Every surviving column is kept
    (``keep_columns`` = all current columns) so the remap only reassigns roles
    and never drops data that already survived the first normalization. After
    normalization a ``unique_trial_id`` / ``unique_text_id`` the files gave
    the stored frame is restored (= ``trial_id`` / ``text_id``) when the
    single-column path didn't set it, and no other is added, so an edited
    dataset holds the ``unique_*`` ids adding the files with the new mapping
    gives. ``stored_schema`` is the mapping the stored frame was made with: a
    ``unique_trial_id`` its composite Trial ID derived is not the files', and
    is not restored once the new Trial ID is one column; and a part of that
    composite that another field also mapped (a Participant column in the
    Trial ID) is a copy of that field's column, dropped once no mapping uses
    it, as adding the files with the new mapping holds it only as that field.

    A **words** frame remapped with no Participant is a stimulus-level
    Words table, exactly as it was at import — :func:`normalize` re-flags it for
    ``broadcast_stimulus_words``. But the stored frame was *already* broadcast
    (one copy of every trial's words per reader), so only the first reader's
    copy of each trial is kept here, and the caller must run
    ``harmonize_frames`` to broadcast it again. Skipping either step breaks the
    dataset: without the collapse every reader gets every reader's boxes;
    without the harmonize every word is left on the ``""`` placeholder reader,
    so no trial finds its boxes and the scanpath plot loses its AOIs and its
    text. The collapse picks a *reader*, never a key: deduplicating on
    ``word_id`` would also merge rows that are not copies at all — character
    AOIs sharing a word id, or ids that do not parse as numbers and all fold to
    NaN."""
    # A text taken from the Words table is not the stored table's own: the
    # remap reads the fallback, and harmonizing takes the text afresh.
    frame = _drop_adopted_texts(frame)
    referenced = schema_source_columns(schema)
    derived = list(_REMAP_DERIVED_IDS)
    if trial_mapping_columns(schema.get("trial") or []) != ["trial_id"]:
        # A stored link belongs to its original mapping.
        derived.append(BASE_TRIAL_ID)
    working = frame.drop(
        columns=[c for c in derived if c in frame.columns and c not in referenced]
    )
    if (
        kind == "fixations"
        and repeat_of
        and BASE_TRIAL_ID not in working.columns
        and BASE_TRIAL_ID not in derived
    ):
        # A fixations frame stored without `_base_trial_id` (by an older
        # version): give its
        # repeats the id they were recorded under, so the join still finds
        # their boxes after the save.
        bases = _map_repeats(working, repeat_of)
        if (bases != working["trial_id"].astype(str)).any():
            working = working.assign(**{BASE_TRIAL_ID: bases})
    if (
        kind == "words"
        and not schema.get("participant")
        and "participant_id" in working.columns
        and "trial_id" in working.columns
        and not working.empty
    ):
        reading = working.groupby(list(PARENT_KEY), sort=False, dropna=False).ngroup()
        if AOI_TRIAL_ID in working.columns:
            # Broadcast here: each copy names the AOI trial it came
            # from, whichever route it took — so one reading's copy of each AOI
            # trial, stamped back with that trial's own id, *is* the stimulus
            # table again. No guessing from content, no suffixed repeats left.
            copy_keys = [AOI_TRIAL_ID, *[SCREEN_ID] * (SCREEN_ID in working.columns)]
        else:
            # Stored without the provenance column (by an older version):
            # joined by trial id, so the
            # readers of a stimulus share its trial id — except a repeat, whose
            # copy carries its `_r2` id. Fold it back into the trial it copied
            # (`repeat_of`, from the fixations), or it would become a phantom
            # AOI trial of its own and make its text ambiguous for good.
            # One reading's copy — its reader *and* its own (stored) trial id,
            # so a reader's repeat is not kept as a second copy.
            if repeat_of:
                working = working.assign(trial_id=_map_repeats(working, repeat_of))
            copy_keys = [c for c in ("trial_id", SCREEN_ID) if c in working.columns]
        first = reading.groupby(
            [working[c] for c in copy_keys], dropna=False, sort=False
        ).transform("first")
        working = working[reading == first]
        if AOI_TRIAL_ID in working.columns:
            working = working.assign(trial_id=working[AOI_TRIAL_ID]).drop(
                columns=[AOI_TRIAL_ID]
            )
    # Last, after the collapse and the repeat ids above, which read
    # `participant_id`: a part named so would be the column itself.
    working = working.drop(columns=_composite_copies(working, stored_schema, schema))
    result, names = normalize(
        TableKind(kind),
        working,
        schema,
        keep_columns=set(working.columns),
        keep_source_cells=fixation_source.SOURCE_ROW in working,
        renormalizing=True,
    )
    # The ids the files themselves gave this frame, restored from the new
    # mapping's `trial_id` / `text_id` when the single-column path did not set
    # them. A composite Trial ID derives its own `unique_trial_id`, which the
    # files did not have, so it is not restored once the Trial ID is one column.
    stored_trial = trial_mapping_columns((stored_schema or {}).get("trial") or [])
    for unique, plain in (
        ("unique_trial_id", "trial_id"),
        ("unique_text_id", "text_id"),
    ):
        derived_by_composite = unique == "unique_trial_id" and len(stored_trial) > 1
        if (
            unique in frame.columns
            and not derived_by_composite
            and unique not in result.columns
            and plain in result
        ):
            result[unique] = result[plain]
            names = ColumnNames({**names.entries, unique: names.entries[plain]})
    return Normalized(result, names)


def _union_column_values(
    words: pd.DataFrame, fixations: pd.DataFrame, column: str
) -> list[Any]:
    """Sorted union of a column's values across both frames (either may be
    empty — single-report datasets have words or fixations, not both)."""
    values: set[Any] = set()
    for df in (words, fixations):
        if df is not None and not df.empty and column in df.columns:
            values.update(df[column].unique())
    return sorted(values)


def filter_data(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    filters: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    # When the participant/trial selection covers the whole frame (the default —
    # any narrowing already happened upstream in filter_trials), skip the two
    # O(n) membership masks entirely; only the optional fixation-level filters
    # below apply. ``default_filters`` sets the cover-all flags.
    cover_all = bool(
        filters.get("_participants_cover_all") and filters.get("_trials_cover_all")
    )
    if cover_all:
        # participant/trial cover the whole frame and default_filters set the
        # pass/saccade/eye filters to their full value sets (no-ops), so nothing
        # can narrow the fixations — return the frames untouched (no full-frame
        # mask, no copy), the common large-upload case.
        return words, fixations

    # As in `filter_trials`: only a missing key means "every participant". An
    # explicit empty list is a narrowing that matches nobody.
    participants = filters.get("participants")
    if participants is None:
        participants = _union_column_values(words, fixations, "participant_id")
    trials = filters.get("trials") or _union_column_values(words, fixations, "trial_id")
    word_mask = words["participant_id"].isin(participants) & words["trial_id"].isin(
        trials
    )
    words_filtered = words[word_mask]
    fix_mask = fixations["participant_id"].isin(participants) & fixations[
        "trial_id"
    ].isin(trials)
    if "pass_index" in fixations.columns:
        pass_indices = filters.get("pass_indices")
        if pass_indices:
            fix_mask &= fixations["pass_index"].isin(pass_indices)
    if "saccade_type" in fixations.columns:
        saccade_types = filters.get("saccade_types")
        if saccade_types:
            fix_mask &= fixations["saccade_type"].isin(saccade_types)
    if "eye" in fixations.columns:
        eyes = filters.get("eyes")
        if eyes:
            fix_mask &= fixations["eye"].isin(eyes)
    fixations_filtered = fixations[fix_mask]
    return words_filtered, fixations_filtered


@dataclass(frozen=True)
class TrialSelection:
    """What the trial-level filters keep, resolved to readings.

    A condition such as ``difficulty_level`` may live on the Words table only,
    the Fixations table only, or both. Filtering each table by its own column
    would leave the other table's rows of an excluded reading in place, and the
    trial pool — built from every table — would keep offering it. So each
    filter is decided once per reading, ``(participant_id, trial_id)``, from
    the tables that carry its column, and that one answer is applied to every
    table.

    ``kept`` are the readings the tables know that the filters keep. A reading
    neither of them knows (one only the raw-gaze samples have) has no value for
    any filter, so it survives exactly when ``keeps_unknown``
    (`raw_gaze_in_pool(keep_unknown=)`): a category never matches a missing
    value, while a range keeps one unless its *Keep unknown values* is off.
    ``conflicts`` maps a column to the readings whose two tables disagree about
    it — one says the reading is in the selection, the other that it is not.
    They are left out, never decided for one table, and the caller reports
    them.
    """

    kept: frozenset[Any]
    keeps_unknown: bool = True
    conflicts: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TrialFilterResult:
    """`select_trials`' answer: the narrowed frames and how they were decided.

    ``selection`` is ``None`` when no condition or range filter applied (no
    filter set, or none on a column either table carries) — then nothing about
    the readings was decided beyond the participant narrowing.
    """

    words: pd.DataFrame
    fixations: pd.DataFrame
    selection: TrialSelection | None = None

    @property
    def conflicts(self) -> dict[str, Any]:
        return self.selection.conflicts if self.selection is not None else {}


#: The columns a reading is keyed by.
READING_KEY_COLUMNS = ("participant_id", "trial_id")

#: `distinct_key_codes`' memo, ``(id(frame), columns) → (weak ref,
#: fingerprint, codes, keys)``, kept across reruns for the frames
#: `_STABLE_FINGERPRINTS` knows. An entry answers only while its frame still
#: has that fingerprint, so a frame held for one call (`frames_held`) and
#: edited before the next is grouped again. The weak ref makes the `id()` key
#: safe — a collected frame's id may be reissued, but its ref is dead — and
#: dead entries are swept before a live one is evicted.
_KEY_CODES_MEMO: OrderedDict[Any, Any] = OrderedDict()
_KEY_CODES_LOCK = threading.Lock()
#: Live frames worth remembering at once: the pool and the filtered pool (two
#: tables each), Compare's B, a group's frames. The codes are 4 bytes a row.
_KEY_CODES_MAX = 12


def distinct_key_codes(
    frame: pd.DataFrame, columns: Sequence[str] = READING_KEY_COLUMNS
) -> tuple[np.ndarray, pd.Index]:
    """Each row of ``frame`` as a code into its distinct ``columns`` keys.

    Returns ``(codes, keys)``: ``keys[codes[i]]`` is row ``i``'s key, the keys
    spelled as strings (a ``MultiIndex`` for several columns), as `trial_keys`
    compares them. One grouping pass on the columns as they are (~30 ms per
    million rows; stringifying every row first costs 20× that on numeric ids),
    then a lookup per *distinct* key — so the trial filters, a group's mask
    and the trial pool each cost a ``bincount`` or an index lookup on a frame
    whose codes are known. Remembered across reruns for a frame the
    fingerprint registry knows (`_KEY_CODES_MEMO`); any other frame is grouped
    on every call, so one edited in place between calls is seen.
    """
    columns = tuple(columns)
    if not _known(frame):
        return _group_key_codes(frame, columns)
    fingerprint = frame_fingerprint(frame)
    ident = (id(frame), columns)
    with _KEY_CODES_LOCK:
        hit = _KEY_CODES_MEMO.get(ident)
        if hit is not None and hit[0]() is frame and hit[1] == fingerprint:
            _KEY_CODES_MEMO.move_to_end(ident)
            return hit[2], hit[3]
    codes, keys = _group_key_codes(frame, columns)
    with _KEY_CODES_LOCK:
        for dead in [k for k, entry in _KEY_CODES_MEMO.items() if entry[0]() is None]:
            del _KEY_CODES_MEMO[dead]
        while len(_KEY_CODES_MEMO) >= _KEY_CODES_MAX:
            _KEY_CODES_MEMO.popitem(last=False)
        _KEY_CODES_MEMO[ident] = (weakref.ref(frame), fingerprint, codes, keys)
    return codes, keys


def _group_key_codes(
    frame: pd.DataFrame, columns: tuple[str, ...]
) -> tuple[np.ndarray, pd.Index]:
    grouped = frame.groupby(
        [frame[c].rename(c) for c in columns], sort=False, dropna=False
    )
    codes = grouped.ngroup().to_numpy().astype(np.int32, copy=False)
    keys = grouped.size().index
    if isinstance(keys, pd.MultiIndex):
        keys = pd.MultiIndex.from_arrays(
            [keys.get_level_values(i).astype(str) for i in range(keys.nlevels)],
            names=columns,
        )
    else:
        keys = keys.astype(str)
    if not keys.is_unique:
        # Two spellings of one id (1 and "1" in an object column) are one key.
        remap, keys = keys.factorize()
        codes = remap[codes].astype(np.int32, copy=False)
    return codes, cast("pd.Index", keys)


def carries_mapped_text(frame: pd.DataFrame) -> bool:
    """Whether ``frame``'s ``text_id`` came from a mapped Text ID.

    Read off ``_text_id_mapped`` only, so it is one pass over a boolean column:
    a frame without the flag (built by hand, or stored by an older version)
    counts as mapped."""
    if TEXT_ID_MAPPED not in frame.columns:
        return True
    return bool(frame[TEXT_ID_MAPPED].fillna(False).astype(bool).any())


#: The text columns a trial-id fallback can fill (see `carries_mapped_text`).
_TEXT_COLUMNS = ("text_id", "unique_text_id")

#: The columns that name the text a reading was of, most specific first.
TEXT_ID_COLUMNS = ("unique_text_id", "text_id", "unique_paragraph_id", "paragraph_id")


def text_column(frame: pd.DataFrame, *, trial_fallback: bool = False) -> str | None:
    """The column naming the text each row of ``frame`` was read from, or
    ``None`` when ``frame`` names no text.

    The first of `TEXT_ID_COLUMNS` it carries, unless its ``text_id`` is
    only the trial-id fallback (`carries_mapped_text`): then it names no
    text, since readings that share that id may have read different texts. Every view that groups, matches, filters or exports
    by text reads its column here. ``trial_fallback=True`` returns that
    fallback column too, for a view that checks per selection whether its
    readings share one text (the Corpus Analysis word views)."""
    if not trial_fallback and not carries_mapped_text(frame):
        # Unmapped, ``text_id`` is the fallback; and a kept paragraph column is
        # an index within an article, which merges different texts.
        return None
    return next((c for c in TEXT_ID_COLUMNS if c in frame.columns), None)


def _filter_owners(frames: list[pd.DataFrame], column: str) -> list[pd.DataFrame]:
    """The frames whose ``column`` decides a filter on it.

    Every frame that carries it — except that a ``text_id`` which is only the
    trial-id fallback (no Text ID mapped on that table) is not a text, so it
    gives way to a table that has a real one rather than disagree with it."""
    carriers = [f for f in frames if column in f.columns]
    if column in _TEXT_COLUMNS and len(carriers) > 1:
        real = [f for f in carriers if carries_mapped_text(f)]
        if real:
            return real
    return carriers


#: One trial filter `_resolve_trial_filters` applies: the column, its test
#: (per row: matches, holds a value), whether a reading with no value is kept,
#: and the frames that carry the column.
_FilterRule = tuple[str, Callable[[pd.Series], tuple[Any, ...]], bool, list[Any]]


def _membership_rules(
    usable: list[pd.DataFrame], metadata: dict[str, Any] | None, *, as_text: bool
) -> list[_FilterRule]:
    """A `_FilterRule` per condition in ``metadata`` that a frame carries."""
    rules: list[_FilterRule] = []
    for col, allowed in (metadata or {}).items():
        if not allowed:
            continue
        owners = _filter_owners(usable, col)
        if owners:
            allowed = {str(v) for v in allowed} if as_text else set(allowed)

            def _member(
                values: pd.Series, a: set[Any] = allowed
            ) -> tuple[np.ndarray, np.ndarray]:
                compared = values.astype(str) if as_text else values
                return compared.isin(a).to_numpy(), values.notna().to_numpy()

            rules.append((col, _member, False, owners))
    return rules


def _range_rules(
    usable: list[pd.DataFrame], ranges: dict[str, Any] | None, dropping: set[str]
) -> list[_FilterRule]:
    """A `_FilterRule` per range in ``ranges`` that a frame carries."""
    rules: list[_FilterRule] = []
    for col, bounds in (ranges or {}).items():
        if not bounds:
            continue
        owners = _filter_owners(usable, col)
        if owners:
            lo, hi = bounds

            def _in_range(
                values: pd.Series, lo: float = lo, hi: float = hi
            ) -> tuple[np.ndarray, np.ndarray]:
                numbers = pd.to_numeric(values, errors="coerce")
                # A nullable dtype answers <NA> for a missing value; that is a
                # "no", the same as NaN's.
                inside = numbers.between(lo, hi).fillna(False).astype(bool)
                return inside.to_numpy(), numbers.notna().to_numpy()

            # A range is a narrowing control, so a reading with no value
            # is kept unless *Keep unknown values* is off for this column.
            rules.append((col, _in_range, col not in dropping, owners))
    return rules


def _apply_filter_rules(
    rules: list[_FilterRule], row_codes: dict[int, np.ndarray], universe: pd.Index
) -> tuple[np.ndarray, bool, dict[str, tuple[Any, ...]]]:
    """The readings of ``universe`` every rule keeps, whether a reading with no
    value can be kept, and the readings each column's tables disagree on."""
    n = len(universe)
    keep = np.ones(n, dtype=bool)
    keeps_unknown = True
    conflicts: dict[str, tuple[Any, ...]] = {}
    for col, rule, keep_unvalued, owners in rules:
        matched = np.zeros(n, dtype=bool)
        refuted = np.zeros(n, dtype=bool)
        for frame in owners:
            ucodes = row_codes[id(frame)]
            hit, valued = rule(frame[col])
            in_this = np.bincount(ucodes[hit], minlength=n) > 0
            valued_here = np.bincount(ucodes[valued], minlength=n) > 0
            matched |= in_this
            # This table has a value for the reading and none of it matches.
            refuted |= valued_here & ~in_this
        disputed = matched & refuted
        if disputed.any():
            conflicts[col] = tuple(sorted(universe[disputed]))
        decided = matched & ~refuted
        if keep_unvalued:
            decided |= ~(matched | refuted)
        else:
            keeps_unknown = False
        keep &= decided
    return keep, keeps_unknown, conflicts


def _resolve_trial_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    metadata: dict[str, Any] | None,
    ranges: dict[str, Any] | None,
    drop_unknown: Iterable[str] | None,
    *,
    as_text: bool = False,
) -> tuple[TrialSelection, list[np.ndarray | None]] | None:
    """The selection the condition + range filters make, and a row mask per frame.

    ``None`` when no filter applies to a column either frame carries. The masks
    line up with ``(words, fixations)``; ``None`` for a frame that cannot be
    keyed by reading (no ids), which is left as it is. ``as_text`` compares a
    condition's values as strings (`aggregation.group_mask`'s rule).
    """
    dropping = set(drop_unknown or ())
    frames = [words, fixations]
    keyed = [
        f is not None
        and not f.empty
        and "participant_id" in f.columns
        and "trial_id" in f.columns
        for f in frames
    ]
    usable = [f for f, ok in zip(frames, keyed) if ok]
    rules = [
        *_membership_rules(usable, metadata, as_text=as_text),
        *_range_rules(usable, ranges, dropping),
    ]
    if not rules:
        return None
    codes = {id(f): distinct_key_codes(f) for f in usable}
    universe = codes[id(usable[0])][1]
    for f in usable[1:]:
        universe = universe.union(codes[id(f)][1], sort=False)
    # Each frame's rows as codes into the readings both frames know.
    row_codes = {
        key: universe.get_indexer(readings)[local]
        for key, (local, readings) in codes.items()
    }
    keep, keeps_unknown, conflicts = _apply_filter_rules(rules, row_codes, universe)
    selection = TrialSelection(
        kept=frozenset(universe[keep]),
        keeps_unknown=keeps_unknown,
        conflicts=conflicts,
    )
    masks = [keep[row_codes[id(f)]] if ok else None for f, ok in zip(frames, keyed)]
    return selection, masks


def select_trials(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    participants: Collection[Any] | None = None,
    metadata: dict[str, set[Any]] | None = None,
    ranges: dict[str, tuple[float, float]] | None = None,
    drop_unknown: Iterable[str] | None = None,
) -> TrialFilterResult:
    """Narrow words + fixations by participant and by trial-level filters.

    ``metadata`` maps a column name to the set of allowed values (membership).
    A falsy selection means "no constraint". ``ranges`` is the
    *continuous* counterpart: column → ``(lo, hi)`` inclusive bounds for a
    numeric trial-level column. **A reading with no value survives a range**:
    a range is a narrowing control, so a reader missing a comprehension score
    is not what the user asked to exclude. ``drop_unknown`` names the ranged
    columns whose researcher unticked *Keep unknown values*: there, a reading
    with no value is left out with the rest.

    Every condition and range is decided **per reading**, from whichever
    of the two tables carries its column, and the answer applies to both —
    a filter on a column only the Words table has narrows the fixations too.
    A reading the deciding tables disagree on is left out and listed in the
    result's ``conflicts`` (see :class:`TrialSelection`). A column neither table
    carries is ignored.
    """
    w, f = words, fixations
    # The conditions are decided on the whole pool, before the participants
    # narrow it: which tables decide a condition must not depend on the other
    # filters, or picking readers whose Words rows are none would leave a
    # Words-only condition no table to decide it, and adding a filter would
    # bring back a reading the condition alone leaves out.
    resolved = _resolve_trial_filters(w, f, metadata, ranges, drop_unknown)
    selection = None
    if resolved is not None:
        selection, (word_mask, fix_mask) = resolved
        if word_mask is not None and not word_mask.all():
            w = w[word_mask]
        if fix_mask is not None and not fix_mask.all():
            f = f[fix_mask]
    # `None` is "no constraint"; an **empty list is a constraint that nothing
    # satisfies** and must empty the pool. The metadata narrowing intersects
    # sets and can legitimately land on zero readers — a falsy test would
    # silently apply no filter at all, so an impossible combination would show
    # the *whole* corpus.
    if participants is not None:
        # participant_id is already string after normalization (as the metadata
        # filters also assume), so skip a full-column .astype(str) recast.
        keep = set(map(str, participants))
        w = w[w["participant_id"].isin(keep)]
        f = f[f["participant_id"].isin(keep)]
        if selection is not None:
            selection = _selection_of_readers(selection, keep)
    if selection is None:
        return TrialFilterResult(w, f)
    return TrialFilterResult(w, f, selection)


def _selection_of_readers(
    selection: TrialSelection, readers: set[Any]
) -> TrialSelection:
    """``selection`` with only the readings of ``readers``: what it kept, and
    the conflicts the caller reports."""
    conflicts = {
        column: tuple(key for key in keys if key[0] in readers)
        for column, keys in selection.conflicts.items()
    }
    return replace(
        selection,
        kept=frozenset(key for key in selection.kept if key[0] in readers),
        conflicts={column: keys for column, keys in conflicts.items() if keys},
    )


def filter_trials(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    participants: Collection[Any] | None = None,
    metadata: dict[str, set[Any]] | None = None,
    ranges: dict[str, tuple[float, float]] | None = None,
    drop_unknown: Iterable[str] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`select_trials`' two frames — for a caller that reports no conflicts."""
    result = select_trials(
        words,
        fixations,
        participants=participants,
        metadata=metadata,
        ranges=ranges,
        drop_unknown=drop_unknown,
    )
    return result.words, result.fixations


def select_trials_cached(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    trial_filters: TrialFilters,
    *,
    slot: str,
) -> TrialFilterResult:
    """`select_trials` over a pool, worked out once per filter change.

    Deciding each filter per reading is a grouping pass over each table, so
    the answer is kept in the `frame_cache` ``slot`` — one per pool (the
    app's, Compare's B), or they would evict each other every rerun — and a
    rerun under the same filters gets the same frames back. With no filter set
    the frames come back as they are and the slot is emptied, so it does not
    hold a filtered copy of a pool nobody is narrowing any more.
    """
    params = trial_filters.select_params()
    participants, metadata, ranges, drop_unknown = params
    if participants is None and not metadata and not ranges:
        forget_frame_cache(slot)
        return TrialFilterResult(words, fixations)
    key = (
        frame_fingerprint(words),
        frame_fingerprint(fixations),
        hashable_key(params),
    )

    def _build() -> tuple[Any, ...]:
        progress.report()  # a miss is work: a gated card over it may show
        result = select_trials(
            words,
            fixations,
            participants=participants,
            metadata=metadata,
            ranges=ranges,
            drop_unknown=drop_unknown,
        )
        # A tuple, so `frame_cache` names the two frames by its key.
        return result.words, result.fixations, result.selection

    return TrialFilterResult(*frame_cache(slot, key, _build))


def eye_rows_cached(frame: pd.DataFrame, eye: str | None, *, slot: str) -> pd.DataFrame:
    """`choose_eye` over a pool's table, worked out once per change of the
    table or of the eye.

    The table is read in full (the samples run to millions of rows), so, as in
    `filter_to_keys_cached`, the answer is kept in the `frame_cache` ``slot``
    (one per table) and named by its input. Every eye returns the table as it
    is and empties the slot.
    """
    if eye is None or eye == BOTH_EYES:
        forget_frame_cache(slot)
        return frame

    def _build() -> pd.DataFrame:
        progress.report()  # a miss is work: a gated card over it may show
        return choose_eye(frame, eye)

    chosen = frame_cache(slot, (frame_fingerprint(frame), eye), _build)
    assign_derived(chosen, "choose_eye", frame, eye)
    return chosen


def separate_screens(frame: pd.DataFrame) -> pd.DataFrame:
    """`multipart.counted_once`, named by its source for the caches."""
    kept = counted_once(frame)
    assign_derived(kept, "separate_screens", frame)
    return kept


def separate_screens_cached(frame: pd.DataFrame, *, slot: str) -> pd.DataFrame:
    """`separate_screens` over a pool's table: ``frame`` without its combined
    screens, worked out once per change of the table.

    As in `eye_rows_cached`, the answer is kept in the `frame_cache` ``slot``
    and named by its input, so a rerun hands on the same table. A table with no
    combined screens comes back as it is and empties the slot."""
    if COMBINED_SCREEN not in frame.columns:
        forget_frame_cache(slot)
        return frame

    def _build() -> pd.DataFrame:
        progress.report()  # a miss is work: a gated card over it may show
        return separate_screens(frame)

    kept = frame_cache(slot, (frame_fingerprint(frame),), _build)
    assign_derived(kept, "separate_screens", frame)
    return kept


def filter_to_keys_cached(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    keys: Iterable[tuple[str, ...]] | None,
    *,
    slot: str,
    digest: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`filter_to_keys` over a pool, worked out once per change of the frames
    or of the readings it keeps.

    Both tables are read in full, so, as in `select_trials_cached`, the answer
    is kept in the `frame_cache` ``slot`` (one per narrowing step and pool)
    and the new frames are named by their inputs. With ``keys`` of ``None`` the
    frames come back as they are and the slot is emptied.

    The kept readings enter the key and the name as their `set_digest`, worked
    out once (or passed as ``digest`` by a caller that has it): on a full
    corpus the set holds tens of thousands of readings, and hashing it is the
    cost of a rerun this step exists to save.
    """
    if keys is None:
        forget_frame_cache(slot)
        return words, fixations
    keys = set(keys)
    digest = digest or set_digest(keys)
    pool = (words, fixations)

    def _build() -> tuple[pd.DataFrame, pd.DataFrame]:
        progress.report()  # a miss is work: a gated card over it may show
        return filter_to_keys(words, fixations, keys)

    narrowed = frame_cache(
        slot,
        (frame_fingerprint(words), frame_fingerprint(fixations), digest),
        _build,
    )
    assign_derived(narrowed, "filter_to_keys", pool, digest)
    return narrowed


def select_readings(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    conditions: dict[str, Any],
) -> TrialSelection | None:
    """The readings matching every ``{column: allowed values}`` condition.

    The trial filters' rule (`select_trials`) for a Corpus Analysis cohort:
    each condition is decided per reading from the tables that carry its
    column, values compared as strings like `aggregation.group_mask` does, and
    a reading the tables disagree on is left out (``conflicts``). ``None`` when
    no condition names a column either table carries.
    """
    empty = pd.DataFrame()
    resolved = _resolve_trial_filters(
        words if words is not None else empty,
        fixations if fixations is not None else empty,
        conditions,
        None,
        None,
        as_text=True,
    )
    return None if resolved is None else resolved[0]


def trial_filter_conflict_note(
    conflicts: dict[str, Any],
    label: Callable[[str], str] = str,
    *,
    subject: str | None = None,
    limit: int = 3,
) -> str:
    """One sentence per filtered column whose two tables disagree.

    ``label`` names a column for the reader (the app passes the dataset's own
    names); ``subject`` is what leaves the trials out — the column's filter by
    default, a cohort's name for a Corpus Analysis group. Empty when there is
    nothing to report.
    """
    lines = []
    for col, readings in conflicts.items():
        shown = ", ".join(f"{p} · {t}" for p, t in readings[:limit])
        more = f", … (+{len(readings) - limit} more)" if len(readings) > limit else ""
        one = len(readings) == 1
        lines.append(
            f"**{plural(len(readings), 'trial')}** {'has' if one else 'have'} "
            f"a different {label(col)} in the Words table than in the Fixations "
            f"table, so {subject or f'the {label(col)} filter'} leaves "
            f"{'it' if one else 'them'} out ({shown}{more})."
        )
    return " ".join(lines)


def trial_keys(frame: pd.DataFrame | None) -> set[Any]:
    """The distinct ``(participant_id, trial_id)`` string keys a frame carries.

    Deduplicates before materializing the tuples, so it stays cheap on a
    sample-level table (raw gaze) where every trial spans thousands of rows.
    A missing/empty frame, or one without both id columns, yields an empty set.
    """
    if frame is None or frame.empty:
        return set()
    if "participant_id" not in frame.columns or "trial_id" not in frame.columns:
        return set()
    pairs = frame[["participant_id", "trial_id"]].drop_duplicates()
    return {
        (str(p), str(t)) for p, t in zip(pairs["participant_id"], pairs["trial_id"])
    }


def names_readings(frame: pd.DataFrame | None) -> TypeGuard[pd.DataFrame]:
    """Whether ``frame``'s rows are readings a trial pool may list.

    Not a stimulus-level Words table that has not been broadcast onto the
    readings yet (`broadcast_stimulus_words`): its rows sit on the placeholder
    participant and name texts, not readings. Once `harmonize_frames` has run,
    every word row carries a real reading — a fixations reading it was copied
    to, or, with no fixations at all, the synthetic reader."""
    return (
        frame is not None
        and not frame.empty
        and {"participant_id", "trial_id"} <= set(frame.columns)
        and STIMULUS_WORDS_FLAG not in frame.columns
    )


def first_reading_rows(rows: pd.DataFrame) -> pd.Series:
    """Keep the first occurrence of each reading on a compact frame of IDs."""
    return ~rows[list(READING_KEY_COLUMNS)].astype(str).duplicated()


def trial_pool(*frames: pd.DataFrame | None) -> pd.DataFrame:
    """The ``(participant_id, trial_id)`` readings any of ``frames`` has.

    **The one trial-pool rule** the app's picker (`trial_picker.combo_source`), the
    API's `list_trials`, the CLI's ``render --list-trials`` and the export
    bundle share: a trial is listed when *any* table has it — words,
    fixations or raw gaze — once, however many tables have it; a table that
    lacks it draws as an empty layer. Readings in first-appearance order
    across ``frames``, taken in the order given; a table that does not
    :func:`names_readings` adds none. One deduplication per table, on its id
    columns only.
    """
    columns = list(READING_KEY_COLUMNS)
    parts = [f[columns].drop_duplicates() for f in frames if names_readings(f)]
    if not parts:
        return pd.DataFrame(columns=columns)
    combined = pd.concat(parts, ignore_index=True)
    # Compared as strings, as `trial_keys` does: a table read with numeric ids
    # names the same reading as one read with text ids.
    return combined[first_reading_rows(combined)].reset_index(drop=True)


def text_ids(*frames: pd.DataFrame | None) -> set[str]:
    """The distinct text ids across every frame that carries one.

    For identified readings, use the same recorded text as metadata joins.
    Tables without reading identities use their unique text IDs when present.
    """
    present = [f for f in frames if f is not None and not f.empty]
    if present and all(names_readings(f) for f in present):
        from .metadata import recording_keys, text_keys

        return cast("set[str]", text_keys(recording_keys(*present)))
    column = (
        "unique_text_id"
        if any("unique_text_id" in f.columns for f in present)
        else "text_id"
    )
    found: set[str] = set()
    for frame in present:
        if column in frame.columns:
            found.update(str(v) for v in frame[column].dropna().unique())
    return found


def filter_frame_to_keys(
    frame: pd.DataFrame, keys: AbstractSet[tuple[str, ...]]
) -> pd.DataFrame:
    """Keep only rows whose ``(participant_id, trial_id)`` is in ``keys``.

    Single-frame counterpart of :func:`filter_to_keys`. The raw-gaze
    samples table has to be narrowed by the annotation filters (stars /
    tags) exactly like the words and fixations frames, or a sample row for an
    unstarred trial survives "Starred trials only". Vectorized via a MultiIndex
    membership test so it stays fast on large tables.
    """
    if frame is None or frame.empty:
        return frame
    if "participant_id" not in frame.columns or "trial_id" not in frame.columns:
        return frame
    idx = pd.MultiIndex.from_arrays(
        [frame["participant_id"].astype(str), frame["trial_id"].astype(str)]
    )
    return frame[idx.isin(keys)]


def dataset_part_catalog(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
) -> pd.DataFrame:
    """List the screens recorded in any of the dataset's three tables."""
    return part_catalog(words, fixations, raw_gaze)


def filter_to_keys(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    keys: AbstractSet[tuple[str, ...]],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Keep only rows whose (participant_id, trial_id) is in ``keys``.

    ``keys`` is a set of ``(str, str)`` tuples. Used to apply annotation-based
    filtering (stars / tags). Vectorized via a MultiIndex membership test so
    it stays fast on large fixation tables."""
    return filter_frame_to_keys(words, keys), filter_frame_to_keys(fixations, keys)


def raw_gaze_in_pool(
    raw_gaze: pd.DataFrame,
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
    words_pool: pd.DataFrame,
    fixations_pool: pd.DataFrame,
    *,
    keep_unknown: bool = True,
    slot: str = "raw_gaze_pool",
) -> pd.DataFrame:
    """The raw-gaze rows of the trials in the current pool.

    A trial the words or fixations table knows is in the pool when it survived
    the filters there, so its samples follow it. A trial **only the raw gaze
    knows** — a raw-gaze-only dataset's every trial, or the samples-only trials
    of a dataset that has fixations for others — has nothing there to survive,
    so narrowing to the participants and trials the other two tables list would
    drop it. Those trials stay, narrowed only by
    what applies to the samples themselves (participant, annotations, the
    trial-metadata keys — applied to ``raw_gaze`` before this) — unless
    ``keep_unknown`` is off: a condition filter on the other two tables cannot
    say such a trial has the value it asks for, so it leaves it out
    (`TrialSelection.keeps_unknown`).

    ``words_all`` / ``fixations_all`` are the frames *before* the filters, which
    is what tells "filtered out" from "never there". Returns ``raw_gaze`` itself
    when nothing is dropped — always when the pools are those very frames (no
    filter set), with no scan at all — and otherwise the narrowed frame from a
    `frame_cache`, so a rerun under the same filters reuses it rather than
    re-masking every sample. ``slot`` is that cache's slot: scanpath B keeps its
    pool in one of its own.
    """
    if raw_gaze is None or raw_gaze.empty:
        return pd.DataFrame()
    if (words_all is None or words_all.empty) and (
        fixations_all is None or fixations_all.empty
    ):
        return raw_gaze
    if keep_unknown and words_pool is words_all and fixations_pool is fixations_all:
        # Unfiltered: every raw-gaze trial is either pooled or unknown to them,
        # and no narrowed copy is kept.
        forget_frame_cache(slot)
        return raw_gaze
    key = (
        *(
            frame_fingerprint(frame)
            for frame in (
                raw_gaze,
                words_all,
                fixations_all,
                words_pool,
                fixations_pool,
            )
        ),
        keep_unknown,
    )

    def _build() -> pd.DataFrame:
        known = _known_trial_keys(
            words_all,
            fixations_all,
            cache_key=(frame_fingerprint(words_all), frame_fingerprint(fixations_all)),
        )
        # Per raw-gaze table, not per filter change: `frame_cache` keeps one
        # entry per slot, so toggling a filter back rebuilds this — and the
        # samples' own keys are the one full pass worth not repeating.
        present = raw_gaze_trial_keys(raw_gaze, cache_key=frame_fingerprint(raw_gaze))
        pooled = trial_keys(words_pool) | trial_keys(fixations_pool)
        keep = {k for k in present if k in pooled or (keep_unknown and k not in known)}
        return raw_gaze if keep == present else filter_frame_to_keys(raw_gaze, keep)

    return frame_cache(slot, key, _build)


@lazy_streamlit.cache_data(show_spinner=False, max_entries=8)
def raw_gaze_trial_keys(
    _raw_gaze: pd.DataFrame,
    cache_key: Hashable,  # noqa: ARG001 — the cache key
) -> set[Any]:
    """`trial_keys` of one (narrowed) raw-gaze table, cached on its fingerprint."""
    progress.report()
    return trial_keys(_raw_gaze)


@lazy_streamlit.cache_data(show_spinner=False, max_entries=8)
def _known_trial_keys(
    _words_all: pd.DataFrame,
    _fixations_all: pd.DataFrame,
    cache_key: Hashable,  # noqa: ARG001 — the cache key
) -> set[Any]:
    """The trials the unfiltered words and fixations know, once per dataset —
    not once per filter change (`raw_gaze_in_pool`)."""
    progress.report()
    return trial_keys(_words_all) | trial_keys(_fixations_all)


# ---------------------------------------------------------------------------
# Is a "trial" actually more than one reading?
#
# A Trial ID mapping that does not fully identify a
# reading concatenates several readings into one `trial_id`, and nothing about
# the result looks wrong: the figure renders as an ordinary scanpath with a lot
# of regressions. Three independent signals catch it, and a fourth names the fix.
#
# THE KEY IS `(participant_id, trial_id, screen_id)` — the multipart scientific
# grouping key, not `(participant_id, trial_id)`. A legitimate two-screen trial
# restarts `word_id` per screen, so the words signal reports duplicates that are
# correct data when grouped by trial alone. The two fixation signals are immune
# either way, because multipart keeps `fixation_id` and `timestamp_ms`
# parent-global by design — which is exactly why they are the right cross-check
# rather than a redundant one.
# ---------------------------------------------------------------------------

#: Columns that should hold ONE value inside a reading, so a second value is
#: evidence that two readings were merged — and the column name *is* the remedy
#: ("add `article_id` to the Trial ID mapping"). Deliberately a fixed list of
#: identity/condition fields rather than every column: a per-word or
#: per-fixation column varies within a trial by design, and scanning them all
#: would bury the signal in noise.
_TRIAL_WITNESS_COLUMNS: tuple[str, ...] = (
    "TRIAL_INDEX",
    "trial_index",
    "trial_num",
    "article_id",
    "article_batch",
    "article_title",
    "difficulty_level",
    "question",
    "question_preview",
    "repeated_reading_trial",
    "selected_answer",
    "is_correct",
    "genre",
    "session",
    "is_practice",
    "unique_paragraph_id",
    "paragraph_id",
    "unique_text_id",
    "text_id",
    SOURCE_FILE_COLUMN,
)


def trial_identity_key(frame: pd.DataFrame) -> list[str]:
    """The columns that identify one *reading* in ``frame``.

    ``screen_id`` joins the key when the frame is multipart, because a screen is
    a coordinate space of its own and its ids restart.
    """
    key = [c for c in ("participant_id", "trial_id") if c in frame.columns]
    if SCREEN_ID in frame.columns:
        key.append(SCREEN_ID)
    return key


def _sample_trials(
    words: pd.DataFrame, fixations: pd.DataFrame, limit: int | None, seed: int
) -> tuple[pd.DataFrame, pd.DataFrame, int | None]:
    """Narrow both frames to ``limit`` trials, or leave them alone.

    Samples the *trial keys* rather than rows, so a chosen trial arrives whole —
    a half-read trial would look exactly like the two-readings-under-one-id
    defect this screens for. Returns the frames plus the corpus size sampled
    from, or ``None`` when no sampling happened.
    """
    if not limit or limit <= 0:
        return words, fixations, None
    keys = trial_keys(words) | trial_keys(fixations)
    if len(keys) <= limit:
        return words, fixations, None
    rng = np.random.default_rng(seed)
    ordered = sorted(keys)  # a set's order is not stable across processes
    picked = {ordered[i] for i in rng.choice(len(ordered), size=limit, replace=False)}
    kept_words, kept_fixations = filter_to_keys(words, fixations, picked)
    return kept_words, kept_fixations, len(keys)


#: Trials the identity check examines by default before it starts sampling.
#: Measured on the full OneStop corpus (24,046 trials, 5.0 M rows): the census
#: takes 4.23 s on every dataset load, for one warning line, and this sample
#: takes 1.15 s. Most of what remains is fixed — narrowing two multi-million-row
#: frames costs ~0.8 s whatever the sample size — which is why 500 trials only
#: reaches 0.84 s and is not worth the worse sample. It is a screen, not a
#: census: a Trial ID that under-specifies does so systematically, across every
#: reading it merges, so a fair sample of this size finds it.
TRIAL_IDENTITY_SAMPLE = 2000


class TrialIdentityReport(TypedDict):
    """Counts and evidence returned by diagnose_trial_identity."""

    # The checks count screens on multipart data. Sampling always picks
    # whole trials, so keep their count alongside the screen count.
    trials: int
    parent_trials: int | None
    affected_trials: int
    duplicate_word_rows: int
    repeated_fixation_id_trials: int
    backwards_clock_trials: int
    multi_valued_columns: dict[str, int]
    mixed_source_shapes: bool
    copied_rows: int
    sampled_from: int | None


def diagnose_trial_identity(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    sample_trials: int | None = None,
    seed: int = 0,
) -> TrialIdentityReport:
    """Report evidence that one ``trial_id`` covers more than one reading.

    ``sample_trials`` caps how many trials are examined; ``None`` scans them all
    (what the 🗂️ Data page's *Check every trial* button asks for). The sample is
    drawn with a fixed ``seed``, because a screen whose verdict flickers between
    reruns is worse than no screen. ``sampled_from`` reports the corpus size the
    sample was drawn from, or ``None`` when nothing was sampled — every count in
    the report is then "out of ``trials``", which is what was actually looked at.

    Returns a dict with:

    - ``duplicate_word_rows`` — rows sharing ``(key…, word_id)`` in the words
      table. The only *structural* signal: a word box is a property of the
      stimulus, so one row per word per reading is an invariant, not a
      heuristic — and it needs no clock.
    - ``repeated_fixation_id_trials`` / ``backwards_clock_trials`` — the
      independent cross-check, and the one that says *what* merged: a clock
      jumping backwards mid-trial is a second recording starting, not a
      regression.
    - ``multi_valued_columns`` — ``column → number of trials in which it takes
      more than one value``, over :data:`_TRIAL_WITNESS_COLUMNS`. The most
      diagnostic, because the column name is the remedy.
    - ``copied_rows`` — rows that repeat an earlier one exactly, when they are
      all that is wrong: the files hold them twice, and no reading is merged.
    - ``trials`` / ``affected_trials`` — the denominator, and how many readings
      any signal implicates.

    Pure and read-only: this reports, it never repairs. Empty frames, or frames
    with no id columns, produce an all-clear rather than an error.
    """
    report: TrialIdentityReport = {
        "trials": 0,
        "parent_trials": None,
        "affected_trials": 0,
        "duplicate_word_rows": 0,
        "repeated_fixation_id_trials": 0,
        "backwards_clock_trials": 0,
        "multi_valued_columns": {},
        "mixed_source_shapes": False,
        "copied_rows": 0,
        "sampled_from": None,
    }
    key_frame = fixations if fixations is not None and not fixations.empty else words
    if key_frame is None or key_frame.empty:
        return report
    key = trial_identity_key(key_frame)
    if len(key) < 2:  # need at least participant + trial to speak of a reading
        return report
    words, fixations, sampled_from = _sample_trials(
        words, fixations, sample_trials, seed
    )
    report["sampled_from"] = sampled_from
    checked = _all_trial_keys(words, fixations)
    report["trials"] = len(checked)
    if SCREEN_ID in key:
        report["parent_trials"] = len({reading[:2] for reading in checked})
    flagged: set[Any] = set()

    # (1) Structural: one word row per word per reading.
    if words is not None and not words.empty and "word_id" in words.columns:
        wkey = trial_identity_key(words)
        if len(wkey) >= 2:
            dup = words.duplicated(subset=wkey + ["word_id"], keep=False)
            report["duplicate_word_rows"] = int(dup.sum())
            sub = words.loc[dup, key].drop_duplicates()
            flagged |= {tuple(str(v) for v in row) for row in sub.to_numpy()}

    if fixations is not None and not fixations.empty:
        fkey = trial_identity_key(fixations)
        # (2) A fixation id repeating inside one reading.
        if len(fkey) >= 2 and "fixation_id" in fixations.columns:
            count, keys = _repeated_fixation_id_trials(fixations, fkey)
            report["repeated_fixation_id_trials"] = count
            flagged |= keys
        # (3) A clock that runs backwards mid-reading.
        if len(fkey) >= 2 and "timestamp_ms" in fixations.columns:
            count, keys = _backwards_clock_trials(fixations, fkey)
            report["backwards_clock_trials"] = count
            flagged |= keys

    # (4) A column that should be constant taking several values.
    multi, keys = _multi_valued_columns(words, fixations)
    flagged |= keys
    report["multi_valued_columns"] = dict(
        sorted(multi.items(), key=lambda kv: (-kv[1], kv[0]))
    )
    # When `source_file` is what varies, the files may be two kinds of
    # table joined into one (a fixation report and an interest-area report) —
    # adding `source_file` to the Trial ID would only hide that.
    report["mixed_source_shapes"] = SOURCE_FILE_COLUMN in multi and any(
        _mixed_source_shapes(frame) for frame in (words, fixations)
    )
    report["affected_trials"] = len(flagged)
    if flagged:
        report["copied_rows"] = _copies_behind(words, fixations)
    return report


def _copies_behind(words: pd.DataFrame, fixations: pd.DataFrame) -> int:
    """How many rows repeat an earlier row of their table exactly, when leaving
    them out would clear every sign that readings are merged; else 0.

    Equal fixations from two files are one file added twice, so the file's name
    is not compared. Equal words from two files may be the text of two readers
    whom only the file names tell apart, so there it is."""
    from .table_cleaning import equal_rows

    copies = 0
    without = []
    for frame, unread in ((words, []), (fixations, [SOURCE_FILE_COLUMN])):
        if frame is None or frame.empty:
            without.append(frame)
            continue
        repeats = equal_rows(frame.drop(columns=unread, errors="ignore"))
        copies += int(repeats.sum())
        without.append(frame.loc[~repeats])
    if not copies or diagnose_trial_identity(*without)["affected_trials"]:
        return 0
    return copies


def _all_trial_keys(
    words: pd.DataFrame | None, fixations: pd.DataFrame | None
) -> set[Any]:
    """Every reading either frame holds, as a tuple of its key values' text.

    The denominator is the union across both frames, not one of them: a corpus
    can carry word boxes for readers who have no fixations (the bundled demo
    does), and counting the numerator over words against a fixations-only
    denominator reads as "6 of 4 trials".
    """
    all_keys: set[Any] = set()
    for frame in (words, fixations):
        if frame is None or frame.empty:
            continue
        fkey = trial_identity_key(frame)
        if len(fkey) < 2:
            continue
        sub = frame[fkey].drop_duplicates()
        all_keys |= {tuple(str(v) for v in row) for row in sub.to_numpy()}
    return all_keys


def _per_eye(fixations: pd.DataFrame, fkey: list[str]) -> list[str]:
    """``fkey``, and the eye when the fixations name one: each eye of a
    binocular recording numbers and times its own fixations."""
    return [*fkey, "eye"] if "eye" in fixations.columns else fkey


def _flagged_readings(bad: pd.Series, fkey: list[str]) -> tuple[int, set[Any]]:
    """The readings of the groups in ``bad``'s index, whose first ``fkey``
    values name the reading, and how many there are."""
    readings = {tuple(str(v) for v in _as_tuple(k)[: len(fkey)]) for k in bad.index}
    return len(readings), readings


def _repeated_fixation_id_trials(
    fixations: pd.DataFrame, fkey: list[str]
) -> tuple[int, set[Any]]:
    """How many readings repeat a fixation id within one eye, and those
    readings."""
    counts = fixations.groupby(_per_eye(fixations, fkey), dropna=False)[
        "fixation_id"
    ].agg(lambda s: int(s.size - s.nunique()))
    return _flagged_readings(counts[counts > 0], fkey)


def _backwards_clock_trials(
    fixations: pd.DataFrame, fkey: list[str]
) -> tuple[int, set[Any]]:
    """How many readings have a clock that runs backwards within one eye, and
    those readings."""
    clock = pd.to_numeric(fixations["timestamp_ms"], errors="coerce")
    ordered = pd.DataFrame({"_t": clock.to_numpy()})
    keys = _per_eye(fixations, fkey)
    for col in keys:
        ordered[col] = fixations[col].astype(str).to_numpy()
    drops = ordered.groupby(keys, dropna=False)["_t"].apply(
        lambda s: bool((s.diff() < 0).any())
    )
    return _flagged_readings(drops[drops], fkey)


def _multi_valued_columns(
    words: pd.DataFrame | None, fixations: pd.DataFrame | None
) -> tuple[dict[str, int], set[Any]]:
    """Each :data:`_TRIAL_WITNESS_COLUMNS` column that takes several values in
    a reading, with the most readings it does so in in either frame, and those
    readings."""
    multi: dict[str, int] = {}
    flagged: set[Any] = set()
    for frame in (words, fixations):
        if frame is None or frame.empty:
            continue
        fkey = trial_identity_key(frame)
        if len(fkey) < 2:
            continue
        present = [c for c in _TRIAL_WITNESS_COLUMNS if c in frame.columns]
        if not present:
            continue
        nunique = frame.groupby(fkey, dropna=False)[present].nunique(dropna=True)
        for col in present:
            offenders = nunique[col] > 1
            count = int(offenders.sum())
            if count:
                multi[col] = max(multi.get(col, 0), count)
                flagged |= {
                    tuple(str(v) for v in _as_tuple(k))
                    for k in nunique.index[offenders.to_numpy()]
                }
    return multi, flagged


def _mixed_source_shapes(frame: pd.DataFrame | None) -> bool:
    """Whether the files behind ``frame`` filled different columns.

    Each ``source_file``'s rows are reduced to the set of columns they hold any
    value in; two files of one export share that set, while a fixation report
    and an interest-area report joined into one table do not.
    """
    if frame is None or frame.empty or SOURCE_FILE_COLUMN not in frame.columns:
        return False
    filled = frame.notna().groupby(frame[SOURCE_FILE_COLUMN], sort=False).any()
    return len(filled.drop_duplicates()) > 1


def _as_tuple(key: object) -> tuple[Any, ...]:
    """A groupby index label as a tuple, whether or not it was a MultiIndex."""
    return key if isinstance(key, tuple) else (key,)


def trial_identity_scope(report: TrialIdentityReport) -> str:
    """The check's denominator, including the whole trials a sample came from."""
    total = report["trials"]
    parents = report.get("parent_trials")
    sampled_from = report.get("sampled_from")
    count = total if parents is None else parents
    scope = plural(count, "trial")
    if sampled_from:
        scope = f"{plural(count, 'sampled trial')} (out of {sampled_from:,})"
    if parents is not None:
        return f"{plural(total, 'screen')} across {scope}"
    return scope


def trial_identity_warning(report: TrialIdentityReport | None) -> str | None:
    """One line naming the problem and the remedy, or ``None`` when all clear.

    The column name is the fix, so it leads whenever there is one — "add it to
    the Trial ID mapping" is something the user can act on, where "N trials look
    wrong" is not.
    """
    if not report or not report.get("affected_trials"):
        return None
    affected = int(report["affected_trials"])
    unit = "screen" if report.get("parent_trials") is not None else "trial"
    if copies := report.get("copied_rows"):
        return (
            f"**{plural(copies, 'row')} {'repeats' if copies == 1 else 'repeat'} an "
            f"earlier row exactly**, in {affected:,} of {trial_identity_scope(report)}, "
            "so reading times and counts there are too high. Tick **Remove repeated "
            "rows** when adding the dataset, or under **More fields** when editing one "
            "that kept a copy of its files."
        )
    lead = (
        f"**{affected:,} of {trial_identity_scope(report)} "
        f"{'looks' if affected == 1 else 'look'} like several trials merged "
        f"under the current Trial ID.**"
    )
    multi = report.get("multi_valued_columns") or {}
    if report.get("mixed_source_shapes"):
        return (
            f"{lead} Their rows come from files with different columns, so one "
            "table probably holds both fixation and interest-area reports. "
            "Upload each report in its own row, Fixations or Words (interest "
            "areas)."
        )
    if multi:
        col, count = next(iter(multi.items()))
        return (
            f"{lead} `{col}` takes more than one value within {plural(count, unit)}. "
            "Add it to the Trial ID mapping to "
            "separate them."
        )
    parts = []
    if report.get("duplicate_word_rows"):
        parts.append(plural(report["duplicate_word_rows"], "duplicated word row"))
    if report.get("repeated_fixation_id_trials"):
        parts.append(
            f"{plural(report['repeated_fixation_id_trials'], unit)} with a "
            "repeated fixation ID"
        )
    if report.get("backwards_clock_trials"):
        parts.append(
            f"{plural(report['backwards_clock_trials'], unit)} whose fixation "
            "onsets run backwards"
        )
    return f"{lead} Evidence: {', '.join(parts)}."


def count_trials(words: pd.DataFrame, fixations: pd.DataFrame) -> int:
    """How many distinct ``(participant_id, trial_id)`` trials the frames hold.

    Counts across both frames, so a words-only or fixations-only dataset is
    measured just as well as a paired one.
    """
    keys: set[Any] = set()
    for df in (words, fixations):
        if df is None or df.empty:
            continue
        if "participant_id" not in df.columns or "trial_id" not in df.columns:
            continue
        keys.update(zip(df["participant_id"].astype(str), df["trial_id"].astype(str)))
    return len(keys)


def diagnose_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    steps: Sequence[tuple[Any, ...]],
) -> list[dict[str, Any]]:
    """Attribute an empty trial pool to the filter(s) that caused it.

    ``steps`` is ``(label, apply)`` or ``(label, apply, keys)``, where
    ``apply(words, fixations)`` returns the frames with *only that one* filter
    applied and ``keys`` is the session-state key(s) that filter is stored under
    (so the caller can offer "clear just this one"). Each step is measured against
    the **unfiltered** frames, so the result says what each filter does on its
    own — which is the question a user staring at an empty plot is asking. A step
    that alone leaves nothing is the culprit; if every step leaves something but
    the combination doesn't, it's their intersection, and the caller can say so.

    Returns one dict per step: ``{"label", "kept", "dropped", "empties", "keys"}``.
    """
    total = count_trials(words, fixations)
    report: list[dict[str, Any]] = []
    for step in steps:
        label, apply = step[0], step[1]
        keys = tuple(step[2]) if len(step) > 2 else ()
        w, f = apply(words, fixations)
        kept = count_trials(w, f)
        report.append(
            {
                "label": label,
                "kept": kept,
                "dropped": total - kept,
                "empties": total > 0 and kept == 0,
                "keys": keys,
            }
        )
    return report


def filter_raw_gaze(
    raw_gaze: pd.DataFrame,
    participants: list[Any],
    trials: list[Any],
) -> pd.DataFrame:
    """Filter raw gaze data by participants and trials."""
    if raw_gaze.empty:
        return raw_gaze
    mask = raw_gaze["participant_id"].isin(participants) & raw_gaze["trial_id"].isin(
        trials
    )
    return raw_gaze[mask]


def compute_canvas_size(
    words: pd.DataFrame | None, fixations: pd.DataFrame | None
) -> tuple[int, int]:
    """Estimate canvas size from word boxes and fixation extents.

    Returns the smallest power-of-100 dimensions that comfortably enclose the
    rightmost/bottommost data point. Falls back to DEFAULT_FIGURE_SIZE when
    nothing is available.
    """
    default_w, default_h = DEFAULT_FIGURE_SIZE
    x_candidates: list[float] = []
    y_candidates: list[float] = []

    def extent(frame: pd.DataFrame, position: str, size: str | None = None) -> float:
        # Coerced: the wizard estimates from the *raw* upload, where a column
        # that merely happens to be named `x` can be text — a decimal-comma
        # export, a unit suffix — on which `float(max())` raises.
        if position not in frame.columns:
            return np.nan
        value = _to_number(frame[position])
        if size is not None and size in frame.columns:
            value = value + _to_number(frame[size])
        value = value.astype(float)
        return float(value[np.isfinite(value)].max())

    if words is not None and not words.empty and "x" in words.columns:
        x_candidates.append(extent(words, "x", "width"))
        y_candidates.append(extent(words, "y", "height"))
    if fixations is not None and not fixations.empty and "x" in fixations.columns:
        x_candidates.append(extent(fixations, "x"))
        y_candidates.append(extent(fixations, "y"))
    # NaN maxima happen when fixations ship without coordinates (AOI-sequence
    # data) and no word boxes were available to fill them in.
    x_candidates = [v for v in x_candidates if np.isfinite(v)]
    y_candidates = [v for v in y_candidates if np.isfinite(v)]
    if not x_candidates or not y_candidates:
        return max(int(default_w), 100), max(int(default_h), 100)
    width = int(np.ceil(max(x_candidates) / 100.0) * 100)
    height = int(np.ceil(max(y_candidates) / 100.0) * 100)
    return max(width, 100), max(height, 100)


def canvas_geometry_frames(
    words: pd.DataFrame | None,
    word_schema: dict[str, Any] | None,
    fixations: pd.DataFrame | None,
    fixation_schema: dict[str, Any] | None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The mapped geometry of *raw* tables, in the canonical columns
    :func:`compute_canvas_size` reads.

    The add-dataset wizard asks for the screen before anything is normalized, so
    it only has the upload as read — ``IA_LEFT`` and ``CURRENT_FIX_X``, not
    ``x``. Handed straight to :func:`compute_canvas_size`, an EyeLink export has
    no column called ``x``, and the "estimate" would be the default screen
    under another name. This projects just the mapped coordinate columns (word boxes
    as edges *or* origin + size, fixation x/y) onto ``x``/``y``/``width``/
    ``height`` — cheap, and correct for any mapping the user has picked so far.
    A field that is not mapped yet is simply absent, and so are fixations that
    are fractions of the screen: they say nothing of its size, and are scaled
    to the size estimated without them.
    """

    from .table_cleaning import mapped_without_codes

    word_geometry = pd.DataFrame()
    if words is not None and not words.empty and word_schema:
        boxes = itertools.chain(*ALTERNATIVES[TableKind.WORDS].groups.values())
        words = mapped_without_codes(TableKind.WORDS, words, word_schema, boxes)
        word_geometry = _word_box_geometry(words, word_schema)

    fixation_geometry = pd.DataFrame()
    if fixations is not None and fixation_schema:
        fixations = mapped_without_codes(
            TableKind.FIXATIONS, fixations, fixation_schema, ("x", "y")
        )
    if (
        fixations is not None
        and not fixations.empty
        and fixation_schema
        and screen_fractions(fixations, fixation_schema) is None
    ):
        x, y = (
            _mapped_number(fixations, fixation_schema, "x"),
            _mapped_number(fixations, fixation_schema, "y"),
        )
        if x is not None and y is not None:
            fixation_geometry["x"], fixation_geometry["y"] = x, y
    return word_geometry, fixation_geometry


def _mapped_number(
    frame: pd.DataFrame, schema: dict[str, Any], key: str
) -> pd.Series | None:
    """The column ``schema`` maps ``key`` to, read as numbers; ``None`` when it
    maps none that ``frame`` holds."""
    name = schema.get(key)
    if not isinstance(name, str) or name not in frame.columns:
        return None
    return _to_number(frame[name])


def _word_box_geometry(
    words: pd.DataFrame, word_schema: dict[str, Any]
) -> pd.DataFrame:
    """:func:`canvas_geometry_frames`' word boxes: ``x``/``width`` from the
    mapped edges, else the mapped origin and size, and the same for ``y``."""
    word_geometry = pd.DataFrame()
    left, right = (
        _mapped_number(words, word_schema, "left"),
        _mapped_number(words, word_schema, "right"),
    )
    top, bottom = (
        _mapped_number(words, word_schema, "top"),
        _mapped_number(words, word_schema, "bottom"),
    )
    if left is not None and right is not None:
        word_geometry["x"], word_geometry["width"] = left, right - left
    elif (x := _mapped_number(words, word_schema, "x")) is not None:
        word_geometry["x"] = x
        if (width := _mapped_number(words, word_schema, "width")) is not None:
            word_geometry["width"] = width
    if top is not None and bottom is not None:
        word_geometry["y"], word_geometry["height"] = top, bottom - top
    elif (y := _mapped_number(words, word_schema, "y")) is not None:
        word_geometry["y"] = y
        if (height := _mapped_number(words, word_schema, "height")) is not None:
            word_geometry["height"] = height
    return word_geometry


def compute_word_metrics(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """Return per-word reading measures.

    If the words table already carries pre-aggregated measures (EyeLink IA
    export), those values are preserved. Anything missing is computed from
    fixations + bounding boxes via `measures.compute_per_word_measures`.

    Cached on a cheap content *fingerprint* of the inputs (see
    ``frame_fingerprint``) rather than a full DataFrame hash, so a rerun that
    doesn't change the data reuses the result without re-hashing millions of
    rows. The frames themselves are passed un-hashed (underscore args).
    """
    return _compute_word_metrics_cached(
        words,
        fixations,
        cache_key=(frame_fingerprint(words), frame_fingerprint(fixations)),
    )


def preprocess_fixation_stage(
    words: pd.DataFrame, fixations: pd.DataFrame, settings: dict[str, Any]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Cached preprocessing stage; disabled returns the original fixation object."""
    if not settings.get("enabled"):
        return fixations, pd.DataFrame()
    key = (
        frame_fingerprint(words),
        frame_fingerprint(fixations),
        tuple(sorted(settings.items())),
    )
    result = _preprocess_fixation_stage_cached(words, fixations, settings, key)
    # A fresh copy out of the cache each rerun, named by its inputs.
    assign_derived(result, "preprocess_fixation_stage", (words, fixations), settings)
    return result


#: Ceiling on the caches keyed by a *single trial's* frames. Without
#: one, a bulk export over OneStop's 20,000 trials leaves 20,000 result frames
#: behind it — each computed once and never asked for again. Large enough that
#: stepping back and forth through a few dozen trials still hits the cache,
#: small enough that an export's footprint is the corpus, not the corpus plus a
#: copy of every trial's measures.
PER_TRIAL_CACHE_ENTRIES = 128


def trial_part_catalog(*frames: pd.DataFrame | None) -> pd.DataFrame:
    """`multipart.part_catalog` of the app's tables, cached on their fingerprints.

    Every Scanpath rerun lists the selected trial's screens, and the catalog
    checks the screen metadata of every table it is given, tens of milliseconds
    even for one trial. The app's slices carry their fingerprints
    (`assign_derived`), so the key costs next to nothing. The API calls
    `part_catalog` itself: its slices are new on every call, so a key would hash
    them in full only to miss on the next trial. A conflict raises on every
    call: Streamlit caches no exception.
    """
    return _trial_part_catalog_cached(
        frames, tuple(frame_fingerprint(frame) for frame in frames)
    )


@lazy_streamlit.cache_data(show_spinner=False, max_entries=PER_TRIAL_CACHE_ENTRIES)
def _trial_part_catalog_cached(
    _frames: tuple[pd.DataFrame | None, ...],
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> pd.DataFrame:
    return part_catalog(*_frames)


@lazy_streamlit.cache_data(
    show_spinner="Preprocessing fixations…", max_entries=PER_TRIAL_CACHE_ENTRIES
)
def _preprocess_fixation_stage_cached(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    settings: dict[str, Any],
    cache_key: Hashable,  # noqa: ARG001 — the cache key
) -> tuple[pd.DataFrame, pd.DataFrame]:
    from ..analysis.measures import assign_fixations_to_words, enrich_fixations
    from ..analysis.preprocessing import preprocess_fixations

    assigned = enrich_fixations(assign_fixations_to_words(_fixations, _words))
    return preprocess_fixations(assigned, _words, settings=settings)


@lazy_streamlit.cache_data(
    show_spinner="Computing reading measures…", max_entries=PER_TRIAL_CACHE_ENTRIES
)
def _compute_word_metrics_cached(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    cache_key: Hashable,  # noqa: ARG001 — the cache key
) -> pd.DataFrame:
    return measured_words(_words, _fixations)


def measured_words(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """`compute_word_metrics` without its cache, for a caller that caches
    the result itself: a whole corpus' words, which the per-trial cache is
    not sized for."""
    from ..analysis.measures import compute_per_word_measures

    _words, _fixations = words, fixations
    if _words.empty:
        return _words.copy()

    # Existing IA measures still win column-by-column inside the measure
    # function, but the computed path adds measures EyeLink exports do not
    # usually carry. Compute whenever fixations exist so those missing fields
    # are not silently absent merely because the four headline columns were
    # pre-aggregated.
    enriched = (
        compute_per_word_measures(_fixations, _words)
        if not _fixations.empty
        else _words
    )

    metric_fields = [
        "first_fixation_duration_ms",
        "first_pass_gaze_duration_ms",
        "regression_path_duration_ms",
        "total_fixation_duration_ms",
        "higher_pass_fixation_duration_ms",
        "last_run_dwell_time_ms",
        "n_fixations",
        "first_pass_skip_flag",
        TOTAL_SKIP,
        "regression_in_count",
        "regression_out_count",
        "regression_in_flag",
        "regression_out_flag",
        "trial_dwell_time_ms",
        "trial_fixation_count",
        "trial_ia_count",
        "word_length",
        "word_length_no_punctuation",
        "gaze_duration_ms",
        "initial_landing_position",
        "initial_landing_distance",
        "second_pass_duration_ms",
        "single_fixation_duration_ms",
        "first_fix_x",
        "first_fix_y",
        "gpt2_surprisal",
        "wordfreq_frequency",
        "subtlex_frequency",
        "universal_pos",
        "ptb_pos",
        "reduced_pos",
        "dependency_relation",
        "morphological_features",
        "entity_type",
        "head_word_index",
        "distance_to_head",
        "left_dependents_count",
        "right_dependents_count",
    ]
    base_fields = [
        "participant_id",
        "trial_id",
        "text_id",
        # A multi-screen trial can number each screen's words from the start,
        # so a word is named by its screen too. Single-screen frames carry
        # neither column, and their output keeps its shape.
        SCREEN_ID,
        SCREEN_INDEX,
        COMBINED_SCREEN,
        "word_id",
        "text",
        "line_idx",
    ]
    present_fields = [
        col for col in base_fields + metric_fields if col in enriched.columns
    ]
    metrics = enriched[present_fields].copy()

    numeric_fields = [
        "first_fixation_duration_ms",
        "first_pass_gaze_duration_ms",
        "regression_path_duration_ms",
        "total_fixation_duration_ms",
        "higher_pass_fixation_duration_ms",
        "last_run_dwell_time_ms",
        "trial_dwell_time_ms",
        "trial_fixation_count",
        "trial_ia_count",
        "regression_in_count",
        "regression_out_count",
        "word_length",
        "word_length_no_punctuation",
        "gaze_duration_ms",
        "first_fix_x",
        "first_fix_y",
        "gpt2_surprisal",
        "wordfreq_frequency",
        "subtlex_frequency",
        "head_word_index",
        "distance_to_head",
        "left_dependents_count",
        "right_dependents_count",
    ]
    for col in numeric_fields:
        if col in metrics.columns:
            metrics[col] = pd.to_numeric(metrics[col], errors="coerce")
    if "n_fixations" in metrics.columns:
        metrics["n_fixations"] = (
            pd.to_numeric(metrics["n_fixations"], errors="coerce")
            .fillna(0)
            .astype("Int64")
        )
    for col in [
        "first_pass_skip_flag",
        TOTAL_SKIP,
        "regression_in_flag",
        "regression_out_flag",
    ]:
        if col in metrics.columns:
            # Same sentinel-aware coercion as normalization — a frame can
            # reach here carrying raw `'0'` / `'.'` strings (a pre-computed IA
            # measure joined straight in), and a truthiness cast would flag every
            # row True.
            metrics[col] = coerce_flag(metrics[col])
    return metrics


def default_filters(words: pd.DataFrame, fixations: pd.DataFrame) -> dict[str, Any]:
    """Default ("everything selected") filter dict for the current frames.

    Cached on a cheap content fingerprint so the full-column ``unique()`` scans
    don't re-run on every rerun when the data hasn't changed.
    """
    return _default_filters_cached(
        words,
        fixations,
        cache_key=(frame_fingerprint(words), frame_fingerprint(fixations)),
    )


@lazy_streamlit.cache_data(show_spinner=False)
def _default_filters_cached(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    cache_key: Hashable,  # noqa: ARG001 — the cache key
) -> dict[str, Any]:
    # Keyed on the filtered pair, so this misses on every filter change
    # while everything upstream hits — the report shows the gated dataset card
    # while the new pool is worked out, not only once the trial list builds.
    progress.report()
    filters = dict(
        participants=_union_column_values(_words, _fixations, "participant_id"),
        trials=_union_column_values(_words, _fixations, "trial_id"),
        # The participant/trial lists above are the *full* unique set of the
        # (already trial-filtered) frame, so filter_data's membership masks are
        # no-ops — flag that so it can skip the two O(n) scans.
        _participants_cover_all=True,
        _trials_cover_all=True,
    )
    if "pass_index" in _fixations.columns:
        filters["pass_indices"] = sorted(_fixations["pass_index"].dropna().unique())
    if "saccade_type" in _fixations.columns:
        filters["saccade_types"] = sorted(
            _fixations["saccade_type"].dropna().astype(str).unique()
        )
    if "eye" in _fixations.columns:
        filters["eyes"] = sorted(_fixations["eye"].dropna().astype(str).unique())
    return filters
