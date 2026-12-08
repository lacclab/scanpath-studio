# CSV reader comparison

Keep pandas for general CSV imports. PyArrow accelerated narrow projections on both corpora. The guarded Arrow prototype still accepted an unterminated quoted field and rounded a mapped trial-group identifier. It also took longer than pandas on the wide mapped OneStop report. A future Arrow experiment is worth targeting at a source with a fixed, validated schema.

## Reproduce

From the checkout on macOS or Linux, run `uv run python -m benchmarks.csv_reader_benchmark --json csv-results.json`. Add `--potec /path/to/PoTeC/eyetracking_data/scanpaths` to include the optional corpus, or use `--checks-only` for the compatibility matrix. The JSON records input hashes, exact differences, diagnostics, fallback counts and individual measurements.

Each engine received the same bytes through the current import dispatch. **Direct Arrow** used `pyarrow.csv.read_csv` with the detected separator, selected columns, quoted newlines and pandas’ ordinary null spellings. **Guarded Arrow** also preserved file column order, forced IDs and literal words to strings, restored column-specific nulls, and retried rejected row shapes and encodings with the production reader. ZIP members, text and one-way streams, BOM/binary inputs and limited previews stayed on pandas in the guarded run. The benchmark only substitutes the decoder inside its own process.

## Measurements

Median elapsed milliseconds / peak resident MiB from three fresh processes per cell, rotating engine order. Timings start after common imports and include local file I/O on a warm filesystem cache, sniffing, header/plan construction where requested, decompression, and conversion to the returned pandas DataFrame. File generation, normalization and rendering are outside the timer. RSS is the process high-water mark, including imports. Machine and library versions were arm64 macOS 27.2.1, Python 3.12.12, pandas 3.1.2 and PyArrow 26.0.1 with 10 Arrow CPU threads.

| Input and selected columns | Rows returned | pandas | Direct Arrow | Guarded Arrow |
| --- | ---: | ---: | ---: | ---: |
| Bundled OneStop words, 61 | 4,004 | 28 / 177 | 21 / 180 | 37 / 180 |
| Bundled OneStop fixations, 28 | 3,020 | 12 / 173 | 15 / 173 | 17 / 175 |
| Repeated words, 61 | 96,096 | 202 / 354 | 72 / 340 | 231 / 356 |
| Repeated words, 3 | 96,096 | 86 / 289 | 44 / 248 | 46 / 246 |
| Repeated words, all 63 | 96,096 | 117 / 346 | 55 / 338 | 81 / 338 |
| Repeated words ZIP, 61 | 96,096 | 275 / 370 | 120 / 365 | 279 / 381 |
| PoTeC TSV, 5 | 404,420 | 160 / 390 | 54 / 294 | 58 / 296 |
| Repeated words with late extra field, 61 | 96,096 | 2,029 / 403 | 56 / 310 (refused) | 2,125 / 538 |

After a late extra field, the retry peaked at 538 MiB compared with 403 MiB for pandas; the direct Arrow time in that row is time to refusal.

The 40.9 MiB OneStop input repeats the bundled words records 24 times under one header. The ZIP compresses those bytes to 5.3 MiB. The late-extra-field case adds one malformed record at the end. The 44.1 MiB PoTeC input joins 900 genuine scanpath TSVs under their common header, then exercises the generic mapped importer. Its timing excludes the separate PoTeC loader’s per-file work. The narrow OneStop case reads participant ID, word ID and word text. The mapped OneStop reads include the caller-requested article title.

## Compatibility

- On the real mapped inputs, direct Arrow read EyeLink’s `.` numeric sentinel as text and made the PoTeC reader ID an integer. In the synthetic fixtures it also converted `001` to a number. The guarded adapter reproduced the returned frames exactly on all timed successful reads, including file order, dtypes and import notes.
- With a blank line and a multiline field before an overlong row, the projected importer retained the short row, padded its missing field and reported the extra field on physical line 5. A whole-table plan refused the file with that line in the message. Arrow’s skipping callback discarded both rows. With threads it supplied no row numbers. With one thread it supplied 3 and 4 for physical lines 5 and 6.
- A fixation report with participant `alice`, trial `one`, coordinates, blank durations and a caller-selected `trial_group` exposed two differences on the mapped path. Pandas kept the group values `"12345678901234567890"` and `""`. Both Arrow paths converted them to the rounded float `1.2345678901234567e+19` and a missing value. Entirely blank `fixation_duration` was `float64` in pandas and `object` after Arrow conversion. Treating IDs as strings covered the mapped participant and trial fields but left the researcher’s grouping field exposed.
- Four other guarded reads differed. A final unclosed quote after 35,000 valid rows was accepted. Duplicate and empty header names were retained where pandas supplies `label.1` and `Unnamed: 1`. ISO dates became Python dates in an unplanned read. A projected file with a leading empty line was accepted where production reports missing requested columns. The decimal and Boolean values in the date fixture agreed.
- The matrix also covers quoted separators and CRLF, hand-selected fields, verbatim words, zero-padded and mixed IDs, short rows, R row labels, trailing separators, multi-file archive labels, empty/header-only/binary files, CSV/TSV/TXT/Excel-named text, UTF-8/16/32 BOMs, cp1252 and Latin-1. The guarded route retained the production gzip refusal. ZIP member size, archive total, compression ratio and actual delivered bytes were checked with small budgets. Bounded row/byte previews and the chunk filter use the original reader. The normal full read has no general row cap.
- Across the 60 comparisons, direct Arrow matched 12 and the guarded prototype matched 55, counting equivalent errors and delegated reads. All 203 existing focused reader, upload, ZIP, sampling and column-pruning tests passed under both production and the guarded adapter. The extra fixtures exposed the five cases above.

To repeat the 203 existing tests in a fresh process for each engine, run this from the checkout. The guarded pass patches the same decoder as the benchmark.

```sh
for engine in production guarded; do
  uv run --extra test python - "$engine" <<'PY' || exit 1
import sys
import pytest
from benchmarks.csv_reader_benchmark import reader

modules = [
    "tests/test_read_plan_robustness.py",
    "tests/test_column_pruning.py",
    "tests/test_mixed_zip.py",
    "tests/test_upload_messages.py",
    "tests/test_raw_gaze_filters.py",
    "tests/test_trial_identity_sampling.py",
    "tests/test_upload_read_plan.py",
]
with reader(sys.argv[1]):
    result = pytest.main(["-p", "no:cacheprovider", "-q", *modules])
raise SystemExit(result)
PY
done
```
