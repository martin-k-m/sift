# sift

Built with Claude Code under Martin Muskov's direction.

**sift is a command line tool that filters, sorts and summarises CSV and JSONL files, in pure Python with no dependencies. Filtering streams row by row.**

[![CI](https://github.com/martin-k-m/sift/actions/workflows/ci.yml/badge.svg)](https://github.com/martin-k-m/sift/actions/workflows/ci.yml)

![Terminal session: a filtered and sorted query, a grouped average, a regex match written as JSONL, and a clear error for a misspelled column](docs/img/query.png)

*Real output from sift installed from this repository.*

## Quick start

You need Python 3.9 or newer. sift is not on PyPI yet, so install it from the repository:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install git+https://github.com/martin-k-m/sift
```

On Windows, the first two lines are `py -m venv .venv` and `.venv\Scripts\activate`.

The first two lines give sift its own Python environment. Without them, Homebrew Python on a Mac and recent Ubuntu refuse the install with `externally-managed-environment`. On Ubuntu, if the first line fails, run `sudo apt install python3-venv` and try it again.

The distribution will be `sift-query` when it is published, because `sift` is taken. The command, the import and the repository stay `sift`.

To try it, save this as `sales.csv`:

```csv
name,category,region,price
Anvil,tool,north,220
Ball,toy,south,12
Atlas,book,north,45
Drill,tool,south,130
Kite,toy,north,18
Almanac,book,south,110
```

Keep the rows over 100, two columns, highest price first:

```console
$ sift sales.csv --where "price > 100" --select name,price --sort price --desc
name,price
Anvil,220
Drill,130
Almanac,110
```

Count and add up the price in each region:

```console
$ sift sales.csv --agg "count()" --agg "sum(price)" --group-by region
region,count(*),sum(price)
north,3,283
south,3,252
```

Other shapes of query:

```bash
sift latency.csv --agg "p95(ms)" --agg "median(ms)" --group-by endpoint
sift events.jsonl --where 'level == error' --limit 20 --to json
cat sales.csv | sift --where "name ~ ^A" --select name
```

Put quotes around a `--where` value that has spaces or `>` in it, so the shell passes it as one argument. `sift --help` lists every option.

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

- **Leading zeros stay text.** `007` is far more often an identifier than the number seven, and so is `-05`.
- **`nan`, `inf` and `12_34` stay text.** Python would read them as numbers. In a data file they are a name or an identifier.
- **Mixed columns filter instead of failing.** `> 6` against `abc` is false, not an error.

`sum`, `min`, `max`, `avg`, `median` and `pN` skip blanks and values that are not numbers, so `avg(price)` over a column with one empty cell is the average of the rest. `count(col)` counts every row, blank or not, and `distinct` counts a blank as a value. A column that no row has is an error.

**Percentiles.** `pN(col)` takes any percentile, such as `p95`, `p99` or `p1`, and `median` is `p50`. There are at least nine definitions of a percentile and they disagree on small inputs. sift uses linear interpolation between ranks, the default in numpy and pandas and the method of Excel's `PERCENTILE`.

**Formats.** Input is chosen by the file extension, or by `--from`. Output is `--to`, CSV by default. Both support `csv`, `jsonl` and `json`, so sift also converts:

```bash
sift data.csv --to jsonl > data.jsonl
```

Input is read as UTF-8, and the byte order mark that Excel writes is accepted. For other encodings use `--encoding cp1252` or `--encoding latin-1`. The error message says so when it happens. Piping into `head` closes the pipe early, and sift exits quietly.

**JSON values.** `true`, `false`, objects and lists keep their JSON spelling, so `--where 'ok = true'` works and converting to CSV writes `true`, not Python's `True`. A `null`, or a field a short CSV row does not have, is blank.

**Broken input is an error, not a guess.** A quote that is never closed, text after a closing quote, a row with more fields than the header, and a header that repeats a name all stop the run with a message.

**Exit codes.** `0` success, `1` an input or file problem, `2` a query that could not be understood.

## How it was tested

| What | Result |
|---|---|
| Full suite | 115 tests pass |
| Comparison with SQLite (`tests/test_differential.py`) | 200 seeded random queries, the same rows from both |
| Memory | Tests assert the gap between a full sort and `--sort` with `--limit` |
| Platforms | CI runs the tests on Linux and Windows, on Python 3.9 and 3.15, and lints with `ruff` |

The count was run on Linux with Python 3.13 on 27 December 2026. One test needs `/dev/full` and is skipped without it. The SQLite comparison covers filtering, column selection and one grouped aggregate (`count`, `sum`, `avg`, `min`, `max`). It does not generate sorts or limits.

From a clone, inside an environment like the one above. `--group` needs pip 25.1 or newer:

```bash
python -m pip install --upgrade pip
python -m pip install --group dev
python -m pytest
```

## Limits

- One file at a time. There are no joins.
- `--where` clauses are joined with AND. There is no OR.
- `--sort` takes one column, and it must be one that `--select` keeps.
- `--agg` cannot be combined with `--select`, `--sort`, `--desc` or `--limit`, so there is no "top three groups".
- With JSONL, a row that lacks a column named in `--where`, `--select`, `--sort` or `--group-by` stops the run with an error.
- CSV output takes its columns from the first row. A later JSONL row with a new key is an error.
- A column name with spaces around it in the header cannot be named in a query.
- A value with a leading zero, such as `05`, is text, so `sum` and `avg` skip it.
- An empty result writes nothing, not even a CSV header.
- Values read from CSV are written to JSON as strings.
- A stray quote at the start of a CSV field can be closed by a later quote. If a comma or a line end follows that later quote, the file is valid CSV and the lines between are read as one field, with no error.

## Related

Four small tools that each do one thing to a table of data:

- [csvpeek](https://github.com/martin-k-m/csvpeek) profiles a file: column types, null counts, statistics.
- **sift** queries one: filter, sort, aggregate. Filtering streams row by row.
- [drift](https://github.com/martin-k-m/drift) compares two of them, in Rust.
- [quarry](https://github.com/martin-k-m/quarry) is a SQL parser and executor, meant to be read.

## License

[MIT](LICENSE)
