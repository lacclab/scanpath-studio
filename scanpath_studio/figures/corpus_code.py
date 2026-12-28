"""A Corpus Analysis chart's input table and the code to redraw it.

The table is the input to a figure builder, after analysis. In particular the
rows a profile draws can include gaps that its results CSV leaves out.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from ..shared.citation import file_metadata
from .code_snippet import ReproductionCode, cite_comment, python_literal, wrap_command
from .figure_style import CHART_FONT_FAMILY

if TYPE_CHECKING:
    import plotly.graph_objects as go


class Chart:
    """The same arguments for the plot on screen, Python and the corpus CLI."""

    def __init__(
        self,
        data: pd.DataFrame | Mapping[str, np.ndarray],
        *,
        kind: str,
        **options: object,
    ) -> None:
        self._data = data
        self.options: dict[str, Any] = {"kind": kind, **options}

    @property
    def data(self) -> pd.DataFrame:
        if isinstance(self._data, pd.DataFrame):
            return self._data
        return _stack_groups(self._data)

    def draw(self) -> go.Figure:
        from ..api import plot_corpus_figure

        return plot_corpus_figure(self.data, **self.options)

    def download(self) -> bytes:
        """Parquet keeps IDs such as '001' and 'NA', missing values and floats."""
        table = self.data
        if self.options["kind"] == "stimulus" and self.options["stimulus_settings"].get(
            "redact_text"
        ):
            from .plots import redact_word_text

            table = redact_word_text(table)
        return chart_parquet(table)

    def download_input(self) -> tuple[str, bytes | Callable[[], bytes]]:
        """Name the file by its contents so a changed selection cannot reuse it."""
        kind = self.options["kind"]
        if not isinstance(self._data, pd.DataFrame) and all(
            not values.dtype.hasobject for values in self._data.values()
        ):
            # A distribution can have millions of observations. Use the plotted
            # arrays to name it and only stack and serialize on a download click.
            digest = _groups_digest(self._data)
            return f"{kind}-{digest}.parquet", self.download
        payload = self.download()
        digest = hashlib.sha256(payload).hexdigest()[:12]
        return f"{kind}-{digest}.parquet", payload

    def code(self, filename: str) -> ReproductionCode:
        """Use an ordinary data file and explicit, editable plot settings."""
        from ..analysis.analysis_recipe import jsonable

        opts = jsonable({k: v for k, v in self.options.items() if v is not None})
        if opts.get("font_family") == CHART_FONT_FAMILY:
            del opts["font_family"]
        output = filename.removesuffix(".parquet") + ".html"
        lines = [
            cite_comment(python=True),
            "import pandas as pd",
            "import scanpath_studio as sps",
            "",
            f"data = pd.read_parquet({filename!r})",
            "fig = sps.plot_corpus_figure(",
            "    data,",
            *(f"    {name}={python_literal(value)}," for name, value in opts.items()),
            ")",
            f"sps.save_figure(fig, {output!r})",
        ]
        argv = ["scanpath-studio", "corpus", "--input", filename]
        for name, value in opts.items():
            argv.extend(_arguments(name, value))
        return ReproductionCode(
            python="\n".join(lines),
            cli=cite_comment(python=False) + "\n" + wrap_command([*argv, "-o", output]),
        )


def chart_parquet(data: pd.DataFrame) -> bytes:
    """Keep the software citation without carrying source table metadata."""
    table = data.copy(deep=False)
    table.attrs = {**file_metadata()}
    return table.to_parquet(index=False)


def chart_archive(
    filename: str, payload: bytes | Callable[[], bytes], code: ReproductionCode
) -> bytes:
    """Bundle the same scripts the panel displays with their matching input."""
    buffer = io.BytesIO()
    stem = filename.removesuffix(".parquet")
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(filename, payload if isinstance(payload, bytes) else payload())
        archive.writestr(f"{stem}.py", code.python + "\n")
        archive.writestr(f"{stem}.sh", code.cli + "\n")
    return buffer.getvalue()


_FLAGS = {
    "canvas_width": "--width",
    "base_font_size": "--font-size",
    "as_percent": "--percent",
}


def _arguments(name: str, value: object) -> list[str]:
    flag = _FLAGS.get(name, "--" + name.replace("_", "-"))
    if isinstance(value, bool):
        return [flag] if value else []
    if name == "colors" and isinstance(value, (list, tuple)):
        return [
            token
            for key, color in zip(("primary", "secondary"), value, strict=False)
            for token in (f"--{key}-color", str(color))
        ]
    if name == "legend" and isinstance(value, Mapping):
        from .plots import legend_spec_text

        value = legend_spec_text(value)
    if name == "stimulus_settings":
        value = json.dumps(
            value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
    if name in {"x_range", "y_range"} and isinstance(value, (list, tuple)):
        # argparse reads a negative exponent like -1e-05 as another flag.
        return [flag, *(format(Decimal(str(v)), "f") for v in value)]
    if name == "group_labels" and isinstance(value, (list, tuple)):
        if any(str(v).startswith("-") for v in value):
            return [f"--group-label={label}" for label in value]
        return [flag, *map(str, value)]
    text = str(value)
    return [f"{flag}={text}"] if text.startswith("-") else [flag, text]


def _groups_digest(groups: Mapping[str, np.ndarray]) -> str:
    """Hash every observation in order, including group boundaries and labels."""
    digest = hashlib.sha256()
    for name, values in groups.items():
        array = np.ascontiguousarray(values)
        digest.update(json.dumps([name, array.dtype.str, array.shape]).encode())
        digest.update(memoryview(array))
    return digest.hexdigest()[:12]


def _stack_groups(groups: Mapping[str, np.ndarray]) -> pd.DataFrame:
    """Stack the observations, preserving each group's name and order."""
    return (
        pd.concat(
            [
                pd.DataFrame({"series": name, "value": values})
                for name, values in groups.items()
            ],
            ignore_index=True,
        )
        if groups
        else pd.DataFrame(columns=["series", "value"])
    )


def stimulus_options(
    label: str, settings: Mapping[str, Any] | None, fonts: dict[str, Any]
) -> dict[str, Any]:
    """Only the presentation settings of the stimulus heatmap, with no file inputs."""
    from .figure_fields import COLORBAR_DEFAULTS, INDEX_LABEL_OPTIONS

    allowed = {
        *INDEX_LABEL_OPTIONS,
        *COLORBAR_DEFAULTS,
        "canvas_height",
        "column_labels",
        "show_text",
        "heatmap_norm",
        "marker_size_range",
        "heatmap_colorscale",
        "text_color",
        "redact_text",
        "background_color",
        "line_spacing",
        "scale_text_to_boxes",
        "fit_to_monitor",
        "crop_margin",
        "x_range",
        "y_range",
    }
    if settings is not None and not isinstance(settings, Mapping):
        raise ValueError("Stimulus settings must be a JSON object.")
    display = dict(settings or {})
    display.pop("representative_reading", None)
    if unknown := display.keys() - allowed:
        raise ValueError(f"Unknown stimulus settings: {', '.join(sorted(unknown))}")
    display.setdefault("canvas_height", 720)
    return dict(
        **fonts,
        **display,
        x_field="x",
        y_field="y",
        show_word_boxes=True,
        show_fixations=False,
        show_fixation_index=False,
        show_saccades=False,
        show_heatmap=True,
        color_by="value",
        heatmap_metric=None,
        heatmap_style="Word boxes",
        fixation_color_range=None,
        heatmap_color_range=None,
        heatmap_column="value",
        heatmap_title=label,
    )


def stimulus_figure(
    data: pd.DataFrame,
    label: str,
    settings: Mapping[str, Any] | None,
    fonts: dict[str, Any],
) -> go.Figure:
    """Recreate the cached stimulus panel using its aggregate word boxes."""
    from .plots import make_scanpath_figure

    options = stimulus_options(label, settings, fonts)
    fig = make_scanpath_figure(data, pd.DataFrame(), **options)
    if settings and (chosen := settings.get("representative_reading")):
        fig.update_layout(
            meta={**(fig.layout.meta or {}), "representative_reading": chosen}
        )
    return fig
