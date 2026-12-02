import argparse
import json
import sys
from .core import Orchestrator, write_json


def main():
    # Windows redirected stdout may otherwise use a legacy code page.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="MolSearch: unified source orchestrator")
    parser.add_argument("--data", help="Directory with Манифест.json")
    parser.add_argument("--state", help="Cache, raw evidence and run history directory")
    parser.add_argument("--timeout", type=float, default=25)
    parser.add_argument("--ttl", type=float, default=3600, help="Cache TTL seconds; 0 disables reads")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sources", help="List access capabilities")
    importer = sub.add_parser("import-report", help="Import a saved orchestrator report into the radar")
    importer.add_argument("file")
    browser_importer = sub.add_parser("import-browser", help="Import captured official-registry browser HTML")
    browser_importer.add_argument("source_id", choices=["cde-trials", "chictr"])
    browser_importer.add_argument("file")
    browser_importer.add_argument("--query", required=True)
    browser_importer.add_argument("--url", required=True)
    for command in ("search", "snapshot", "replay", "plan"):
        p = sub.add_parser(command)
        if command in ("search", "plan"):
            p.add_argument("query")
        p.add_argument("--sources", nargs="+", help="Source IDs; all to select the full catalog")
        p.add_argument("--out", help="JSON report path")
        if command == "search":
            p.add_argument("--since", help="Start date YYYY-MM-DD (requires --until)")
            p.add_argument("--until", help="End date YYYY-MM-DD (requires --since)")
            p.add_argument("--limit", type=int, default=20, help="Records per page per source (1..100)")
            p.add_argument("--pages", type=int, default=1, help="Maximum pages per source (1..100)")
    args = parser.parse_args()
    if args.timeout <= 0 or args.ttl < 0:
        parser.error("timeout must be positive; ttl must be nonnegative")
    try:
        engine = Orchestrator(data=args.data, state=args.state, timeout=args.timeout, ttl=args.ttl)
        if args.command == "sources":
            result = engine.catalog()
        elif args.command == "import-report":
            from pathlib import Path
            from .radar import Radar
            radar = Radar(engine)
            radar.bootstrap()
            result = radar.ingest(json.loads(Path(args.file).read_text("utf-8-sig")))
        elif args.command == "import-browser":
            from pathlib import Path
            from .radar import Radar
            radar = Radar(engine)
            radar.bootstrap()
            result = radar.import_browser_html(args.source_id, args.query, args.url, Path(args.file).read_text("utf-8-sig"))
        else:
            ids = args.sources
            if ids == ["all"]:
                ids = list(engine.sources)
            result = engine.run(args.command, ids=ids, query=getattr(args, "query", None),
                                limit=getattr(args, "limit", 20), pages=getattr(args, "pages", 1),
                                since=getattr(args, "since", None), until=getattr(args, "until", None))
            if args.out:
                write_json(args.out, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        failed = {"error", "blocked", "schema_changed", "rate_limited"}
        return 2 if isinstance(result, dict) and any(result.get("summary", {}).get(s) for s in failed) else 0
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
