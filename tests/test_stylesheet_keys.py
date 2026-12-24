"""Every widget-key selector in the app's CSS and page scripts names a key the
code draws.

Streamlit gives a keyed element the class ``st-key-<key>``. The stylesheets
(`styles.py`, and the rules and scripts other modules inject) and the page
scripts under ``assets/page_scripts`` target many of them, often by prefix. A
key renamed in the code leaves its rule matching nothing, and the styling or
the shortcut goes missing without an error.

This reads every ``.st-key-<name>`` and ``[class*="st-key-<prefix>"]``
selector, and the key fragments compound selectors add (``[class*="_menus"]``),
and checks some key the code draws still fits. A drawn key is read only from
where keys are made: a ``key=`` argument (not a model widget's, whose
Streamlit key is its own, `widget_model`) and what a function named ``*key*``
returns; a function named ``*prefix*`` returns the start of keys. Each is a
literal, a name bound to one (in its module, or at the top of any module of
the package), or an f-string or ``+`` of those. A key the code only builds
from a pattern counts when the values the pattern leaves open are spelled out
in the code: a leading one bound to the name it is read from, so a shared
suffix alone is no proof.

Known limits: a value after a fixed head may be any literal of the package,
since a positional argument binds no name, so renaming ``dsrow_head`` to
``dsrow_header`` goes unseen while some ``"head"`` exists. A prefix
selector counts as live when a pattern's fixed head starts it, whatever the
pattern splices in after (``dsrow_{slug}`` keeps ``dsrow_current_`` live).
Selectors an f-string builds from a list of keys at run time
(``.st-key-{k}``) are not read.
"""

from __future__ import annotations

import ast
import itertools
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "scanpath_studio"

#: Text that can be (part of) a widget key.
_KEY_LIKE = re.compile(r"[A-Za-z0-9_\-]*")
#: What stands for a value an f-string splices in, while selectors are read.
_HOLE = "\x00"
_NAME = r"[A-Za-z0-9_\-]+"
_EXACT = re.compile(rf"\.st-key-({_NAME})(\x00)?")
_PREFIX = re.compile(rf"""\[class[*^]=["']st-key-({_NAME})\x00?["']\]""")
#: The ``[class*="…"]`` fragments that follow a key selector in one compound
#: selector: more of the same key.
_FRAGMENT = re.compile(
    rf"""\[class[*^]=["']st-key-[^"']*["']\]((?:\[class[*$]=["']{_NAME}["']\])+)"""
)
_FRAGMENT_PART = re.compile(rf"""\[class[*$]=["']({_NAME})["']\]""")
#: The keys a prefix selector leaves out, right after it.
_EXCLUDED = re.compile(rf"(?::not\(\.st-key-{_NAME}\))+")
_EXCLUDED_KEY = re.compile(rf"st-key-({_NAME})")
#: A template's stand-in for a key (``__SECTION_KEY__``), filled in later.
_PLACEHOLDER = re.compile(r"__[A-Z][A-Z_]*__")
#: Keys made from a label (`figure_style.palette_tile_key`) lower-case it
#: and join its words with ``_``: labels up to this long count as key text.
_LABEL_LENGTH = 40
#: A pattern with fewer fixed letters than this (``{a}_{b}``) says nothing
#: about which key it draws.
_MIN_FIXED = 3
#: A spliced name bound to more values than this matches any text.
_MAX_SPLICED = 4


#: A key pattern: its regex, where ``.+`` stands for a spliced value the scan
#: could not resolve, and the name that value came from when the pattern
#: starts with one (``f"{prefix}_header"`` → ``prefix``).
_Pattern = tuple[str, str | None]
_ANY = ".+"


@dataclass
class _Scan:
    """What the package's selectors name, and the keys its code draws."""

    #: Selector → where it is, for the failure message.
    exact: dict[str, str] = field(default_factory=dict)
    #: A prefix selector is its prefix and the keys it leaves out with
    #: ``:not(.st-key-…)``.
    prefix: dict[tuple[str, frozenset[str]], str] = field(default_factory=dict)
    fragments: dict[str, str] = field(default_factory=dict)
    #: Keys drawn verbatim, and the patterns of keys spliced from values.
    keys: set[str] = field(default_factory=set)
    patterns: list[_Pattern] = field(default_factory=list)
    #: The settings model widgets edit (`widget_model`): their own Streamlit
    #: key is ``_<setting><view>_<hash>``, never the setting itself.
    model_keys: set[str] = field(default_factory=set)
    #: Every key-like literal, and every short label spelled as a key
    #: (`_as_key`): what a spliced value after a fixed head can be.
    literals: set[str] = field(default_factory=set)
    labels: set[str] = field(default_factory=set)
    #: Name → the literals bound to it anywhere (``name=…``, ``name = …``,
    #: a default, a ``for name in (…)``): what a pattern's leading spliced
    #: value can be.
    named: dict[str, set[str]] = field(default_factory=dict)


#: Name → the expressions it is bound to: a module's own bindings, anywhere
#: in it, or the package's module-level ones, which other modules import by
#: name or reach as ``module.NAME``.
_Bindings = dict[str, list[ast.expr]]


def _as_key(label: str) -> str:
    """``label`` the way a key built from it spells it."""
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def _source_name(node: ast.AST) -> str | None:
    """The name a spliced value is read from: ``x``, ``obj.x``, ``x.lower()``
    and ``x[0]`` all read ``x``."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return _source_name(node.func.value)
    if isinstance(node, ast.Subscript):
        return _source_name(node.value)
    return None


def _joined(parts: Iterable[_Pattern]) -> _Pattern:
    """The pattern of ``parts`` written one after another."""
    regex, lead = "", None
    for part, part_lead in parts:
        if not regex:
            lead = part_lead
        regex += part
    return regex, lead


@dataclass(frozen=True)
class _Scope:
    """What names mean where a key is made: the module's bindings, the
    package's module-level ones, and the names the enclosing function binds
    itself (parameters, loop targets), which no other binding of the same name
    in the module decides."""

    bound: _Bindings
    package: _Bindings
    local: frozenset[str] = frozenset()


def _text(node: ast.AST, scope: _Scope, depth: int = 0) -> Iterator[_Pattern]:
    """The patterns of the keys ``node`` can evaluate to, when it is a
    literal, a name bound to some, a conditional or collection of those, an
    f-string or a ``+``; nothing for anything else."""
    # Bindings can refer to each other in a cycle.
    if depth > 3:
        return
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield re.escape(node.value), None
    elif isinstance(node, (ast.Name, ast.Attribute)):
        yield from _resolved(node, scope, depth)
    elif isinstance(node, ast.IfExp):
        yield from _text(node.body, scope, depth)
        yield from _text(node.orelse, scope, depth)
    elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        for item in node.elts:
            yield from _text(item, scope, depth)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        sides = (_spliced(side, scope, depth) for side in (node.left, node.right))
        yield from map(_joined, itertools.product(*sides))
    elif isinstance(node, ast.JoinedStr):
        pieces = (_spliced(value, scope, depth) for value in node.values)
        yield from map(_joined, itertools.islice(itertools.product(*pieces), 64))


def _resolved(
    node: ast.Name | ast.Attribute, scope: _Scope, depth: int
) -> Iterator[_Pattern]:
    """The patterns a name can stand for. A parameter or loop target of the
    enclosing function is any text; what the module binds to the same name
    elsewhere may be what it is passed, so it counts too."""
    name = node.id if isinstance(node, ast.Name) else node.attr
    if isinstance(node, ast.Name) and name in scope.local:
        yield _ANY, name
    own = scope.bound.get(name) if isinstance(node, ast.Name) else None
    outer = _Scope(scope.bound, scope.package)
    for value in own or scope.package.get(name, ()):
        yield from _text(value, outer, depth + 1)


def _spliced(node: ast.AST, scope: _Scope, depth: int) -> list[_Pattern]:
    """The patterns one piece of an f-string or ``+`` can be: each of a few
    known values, or any text read from its name."""
    if isinstance(node, ast.FormattedValue):
        if node.format_spec is not None:
            return [(_ANY, None)]
        node = node.value
    known = list(dict.fromkeys(_text(node, scope, depth + 1)))
    return known if 0 < len(known) <= _MAX_SPLICED else [(_ANY, _source_name(node))]


def _assignments(nodes: Iterable[ast.AST]) -> Iterator[tuple[ast.expr, ast.expr]]:
    """``(target, value)`` for each single-target assignment among ``nodes``."""
    for node in nodes:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            yield node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            yield node.target, node.value


def _bindings(pairs: Iterable[tuple[ast.expr, ast.expr]]) -> _Bindings:
    """What each plain name among ``pairs`` is bound to that can be text: a
    literal, an f-string, another name, or a conditional of those."""
    bound: _Bindings = {}
    for target, value in pairs:
        if not isinstance(target, ast.Name):
            continue
        values = [value.body, value.orelse] if isinstance(value, ast.IfExp) else [value]
        for item in values:
            if isinstance(item, (ast.JoinedStr, ast.Name, ast.Attribute)) or (
                isinstance(item, ast.Constant) and isinstance(item.value, str)
            ):
                bound.setdefault(target.id, []).append(item)
    return bound


def _strings(node: ast.AST | None) -> list[str]:
    """The string literals ``node`` is, or holds as a tuple or list."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.Tuple, ast.List)):
        return [s for item in node.elts for s in _strings(item)]
    return []


def _named_literals(tree: ast.Module) -> Iterator[tuple[str | None, list[str]]]:
    """``(name, literals)`` for each place ``tree`` binds a name to text."""
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword):
            yield node.arg, _strings(node.value)
        elif isinstance(node, ast.arguments):
            positional = node.posonlyargs + node.args
            pairs = zip(
                positional[len(positional) - len(node.defaults) :], node.defaults
            )
            for arg, default in [*pairs, *zip(node.kwonlyargs, node.kw_defaults)]:
                yield arg.arg, _strings(default)
        elif isinstance(node, (ast.For, ast.comprehension)):
            yield _source_name(node.target), _strings(node.iter)
    for target, value in _assignments(ast.walk(tree)):
        yield _source_name(target), _strings(value)


def _model_call(node: ast.AST) -> bool:
    """Whether ``node`` draws a model widget, whose ``key=`` names the
    setting rather than the widget."""
    return isinstance(node, ast.Call) and _source_name(node.func) in (
        "draw",
        "edit_model",
    )


_Function = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda


def _local_names(function: _Function) -> frozenset[str]:
    """The names ``function`` binds without an assignment: its parameters and
    its loop, comprehension and ``with … as`` targets."""
    args = function.args
    names = {
        arg.arg
        for arg in (
            *args.posonlyargs,
            *args.args,
            *args.kwonlyargs,
            args.vararg,
            args.kwarg,
        )
        if arg is not None
    }
    for node in ast.walk(function):
        targets = (
            [node.target]
            if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension))
            else [item.optional_vars for item in node.items]
            if isinstance(node, (ast.With, ast.AsyncWith))
            else []
        )
        names.update(
            inner.id
            for target in targets
            if target is not None
            for inner in ast.walk(target)
            if isinstance(inner, ast.Name)
        )
    return frozenset(names)


def _enclosing_locals(tree: ast.Module) -> dict[int, frozenset[str]]:
    """Each node's innermost function's `_local_names`, by node id."""
    locals_of: dict[int, frozenset[str]] = {}
    # ``ast.walk`` reaches an outer function before the ones inside it.
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            names = _local_names(node)
            locals_of.update((id(inner), names) for inner in ast.walk(node))
    return locals_of


def _key_sources(tree: ast.Module) -> Iterator[tuple[ast.AST, str, frozenset[str]]]:
    """``(expression, kind, local names)`` for each expression a key is made
    from: a ``key=`` argument (``"model"`` on a model widget's call), what a
    function named ``*key*`` returns, and what one named ``*prefix*`` returns,
    which starts keys (``"prefix"``)."""
    locals_of = _enclosing_locals(tree)
    for node in ast.walk(tree):
        local = locals_of.get(id(node), frozenset())
        if isinstance(node, ast.Call):
            kind = "model" if _model_call(node) else "key"
            for kw in node.keywords:
                if kw.arg == "key":
                    yield kw.value, kind, local
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = node.name.lower()
            kind = "key" if "key" in name else "prefix" if "prefix" in name else ""
            for inner in ast.walk(node) if kind else ():
                if isinstance(inner, ast.Return) and inner.value is not None:
                    yield inner.value, kind, locals_of[id(inner)]


def _docstrings(tree: ast.Module) -> set[int]:
    scopes = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, scopes)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }


def _read_selectors(
    scan: _Scan, text: str, path: Path, line: int, source: str | None = None
) -> None:
    """Record the key selectors in one string that starts on ``line``, where a
    hole marks a value an f-string splices in: ``.st-key-name_{x}`` selects by
    prefix. ``source`` is the string as written, to count its lines in."""

    def where(found: re.Match[str]) -> str:
        # The value's line breaks miss a ``\n`` escape; the source's don't.
        written = re.search(re.escape(found.group()) + r"(?![\w-])", source or "")
        lines = (
            source.count("\n", 0, written.start())
            if source and written
            else text.count("\n", 0, found.start())
        )
        return f"{path.name}:{line + lines}"

    for found in _EXACT.finditer(text):
        if found.group(2):
            scan.prefix.setdefault((found.group(1), frozenset()), where(found))
        else:
            scan.exact.setdefault(found.group(1), where(found))
    for found in _PREFIX.finditer(text):
        excluded = _EXCLUDED.match(text, found.end())
        keys = _EXCLUDED_KEY.findall(excluded.group()) if excluded else ()
        scan.prefix.setdefault((found.group(1), frozenset(keys)), where(found))
    for found in _FRAGMENT.finditer(text):
        for part in _FRAGMENT_PART.finditer(found.group(1)):
            scan.fragments.setdefault(part.group(1), where(found))


def _scan_strings(scan: _Scan, path: Path, tree: ast.Module, source: str) -> None:
    """Read the selectors in a module's strings and f-strings, and note its
    key-like literals."""
    skip = _docstrings(tree) | {
        id(piece)
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for piece in node.values
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(
                str(v.value) if isinstance(v, ast.Constant) else _HOLE
                for v in node.values
            )
            _read_selectors(scan, text, path, node.lineno)
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in skip
        ):
            segment = (
                ast.get_source_segment(source, node)
                if "st-key-" in node.value
                else None
            )
            _read_selectors(scan, node.value, path, node.lineno, segment)
            if node.value and _KEY_LIKE.fullmatch(node.value):
                scan.literals.add(node.value)
            if len(node.value) <= _LABEL_LENGTH:
                scan.labels.add(_as_key(node.value))
    for name, values in _named_literals(tree):
        if name and values:
            scan.named.setdefault(name, set()).update(values)


def _scan_keys(scan: _Scan, tree: ast.Module, package: _Bindings) -> None:
    """Record the keys a module draws."""
    bound = _bindings(_assignments(ast.walk(tree)))
    for source, kind, local in _key_sources(tree):
        for regex, lead in _text(source, _Scope(bound, package, local)):
            if kind == "model":
                scan.model_keys.add(_unescaped(regex))
            elif kind == "prefix":
                scan.patterns.append((regex + _ANY, lead))
            elif _ANY in regex:
                scan.patterns.append((regex, lead))
            else:
                scan.keys.add(_unescaped(regex))


def _scan(package: Path = PACKAGE) -> _Scan:
    scan = _Scan()
    for path in sorted(package.rglob("*.js")):
        _read_selectors(scan, path.read_text(encoding="utf-8"), path, 1)
    sources = {
        path: path.read_text(encoding="utf-8") for path in sorted(package.rglob("*.py"))
    }
    trees = {path: ast.parse(source) for path, source in sources.items()}
    constants = _bindings(
        pair for tree in trees.values() for pair in _assignments(tree.body)
    )
    for path, tree in trees.items():
        _scan_strings(scan, path, tree, sources[path])
        _scan_keys(scan, tree, constants)
    return scan


def _unescaped(regex: str) -> str:
    return re.sub(r"\\(.)", r"\1", regex)


def _fixed(regex: str) -> list[str]:
    """A key pattern's fixed pieces, unescaped."""
    return [_unescaped(piece) for piece in regex.split(_ANY)]


def _fixed_letters(regex: str) -> int:
    """How many letters and digits a key pattern fixes."""
    return len(re.sub(r"[\W_]", "", "".join(_fixed(regex))))


def _fills(scan: _Scan, pattern: _Pattern, key: str) -> bool:
    """Whether ``pattern`` draws ``key``: every value it leaves open is one
    the code spells out. A leading value must be a literal bound to the name
    it is read from, since nearly any literal could start a key. A later one,
    after a fixed head, is any key-like literal or label (`palette_tile_key`):
    a known limit, as a positional argument binds no name."""
    regex, lead = pattern
    found = re.fullmatch(regex.replace(_ANY, f"({_ANY})"), key)
    if not found:
        return False
    parts = found.groups()
    leading = not _fixed(regex)[0]
    if leading and parts[0] not in scan.named.get(lead or "", ()):
        return False
    return all(p in scan.literals or p in scan.labels for p in parts[leading:])


def _draws(scan: _Scan, key: str) -> bool:
    """Whether the code draws ``key``: verbatim, or by a pattern that says
    enough about it (`_fills`). A template's placeholder is any value."""
    patterns = [p for p in scan.patterns if _fixed_letters(p[0]) >= _MIN_FIXED]
    if _PLACEHOLDER.search(key):
        template = _ANY.join(re.escape(p) for p in _PLACEHOLDER.split(key))
        sample = _PLACEHOLDER.sub("x", key)
        return any(re.fullmatch(template, drawn) for drawn in scan.keys) or any(
            re.fullmatch(regex, sample) for regex, _ in patterns
        )
    return key in scan.keys or any(_fills(scan, p, key) for p in patterns)


def _draws_prefix(scan: _Scan, selector: tuple[str, frozenset[str]]) -> bool:
    """Whether some key the code draws starts with the selector's prefix,
    other than the keys the selector leaves out. A model widget's key is
    ``_<setting><view>_<hash>`` (`widget_model`), so ``_<setting>_`` starts
    the key of the control editing ``<setting>``. A pattern counts when its
    fixed head starts the prefix, whatever it splices in after: a known
    limit."""
    start, excluded = selector
    if any(key.startswith(start) for key in scan.keys - excluded):
        return True
    if start.startswith("_") and start.endswith("_"):
        return start.strip("_") in scan.model_keys
    for regex, _ in scan.patterns:
        head = _fixed(regex)[0]
        # A head shorter than ``start`` still starts it when the value spliced
        # after the head can begin with the rest of ``start``.
        if head.startswith(start) or (
            head and start.startswith(head) and re.match(regex, start + "x")
        ):
            return True
    return False


def _draws_fragment(scan: _Scan, fragment: str) -> bool:
    """Whether some key the code draws contains ``fragment``."""
    return any(fragment in key for key in scan.keys) or any(
        fragment in piece for regex, _ in scan.patterns for piece in _fixed(regex)
    )


def _stale(scan: _Scan) -> list[str]:
    stale = [
        *(
            f"{where}: .st-key-{key}"
            for key, where in scan.exact.items()
            if not _draws(scan, key)
        ),
        *(
            f'{where}: [class*="st-key-{selector[0]}"]'
            for selector, where in scan.prefix.items()
            if not _draws_prefix(scan, selector)
        ),
        *(
            f'{where}: [class*="{fragment}"]'
            for fragment, where in scan.fragments.items()
            if not _draws_fragment(scan, fragment)
        ),
    ]
    return sorted(stale)


def test_every_key_selector_names_a_key_the_code_draws():
    scan = _scan()
    assert scan.exact and scan.prefix, "no st-key selectors found: has the CSS moved?"
    stale = _stale(scan)
    assert not stale, (
        "These selectors target a widget key no code draws. Rename them with "
        "the key or delete them. If the key is still drawn, pass it as "
        "``key=`` from a literal or a name bound to one (see this module's "
        "docstring):\n" + "\n".join(stale)
    )


def test_a_renamed_key_leaves_its_selector_reported(tmp_path):
    """A selector whose key is drawn nowhere is reported: also when an
    unrelated literal could start it, when only a model widget names it, and
    when its prefix matches only the key it leaves out. Keys built from
    constants, imported constants, bound names, named arguments and a
    parameter another function binds as a local are found."""
    (tmp_path / "names.py").write_text("SHOW = 'show_chips'\n")
    (tmp_path / "view.py").write_text(
        "from .names import SHOW\n"
        "_P = 'adv_only_'\n"
        "ICONS = {'plot_controls': '⚙'}\n"
        "def section(host, name, side, prefix):\n"
        "    host.container(key=f'{_P}{name}')\n"
        "    host.container(key=f'{prefix}_header')\n"
        "    host.container(key=f'guide_pill_{side}')\n"
        "    host.container(key='data_totals')\n"
        "    host.container(key='data_table_links')\n"
        "    host.toggle('Show', key=SHOW)\n"
        "    ModelMenu().draw(host.selectbox, 'Mode', key='mode')\n"
        "    cell_key = f'{side}_cell'\n"
        "    host.button('Confirm', key=f'{cell_key}_confirm')\n"
        "section(None, 'chips', 'left', prefix='tour')\n"
        "def table(host, kind):\n"
        "    host.container(key=f'data_tab_{kind}')\n"
        "def other(host):\n"
        "    kind = 'other'\n"
        "table(None, 'words')\n"
    )
    (tmp_path / "styles.py").write_text(
        "CSS = '''.st-key-adv_only_chips {} .st-key-data_totals {}\n"
        '.st-key-show_chips {} [class*="st-key-"][class*="_cell_confirm"] {}\n'
        ".st-key-tour_header {} .st-key-guide_pill___KIND__ {}\n"
        ".st-key-data_total {} .st-key-data_tab_words {} .st-key-mode {}\n"
        ".st-key-plot_controls_header {}\n"
        "[class*=\"st-key-data_table_\"]:not(.st-key-data_table_links) {}'''\n"
    )
    (tmp_path / "keys.js").write_text("// shortcuts\nfind('.st-key-gone');\n")
    assert _stale(_scan(tmp_path)) == [
        "keys.js:2: .st-key-gone",
        "styles.py:4: .st-key-data_total",
        "styles.py:4: .st-key-mode",
        "styles.py:5: .st-key-plot_controls_header",
        'styles.py:6: [class*="st-key-data_table_"]',
    ]


def test_text_selection_is_also_turned_off_in_safari():
    """Safari reads only the prefixed property."""
    missing = [
        f"{path.relative_to(PACKAGE)}: {line.strip()}"
        for path in PACKAGE.rglob("*")
        if path.suffix in {".py", ".css", ".js", ".html"}
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.search(r"(?<!-)user-select:\s*none", line)
        and "-webkit-user-select" not in line
    ]
    assert not missing
