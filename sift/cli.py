"""The command line."""

from __future__ import annotations

import argparse
import contextlib
import errno
import os
import sys

from . import __version__
from . import io as sift_io
from .query import Query, QueryError, parse_aggregate, parse_condition, run

EXAMPLES = """\
examples:
  sift data.csv --where "price > 100" --select name,price --sort price --desc
  sift data.csv --agg "avg(price)" --agg "count()" --group-by category,region
  sift latency.csv --agg "p95(ms)" --agg "median(ms)" --group-by endpoint
  sift events.jsonl --where 'level == error' --limit 20 --to json
  cat data.csv | sift --where "name ~ ^A" --select name

comparisons:
  =  ==  !=  >  <  >=  <=      ~  matches a regex, !~  does not match

aggregates:
  count()  sum  min  max  avg  median  distinct  and  pN  for any percentile
"""


def _row_count(text: str) -> int:
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"must be a whole number, got {text!r}") from None
    if n < 0:
        raise argparse.ArgumentTypeError(f"must be 0 or more, got {n}")
    return n


def _discard_stdout() -> None:
    """Stop the flush at exit from failing a second time on a dead stdout."""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def _is_typed_input() -> bool:
    """Is standard input a person at a keyboard, with nothing piped or redirected?"""
    if not sys.stdin.isatty():
        return False
    if os.name != "nt":
        return True
    # Windows calls NUL a terminal too. Only a real console has a console mode.
    import ctypes
    import msvcrt

    mode = ctypes.c_ulong()
    handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="sift",
        description="Query CSV and JSONL from the terminal. Streaming, no dependencies.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("file", nargs="?", help="input file; omit or use - for stdin")
    p.add_argument("--select", "-s", metavar="COLS", help="comma-separated columns to keep")
    p.add_argument("--where", "-w", action="append", default=[], metavar="COND",
                   help="filter, repeatable; all must hold")
    p.add_argument("--sort", metavar="COL", help="sort by a column")
    p.add_argument("--desc", action="store_true", help="sort descending")
    p.add_argument("--limit", "-n", type=_row_count, metavar="N",
                   help="stop after N rows; with --sort, keep the top N without "
                        "holding the file")
    p.add_argument("--agg", "-a", action="append", default=[], metavar="EXPR",
                   help="count(), sum/min/max/avg/median/distinct(col), pN(col); repeatable")
    p.add_argument("--group-by", "-g", metavar="COLS",
                   help="group the aggregates by one or more comma-separated columns")
    p.add_argument("--from", dest="from_fmt", choices=["csv", "jsonl", "ndjson", "json"],
                   help="input format; inferred from the extension otherwise")
    p.add_argument("--to", dest="to_fmt", choices=["csv", "jsonl", "ndjson", "json"],
                   default="csv", help="output format (default: csv)")
    p.add_argument("--encoding", metavar="ENC", default=sift_io.DEFAULT_ENCODING,
                   help="input text encoding (default: %(default)s, which is UTF-8 "
                        "with an Excel byte order mark tolerated)")
    p.add_argument("--version", action="version", version=f"sift {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        q = Query(
            select=[c.strip() for c in args.select.split(",")] if args.select else None,
            where=[parse_condition(w) for w in args.where],
            sort_by=args.sort,
            descending=args.desc,
            limit=args.limit,
            aggregates=[parse_aggregate(a) for a in args.agg],
            group_by=[c.strip() for c in args.group_by.split(",")] if args.group_by else [],
        )
    except QueryError as e:
        print(f"sift: {e}", file=sys.stderr)
        return 2

    if args.group_by and not args.agg:
        print("sift: --group-by needs --agg, otherwise there is nothing to group",
              file=sys.stderr)
        return 2

    if args.agg:
        given = {"--select": args.select, "--sort": args.sort, "--desc": args.desc,
                 "--limit": args.limit is not None}
        unused = [flag for flag, value in given.items() if value]
        if unused:
            print(f"sift: {', '.join(unused)} cannot be used with --agg", file=sys.stderr)
            return 2
    elif q.select and q.sort_by and q.sort_by not in q.select:
        print(f"sift: --sort column {q.sort_by!r} must also be in --select", file=sys.stderr)
        return 2

    if args.file is None and _is_typed_input():
        # Otherwise sift sits silently waiting for rows to be typed.
        print("sift: no input. Name a file or pipe rows in; see sift --help", file=sys.stderr)
        return 2

    fmt = sift_io.sniff(args.file, args.from_fmt)

    try:
        stream = sift_io.open_input(args.file, args.encoding)
    except LookupError:
        print(f"sift: unknown encoding {args.encoding!r}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"sift: {e.strerror}: {args.file}", file=sys.stderr)
        return 1

    try:
        rows = sift_io.read(stream, fmt)
        sift_io.write(run(rows, q), sys.stdout, args.to_fmt)
        sys.stdout.flush()  # so a write failure is reported here, not at exit
    except QueryError as e:
        print(f"sift: {e}", file=sys.stderr)
        return 2
    except UnicodeDecodeError as e:
        # The stdlib message names a byte and an offset and nothing actionable.
        where = args.file or "stdin"
        print(
            f"sift: {where} is not {e.encoding}: byte 0x{e.object[e.start]:02x} "
            f"at position {e.start}. Try --encoding, for example "
            f"--encoding cp1252 or --encoding latin-1.",
            file=sys.stderr,
        )
        return 1
    except ValueError as e:
        print(f"sift: {e}", file=sys.stderr)
        return 1
    except RecursionError:
        print("sift: the input is nested too deeply to read", file=sys.stderr)
        return 1
    except OSError as e:
        _discard_stdout()
        # `sift big.csv | head` closes the pipe early. That is the pipeline
        # working, not a failure, so exit quietly. Windows says EINVAL.
        if isinstance(e, BrokenPipeError) or (os.name == "nt" and e.errno == errno.EINVAL):
            return 0
        print(f"sift: {e.strerror or e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        if stream is not sys.stdin:
            stream.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
