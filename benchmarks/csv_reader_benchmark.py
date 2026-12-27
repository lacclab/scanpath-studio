"""Compare the CSV import contract and cost with pyarrow.csv, outside the app.

From the checkout, run `uv run python -m benchmarks.csv_reader_benchmark`.
Use --json to save each comparison, routing decision and timing observation.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import gzip
import hashlib
import io
import json
import logging
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pyarrow as pa
import pyarrow.csv as arrow_csv

from scanpath_studio.dataio import data

PRODUCTION = data._read_delimited
ENGINES = ("production", "arrow", "guarded")
SAMPLE = Path(data.__file__).parents[1] / "sample_data"


def restore_strings(frame: pd.DataFrame, plan: data.ReadPlan) -> None:
    """Apply the read plan's distinct identity, literal-text and numeric policies."""
    for column in frame.select_dtypes(include=["str"]):
        if column in plan.verbatim:
            continue
        values = frame[column]
        if column in plan.identity:
            frame[column] = values.mask(values.eq(""))
            continue
        extra = plan.na_values.get(column, ())
        masked = values.mask(values.isin(data.PANDAS_DEFAULT_NA.union(extra)))
        if extra:
            # A column Arrow inferred as text because of EyeLink's "." may be numeric.
            try:
                masked = pd.to_numeric(masked)
            except ValueError:
                pass
        frame[column] = masked


def arrow_frame(
    source: object, sep: str, columns: Sequence[str], plan: data.ReadPlan | None
) -> pd.DataFrame:
    types = {c: pa.string() for c in (*plan.identity, *plan.verbatim)} if plan else {}
    table = arrow_csv.read_csv(
        source,
        parse_options=arrow_csv.ParseOptions(delimiter=sep, newlines_in_values=True),
        convert_options=arrow_csv.ConvertOptions(
            include_columns=list(columns),
            column_types=types,
            null_values=sorted(data.PANDAS_DEFAULT_NA),
        ),
    )
    if plan is not None and any(pa.types.is_binary(t) for t in table.schema.types):
        raise ValueError("column contains non-UTF-8 text")
    frame = table.to_pandas()
    if plan is not None:
        restore_strings(frame, plan)
    return frame


def projected_columns(
    buf: object, sep: str, columns: Sequence[str], header: Sequence[str] | None
) -> list[str]:
    if not columns:
        return []
    if header is None:
        header = data._header(buf, sep)
        data._rewind(buf)
    if not set(columns).issubset(header):
        raise KeyError("unknown projected field")
    return [c for c in header if c in columns]


def decoder(
    engine: str,
    routes: Counter,
    buf: object,
    sep: str,
    plan: data.ReadPlan | None,
    **kw: object,
) -> pd.DataFrame:
    original = functools.partial(PRODUCTION, sep=sep, plan=plan, **kw)
    if "nrows" in kw or kw.get("filter_chunk") is not None:
        routes["pandas bounded/chunked"] += 1
        return original(buf)
    columns = (plan.columns or ()) if plan else ()
    if engine == "arrow":
        routes["arrow"] += 1
        return arrow_frame(buf, sep, columns, None)

    # ZIP accounting belongs to the original member stream. Do not consume it
    # speculatively and retry a different stream after an early Arrow error.
    if not data._can_reread(buf) or isinstance(buf, io.TextIOBase):
        routes["pandas stream"] += 1
        return original(buf)
    head = data._peek(buf, data._BINARY_SNIFF_BYTES)
    if data._bom_encoding(head) or b"\x00" in head:
        routes["pandas encoding/binary"] += 1
        return original(buf)
    header = kw.get("file_columns")
    reason = "pandas after Arrow"
    try:
        columns = projected_columns(buf, sep, columns, header)
        frame = arrow_frame(buf, sep, columns, plan or data.ReadPlan())
    except KeyError:
        reason = "pandas missing columns"
    except (pa.ArrowInvalid, ValueError):
        pass
    else:
        routes["arrow"] += 1
        return frame
    routes[reason] += 1
    data._rewind(buf)
    return original(buf)


@contextlib.contextmanager
def reader(engine: str) -> Iterator[Counter]:
    routes = Counter()
    if engine == "production":
        yield routes
    else:
        with patch.object(
            data, "_read_delimited", functools.partial(decoder, engine, routes)
        ):
            yield routes


@dataclass
class Case:
    name: str
    read: Callable[[], pd.DataFrame]


def named(body: bytes | str, filename: str = "table.csv") -> io.BytesIO | io.StringIO:
    buf = io.BytesIO(body) if isinstance(body, bytes) else io.StringIO(body)
    buf.name = filename
    return buf


def archive(members: dict[str, bytes]) -> io.BytesIO:
    stream = io.BytesIO()
    stream.name = "archive.zip"
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in members.items():
            zf.writestr(name, body)
    stream.seek(0)
    return stream


class OneWay(io.BytesIO):
    def seekable(self) -> bool:
        return False

    def seek(self, *_args: int) -> int:
        raise io.UnsupportedOperation("one-way stream")


PROJECT = data.ReadPlan(
    columns=("id", "label", "value"),
    identity=("id",),
    verbatim=("label",),
    na_values={"value": ["."]},
)
ORDINARY = b"id,label,value,extra\n001,fox,1,x\n002,crow,2,y\n"
RAGGED = (
    b'id,label,value,extra\n\n007,"two\nlines",1,x\n008,wrong,2,y,NA\n009,short,3\n'
)


def text_cases() -> list[Case]:
    rows = [
        ("projected fields", ORDINARY),
        (
            "identity, literal words, numeric sentinels",
            b"id,label,value,extra\n001,001,1,x\n1E7,NA,.,y\nNA,None,3,z\nNULL,null,NA,a\n,,4,b\n",
        ),
        (
            "numeric-only padded IDs and words",
            b"id,label,value,extra\n007,009,1,x\n010,003,2,y\n",
        ),
        (
            "quoted separator and escaped quotes",
            b'id,label,value,extra\n7,"a,""b""",1,x\n',
        ),
        (
            "quoted CRLF header and value",
            b'id;label;value;"Notes\r\n(detail)"\r\n7;"a\r\nb";1;x\r\n',
        ),
        ("semicolon and decimal comma", b"id;label;value;extra\n7;caf\xc3\xa9;1,5;x\n"),
        ("pipe in TXT", ORDINARY.replace(b",", b"|")),
        ("missing final newline", ORDINARY.rstrip(b"\n")),
        ("short record", b"id,label,value,extra\n7,a\n8,b,2,z\n"),
        ("trailing delimiters", b"id,label,value,extra\n7,a,1,z,\n8,b,2,z,\n"),
        ("extra after physical newline", RAGGED),
        (
            "unnamed R row labels",
            b"id,label,value,extra\n1,007,foo,2,x\n2,009,bar,4,y\n",
        ),
        ("duplicate and empty headers", b"id,label,value,,label\n7,a,1,x,b\n"),
        ("leading empty header line", b"\n" + ORDINARY),
        ("empty", b""),
        ("header only", ORDINARY.splitlines(keepends=True)[0]),
        ("unterminated quote", b'id,label,value,extra\n7,a,1,"never closed\n'),
        ("binary named CSV", b"\x89PNG\r\n\x1a\n\x00\x00payload"),
        ("encoding cp1252", ORDINARY.replace(b"fox", b"caf\xe9")),
        ("encoding latin1", ORDINARY.replace(b"fox", b"a\x81")),
        ("UTF-8 BOM", ORDINARY.decode().encode("utf-8-sig")),
        ("UTF-16 BOM", ORDINARY.decode().encode("utf-16")),
        ("UTF-32 BOM", ORDINARY.decode().encode("utf-32")),
    ]
    cases = []
    for label, body in rows:
        name = "table.txt" if label == "pipe in TXT" else "table.csv"
        cases.append(
            Case(
                label, lambda b=body, n=name: data.read_table(named(b, n), plan=PROJECT)
            )
        )
    return cases


def with_zip_limit(body: bytes, settings: dict[str, int]) -> pd.DataFrame:
    with contextlib.ExitStack() as stack:
        for key, value in settings.items():
            stack.enter_context(patch.object(data, key, value))
        return data.read_table(archive({"a.csv": body, "b.csv": body}), plan=PROJECT)


def limited_sample() -> pd.DataFrame:
    with patch.object(data, "_SAMPLE_BYTES", len(ORDINARY) - 3):
        return data.read_table_sample(archive({"table.csv": ORDINARY * 3}))


def limited_stream() -> pd.DataFrame:
    # A trusted, tiny stream with a deliberately smaller budget; no malformed archive.
    with io.BufferedReader(
        data._BudgetedZipMember(io.BytesIO(ORDINARY), 12, "tiny.csv")
    ) as buf:
        return data._read_delimited(
            buf, ",", PROJECT, file_columns=["id", "label", "value", "extra"]
        )


def extra_cases() -> list[Case]:
    whole = data.ReadPlan(identity=("id",), verbatim=("label",))
    return [
        Case(
            "file order for reversed projection",
            lambda: data.read_table(
                named(ORDINARY), plan=replace(PROJECT, columns=("value", "id", "label"))
            ),
        ),
        Case(
            "mapped large trial group and blank durations",
            lambda: data.read_mapped_table(
                named(
                    b"participant_id,trial_id,x,y,fixation_duration,trial_group\n"
                    b"alice,one,1,9,,12345678901234567890\nalice,one,2,8,,\n"
                ),
                kind="fixations",
                filter_fields=["trial_group"],
            ),
        ),
        Case(
            "absent requested column",
            lambda: data.read_table(
                named(ORDINARY), plan=replace(PROJECT, columns=("id", "absent"))
            ),
        ),
        Case(
            "duplicate and unnamed unprojected headers",
            lambda: data.read_table(
                named(b"id,,label,label\n007,x,foo,bar\n"), plan=whole
            ),
        ),
        Case(
            "late unclosed quote",
            lambda: data.read_table(
                named(
                    b"id,label,value,extra\n"
                    + b"007,a,1,x\n" * 35000
                    + b'008,b,2,"unclosed'
                ),
                plan=whole,
            ),
        ),
        Case(
            "ragged rows note lists first five physical lines",
            lambda: data.read_table(
                named(ORDINARY + b"5,fox,1,x,NA\n" * 7), plan=PROJECT
            ),
        ),
        Case("whole ragged", lambda: data.read_table(named(RAGGED), plan=whole)),
        Case("unplanned ragged", lambda: data.read_table(named(RAGGED))),
        Case(
            "unplanned dates, floats, booleans and nulls",
            lambda: data.read_table(
                named(
                    b"a,b,c,d\n2025-01-01,0.123456789012345678,true,NA\n2025-01-02,1.6,false,abc\n"
                )
            ),
        ),
        Case(
            "late mixed numeric and text",
            lambda: data.read_table(
                named(b"id,value\n" + b"001,12345678\n" * 100000 + b"002,nonnumeric\n")
            ),
        ),
        Case(
            "text upload",
            lambda: data.read_table(named(ORDINARY.decode()), plan=PROJECT),
        ),
        Case(
            "one-way binary",
            lambda: data._read_delimited(OneWay(ORDINARY), ",", PROJECT),
        ),
        Case(
            "Excel-named TSV",
            lambda: data.read_table(
                named(ORDINARY.replace(b",", b"\t"), "fix.xls"), plan=PROJECT
            ),
        ),
        Case(
            "zipped cp1252",
            lambda: data.read_table(
                archive({"a.csv": ORDINARY.replace(b"fox", b"\xe9")}), plan=PROJECT
            ),
        ),
        Case(
            "zipped mixed widths and physical lines",
            lambda: data.read_table(archive({"a.csv": RAGGED}), plan=PROJECT),
        ),
        Case(
            "zipped full width error",
            lambda: data.read_table(archive({"a.csv": RAGGED}), plan=whole),
        ),
        Case(
            "heterogeneous ZIP and provenance",
            lambda: data.read_table(
                archive(
                    {
                        "p1/fix.csv": ORDINARY,
                        "p2/fix.csv": b"id,value\n003,3\n",
                        "__MACOSX/unused.csv": ORDINARY,
                    }
                ),
                plan=PROJECT,
            ),
        ),
        Case("ZIP limited sample bytes", limited_sample),
        Case(
            "mixed report ZIP by kind",
            lambda: data.read_table(
                archive(
                    {
                        "fix.csv": b"participant_id,fixation_duration,x,y\n007,100,50,75\n",
                        "words.csv": b"IA_LABEL,IA_LEFT,IA_RIGHT,IA_TOP,IA_BOTTOM\nfox,1,2,3,4\n",
                    }
                ),
                kind="fixations",
                plan=data.ReadPlan(identity=("participant_id",)),
            ),
        ),
        Case("empty ZIP", lambda: data.read_table(archive({}), plan=PROJECT)),
        Case(
            "bad ZIP",
            lambda: data.read_table(named(b"not a zip", "bad.zip"), plan=PROJECT),
        ),
        Case(
            "ZIP member limit",
            lambda: with_zip_limit(ORDINARY, {"ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES": 12}),
        ),
        Case(
            "ZIP total limit",
            lambda: with_zip_limit(
                ORDINARY, {"ZIP_MAX_TOTAL_UNCOMPRESSED_BYTES": len(ORDINARY) + 1}
            ),
        ),
        Case(
            "ZIP ratio limit",
            lambda: with_zip_limit(
                ORDINARY * 8,
                {"ZIP_RATIO_CHECK_MIN_BYTES": 1, "ZIP_MAX_COMPRESSION_RATIO": 2},
            ),
        ),
        Case("actual byte budget", limited_stream),
        Case(
            "two-row sample",
            lambda: data.read_table_sample(named(ORDINARY * 3), nrows=2),
        ),
        Case(
            "zipped two-row sample",
            lambda: data.read_table_sample(
                archive({"table.csv": ORDINARY * 3}), nrows=2
            ),
        ),
        Case(
            "chunk filter",
            lambda: data._read_delimited(
                named(ORDINARY),
                ",",
                PROJECT,
                filter_chunk=lambda f: f.loc[f["value"] > 1],
            ),
        ),
    ]


def outcome(case: Case, engine: str) -> tuple[pd.DataFrame | dict, dict]:
    with reader(engine) as routes:
        try:
            return case.read(), dict(routes)
        except Exception as err:  # keep raw and user-facing diagnostics for each reader
            message = data.explain_read_error("table.csv", err)
            return {
                "exception": type(err).__name__,
                "message": str(err),
                "user_message": str(message),
                "detail": message.detail,
            }, dict(routes)


def compare(left: pd.DataFrame | dict, right: pd.DataFrame | dict) -> dict:
    if isinstance(left, dict) or isinstance(right, dict):

        def describe(item: pd.DataFrame | dict) -> str | dict:
            if isinstance(item, dict):
                return item
            return {
                "shape": item.shape,
                "columns": item.columns.tolist(),
                "attrs": item.attrs,
            }

        return {
            "equal": isinstance(left, dict)
            and isinstance(right, dict)
            and left == right,
            "production": describe(left),
            "candidate": describe(right),
        }
    if (
        list(left.columns) != list(right.columns)
        or left.shape != right.shape
        or not left.index.equals(right.index)
    ):
        return {
            "equal": False,
            "shape": [left.shape, right.shape],
            "columns": [list(left.columns), list(right.columns)],
            "notes": [left.attrs, right.attrs],
        }
    issues = {}
    for col in left:
        a, b = left[col], right[col]
        if not a.equals(b):
            equal_cells = (a.eq(b).fillna(False) | (a.isna() & b.isna())).fillna(False)
            different = a.index[~equal_cells]
            issues[col] = {
                "dtype": [str(a.dtype), str(b.dtype)],
                "differing_cells": len(different),
            }
            if len(different):
                i = different[0]
                issues[col]["first"] = [repr(a.at[i]), repr(b.at[i])]
    attrs_equal = left.attrs == right.attrs
    try:
        pd.testing.assert_frame_equal(
            left, right, check_exact=True, check_index_type=True, check_column_type=True
        )
    except AssertionError:
        frame_equal = False
    else:
        frame_equal = True
    return {
        "equal": frame_equal and attrs_equal,
        "columns_differing": issues,
        "attrs_equal": attrs_equal,
        "production_notes": left.attrs,
        "candidate_notes": right.attrs,
    }


def invalid_row_numbers() -> dict:
    observed = {}
    for threaded in (True, False):
        rows = []

        def skip(row: arrow_csv.InvalidRow) -> str:
            rows.append(
                {"number": row.number, "fields": row.actual_columns, "text": row.text}
            )
            return "skip"

        table = arrow_csv.read_csv(
            io.BytesIO(RAGGED),
            read_options=arrow_csv.ReadOptions(use_threads=threaded),
            parse_options=arrow_csv.ParseOptions(
                newlines_in_values=True, invalid_row_handler=skip
            ),
        )
        observed[str(threaded)] = {"invalid": rows, "retained": table.num_rows}
    return observed


def benchmark_read(path: Path, mode: str) -> pd.DataFrame:
    if mode == "narrow":
        plan = data.ReadPlan(
            columns=("participant_id", "IA_ID", "IA_LABEL"),
            identity=("participant_id",),
            verbatim=("IA_LABEL",),
        )
        return data.read_table(path, plan=plan)
    if mode == "all":
        return data.read_table(path)
    return data.read_mapped_table(path, kind=mode, filter_fields=["article_title"])


def peak_mib() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024**2 if sys.platform == "darwin" else 1024)


def worker(engine: str, path: Path, mode: str) -> None:
    before = peak_mib()
    with reader(engine) as routes:
        start = time.perf_counter()
        try:
            result = benchmark_read(path, mode)
        except (ValueError, pa.ArrowInvalid) as exc:
            shape, error = None, type(exc).__name__
        else:
            shape, error = result.shape, None
        elapsed = time.perf_counter() - start
    print(
        json.dumps(
            {
                "seconds": elapsed,
                "peak_mib": peak_mib(),
                "initial_peak_mib": before,
                "shape": shape,
                "error": error,
                "routes": dict(routes),
            }
        )
    )


def combine_tsv(source: Path, target: Path) -> None:
    """Combine the original PoTeC scanpath files, retaining one identical header."""
    files = sorted(source.glob("*_scanpath.tsv"))
    if not files:
        raise ValueError(f"No *_scanpath.tsv files in {source}")
    with files[0].open("rb") as header:
        expected = header.readline().rstrip(b"\r\n")
    with target.open("wb") as out:
        out.write(expected + b"\n")
        for path in files:
            with path.open("rb") as f:
                if f.readline().rstrip(b"\r\n") != expected:
                    raise ValueError(f"Different header in {path.name}")
                body = f.read()
                out.write(body)
                if body and not body.endswith(b"\n"):
                    out.write(b"\n")


def prepare(directory: Path, copies: int) -> dict[str, tuple[Path, str]]:
    src = SAMPLE / "ia.csv"
    larger = directory / "large-ia.csv"
    with src.open("rb") as f:
        header = f.readline()
        body = f.read()
    with larger.open("wb") as out:
        out.write(header)
        for _ in range(copies):
            out.write(body)
    ragged = directory / "late-extra-field.csv"
    shutil.copyfile(larger, ragged)
    with ragged.open("ab") as out:
        out.write(b",".join([b"extra"] * (header.count(b",") + 2)) + b"\n")
    zipped = directory / "large-ia.zip"
    with zipfile.ZipFile(zipped, "w", zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo("ia.csv")
        info.compress_type = zipfile.ZIP_DEFLATED
        with zf.open(info, "w") as member, larger.open("rb") as full:
            shutil.copyfileobj(full, member)
    return {
        "bundled words": (src, "words"),
        "bundled fixations": (SAMPLE / "fixations.csv", "fixations"),
        "large mapped": (larger, "words"),
        "large narrow": (larger, "narrow"),
        "large whole": (larger, "all"),
        "large ZIP": (zipped, "words"),
        "late extra field": (ragged, "words"),
    }


def timings(profiles: dict, repeats: int) -> dict:
    result = {}
    for label, (path, mode) in profiles.items():
        results = {engine: [] for engine in ENGINES}
        for repeat in range(repeats):
            for i in range(len(ENGINES)):
                engine = ENGINES[(i + repeat) % len(ENGINES)]
                args = [sys.executable, __file__, "--worker", engine, str(path), mode]
                run = subprocess.check_output(args, text=True)
                results[engine].append(json.loads(run))
        for engine, samples in results.items():
            median = statistics.median(s["seconds"] for s in samples)
            peak = statistics.median(s["peak_mib"] for s in samples)
            status = samples[0]["error"] or "read"
            print(
                f"{label:<20} {engine:<12} {median:7.3f} s {peak:7.1f} MiB {status}",
                flush=True,
            )
        with path.open("rb") as f:
            checksum = hashlib.file_digest(f, "sha256").hexdigest()
        result[label] = {
            "input_bytes": path.stat().st_size,
            "sha256": checksum,
            "runs": results,
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--copies", type=int, default=24)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json", type=Path)
    parser.add_argument(
        "--checks-only", action="store_true", help="skip the timing subprocesses"
    )
    parser.add_argument(
        "--potec", type=Path, help="optional PoTeC directory containing *_scanpath.tsv"
    )
    parser.add_argument("--worker", nargs=3, help=argparse.SUPPRESS)
    args = parser.parse_args()
    logging.getLogger("streamlit.runtime.caching.cache_data_api").setLevel(
        logging.ERROR
    )
    if args.worker:
        engine, path, mode = args.worker
        return worker(engine, Path(path), mode)
    if args.repeats < 1 or args.copies < 1:
        parser.error("--copies and --repeats must be positive")
    environment = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "pyarrow": pa.__version__,
        "arrow_cpu_count": pa.cpu_count(),
        "copies": args.copies,
        "repeats": args.repeats,
    }
    print(environment, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        profiles = prepare(directory, args.copies)
        if args.potec:
            combined = directory / "potec.tsv"
            combine_tsv(args.potec, combined)
            profiles["PoTeC scanpaths"] = (combined, "fixations")
        cases = text_cases() + extra_cases()
        gz = directory / "upload.csv.gz"
        gz.write_bytes(gzip.compress(ORDINARY))
        cases.append(Case("gzip path", lambda: data.read_table(gz, plan=PROJECT)))
        for label, (path, mode) in profiles.items():
            cases.append(Case(label, functools.partial(benchmark_read, path, mode)))
        comparisons = {}
        for case in cases:
            expected, _ = outcome(case, "production")
            comparisons[case.name] = {}
            for engine in ENGINES[1:]:
                actual, routes = outcome(case, engine)
                comparisons[case.name][engine] = {
                    **compare(expected, actual),
                    "routes": routes,
                }
            print(
                case.name,
                *(f"{e}={r['equal']}" for e, r in comparisons[case.name].items()),
                flush=True,
            )
        results = {
            "environment": environment,
            "comparisons": comparisons,
            "invalid_row_handler": invalid_row_numbers(),
            "timings": {} if args.checks_only else timings(profiles, args.repeats),
        }
    if args.json:
        args.json.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
