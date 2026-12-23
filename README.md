# sift

Built with Claude Code under Martin Muskov's direction.

**sift is a command line tool that filters, sorts and summarises CSV and JSONL files, in pure Python with no dependencies. Filtering streams row by row.**

[![CI](https://github.com/martin-k-m/sift/actions/workflows/ci.yml/badge.svg)](https://github.com/martin-k-m/sift/actions/workflows/ci.yml)

![Terminal session: a filtered and sorted query, a grouped average, a regex match written as JSONL, and a clear error for a misspelled column](docs/img/query.png)

*Real output from sift installed from this repository.*

## Quick start

You need Python 3.9 or newer. sift is not on PyPI yet, so install it from the repository:

```bash
pip install git+https://github.com/martin-k-m/sift
```

The distribution will be `sift-query` when it is published, because `sift` is taken. The command, the import and the repository stay `sift`.

```bash
sift sales.csv --where "price > 100" --select name,price --sort price --desc
sift sales.csv --agg "avg(price)" --agg "count()" --group-by category,region
sift latency.csv --agg "p95(ms)" --agg "median(ms)" --group-by endpoint
sift events.jsonl --where 'level == error' --limit 20 --to json
cat sales.csv | sift --where "name ~ ^A" --select name
```

## The clauses

There are five, and there is nothing else to discover.

| Clause | Does |
| --- | --- |
| `--where` | Keep rows matching a comparison. Repeat for AND |
| `--select` | Keep and order columns |
| `--sort`, `--desc` | Order by a column |
| `--limit` | Stop after N rows. With `--sort`, keep the top N without holding the file |
| `--agg`, `--group-by` | `count()`, `sum`, `min`, `max`, `avg`, `median`, `distinct`, `pN`. Repeat `--agg` for several at once |

Comparisons are `=` `==` `!=` `>` `<` `>=` `<=`, plus `~` for a regular expression match and `!~` for no match.

Why not SQL: SQL over one file needs a parser, a planner and a type system to deserve the name. A partial dialect surprises you, because you type a `JOIN` or a window function and it fails somewhere unhelpful.

## How it works

```mermaid
flowchart LR
    IN["read CSV, JSONL or JSON<br/>io.py"] --> W["--where"]
    W --> Q{"--agg?"}
    Q -->|yes| AG["keep every matching row,<br/>then group and reduce"]
    Q -->|no| SEL["--select"]
    SEL --> S{"--sort?"}
    S -->|no| LIM["--limit stops reading"]
    S -->|"with --limit N"| HEAP["hold the best N rows"]
    S -->|"without --limit"| ALL["hold every row and sort"]
    AG --> OUT["write CSV, JSONL or JSON<br/>io.py"]
    LIM --> OUT
    HEAP --> OUT
    ALL --> OUT
```

The query engine is [`sift/query.py`](sift/query.py), the aggregates are in [`sift/aggregate.py`](sift/aggregate.py), and reading and writing are in [`sift/io.py`](sift/io.py).

## What streams and what does not

With `--where`, `--select` and `--limit`, a row is read, tested, projected and written before the next is read. A file larger than memory costs the same as a small one, and `sift big.csv --limit 10` stops reading after ten rows.

These cannot stream, so memory grows with the input:

- `--sort`, because the last row read can be the first row out. With `--limit N` it keeps only N rows.
- `--agg`, with or without `--group-by`, which keeps every row that passes `--where` until the input ends.
- `--from json` and `--to json`, which read or write the array in one piece. Use JSONL or CSV for large files.

Peak memory, measured with `tracemalloc` by [`benchmarks/bench.py`](benchmarks/bench.py):

| Query | 500,000 rows | 2,000,000 rows |
|---|---:|---:|
| `--where`, `--select`, `--limit 10` | 0.15 MB | 0.15 MB |
| `--sort price --limit 10` | 0.14 MB | 0.14 MB |
| `--sort price` | 237 MB | 949 MB |
| `--agg avg(price) --group-by category` | 192 MB | 768 MB |

The method and run times are in [benchmarks/RESULTS.md](benchmarks/RESULTS.md).

## Types, percentiles and formats

**CSV has no types,** so a naive tool compares `"9" > "100"` as text and returns the wrong rows. sift reads a field as a number when it plainly is one. Two exceptions are deliberate:

- **Leading zeros stay text.** `007` is far more often an identifier than the number seven.
- **Mixed columns filter instead of failing.** `> 6` against `abc` is false, not an error.

Aggregates skip blanks and values that are not numbers, so `avg(price)` over a column with one empty cell is the average of the rest.

**Percentiles.** `pN(col)` takes any percentile, such as `p95`, `p99` or `p1`, and `median` is `p50`. There are at least nine definitions of a percentile and they disagree on small inputs. sift uses linear interpolation between ranks, the default in numpy and pandas and the method of Excel's `PERCENTILE`.

**Formats.** Input is chosen by the file extension, or by `--from`. Output is `--to`, CSV by default. Both support `csv`, `jsonl` and `json`, so sift also converts:

```bash
sift data.csv --to jsonl > data.jsonl
```

Input is read as UTF-8, and the byte order mark that Excel writes is accepted. For other encodings use `--encoding cp1252` or `--encoding latin-1`. The error message says so when it happens. Piping into `head` closes the pipe early, and sift exits quietly.

**Exit codes.** `0` success, `1` an input or file problem, `2` a query that could not be understood.

## How it was tested

| What | Result |
|---|---|
| Full suite | 73 tests pass |
| Comparison with SQLite (`tests/test_differential.py`) | 200 seeded random queries, the same rows from both |
| Memory | Tests assert the gap between a full sort and `--sort` with `--limit` |
| Platforms | CI runs the tests on Linux and Windows, on Python 3.9 and 3.15, and lints with `ruff` |

The count was run on Linux with Python 3.13 at commit `b462fa2`. The SQLite comparison covers filtering, column selection and one grouped aggregate (`count`, `sum`, `avg`, `min`, `max`). It does not generate sorts or limits.

```bash
pip install --group dev
python -m pytest
```

## Limits

- One file at a time. There are no joins.
- `--where` clauses are joined with AND. There is no OR.
- `--sort` takes one column, and it must be one that `--select` keeps.
- With `--agg`, the `--select`, `--sort`, `--desc` and `--limit` options are ignored without a warning.
- A regular expression that contains `=`, `<` or `>` is read as a comparison and fails.
- A value with a leading zero, such as `05`, is text, so `sum` and `avg` skip it.
- An empty result writes nothing, not even a CSV header.
- Values read from CSV are written to JSON as strings.

## Related

Four small tools that each do one thing to a table of data:

- [csvpeek](https://github.com/martin-k-m/csvpeek) profiles a file: column types, null counts, statistics.
- **sift** queries one: filter, sort, aggregate. Filtering streams row by row.
- [drift](https://github.com/martin-k-m/drift) compares two of them, in Rust.
- [quarry](https://github.com/martin-k-m/quarry) is a SQL parser and executor, meant to be read.

## License

[MIT](LICENSE)
