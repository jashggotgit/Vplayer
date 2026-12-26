"""VPlayer entry point: launches the local browser-based TV show and movie player."""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser
from pathlib import Path

from vplayer.server import VPlayerHTTPServer
from vplayer.storage import MediaStore


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vplayer",
        description="VPlayer: Local browser video player for dragged/linked TV show folders and discrete movies.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port to listen on (default: 8765, auto-tries nearby ports if busy)",
    )
    parser.add_argument(
        "--library",
        action="append",
        default=[],
        metavar="DIR",
        help="Optional local TV/Movie folder path to pre-link on startup (repeatable)",
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        metavar="DIR",
        help="Directory for VPlayer state cache (default: ~/.vplayer)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the browser tab on launch",
    )
    return parser


def start_server(
    host: str = "127.0.0.1",
    port: int | None = None,
    libraries: list[str] | None = None,
    data_dir: str | None = None,
) -> VPlayerHTTPServer:
    project_root = Path(__file__).resolve().parent
    static_dir = project_root / "static"
    if not static_dir.exists():
        raise FileNotFoundError(f"Static UI directory not found: {static_dir}")

    store = MediaStore(data_dir=Path(data_dir) if data_dir else None)
    for lib_path in libraries or []:
        try:
            store.add_linked_root(lib_path)
        except ValueError as exc:
            print(f"[warn] Skipping library path: {exc}", file=sys.stderr)

    ports_to_try = [port] if port is not None else list(range(8765, 8780))
    last_err: OSError | None = None
    for candidate_port in ports_to_try:
        try:
            return VPlayerHTTPServer((host, candidate_port), store=store, static_dir=static_dir)
        except OSError as exc:
            last_err = exc
            continue

    raise OSError(f"Unable to bind VPlayer server on {host}:{ports_to_try[0]} ({last_err})")


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    server = start_server(
        host=args.host,
        port=args.port,
        libraries=args.library,
        data_dir=args.data_dir,
    )
    actual_host, actual_port = server.server_address[:2]
    url = f"http://{actual_host}:{actual_port}/"

    print(f"VPlayer is running at {url}")
    print("Drag and drop TV show folders or movies directly into your browser.")
    print("Press Ctrl+C to stop the server.")

    if not args.no_browser:
        threading.Timer(0.45, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down VPlayer...")
    finally:
        server.server_close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
