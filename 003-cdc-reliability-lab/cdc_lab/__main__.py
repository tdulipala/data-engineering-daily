import argparse
import json
from pathlib import Path

from .pipeline import connect, ingest, report
from .sample import sample_lines


def main() -> None:
    parser = argparse.ArgumentParser(description="Synthetic CDC reliability laboratory")
    parser.add_argument("command", choices=("demo", "ingest", "report", "generate"))
    parser.add_argument("--db", default="work/lab.sqlite", help="local SQLite file")
    parser.add_argument("--input", type=Path, help="UTF-8 JSONL file for ingest")
    parser.add_argument("--output", type=Path, default=Path("work/events.jsonl"))
    parser.add_argument("--fail-after", type=int, help="simulate failure and rollback")
    args = parser.parse_args()
    if args.command == "generate":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text("\n".join(sample_lines()) + "\n", encoding="utf-8")
        print(f"Generated 13 synthetic input records: {args.output}")
        return
    if args.command == "ingest" and args.input is None:
        parser.error("ingest requires --input")
    if args.fail_after is not None and args.fail_after < 1:
        parser.error("--fail-after must be positive")
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    db = connect(args.db)
    try:
        if args.command == "demo":
            print(json.dumps({"batch": ingest(db, sample_lines(), "synthetic-demo", args.fail_after)}, indent=2))
        elif args.command == "ingest":
            with args.input.open(encoding="utf-8") as records:
                print(json.dumps({"batch": ingest(db, records, str(args.input), args.fail_after)}, indent=2))
        print(json.dumps(report(db), indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
