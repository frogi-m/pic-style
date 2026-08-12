from __future__ import annotations

import argparse

from fakeredis import TcpFakeServer, _tcp_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a development-only Redis protocol server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=19000)
    args = parser.parse_args()
    # fakeredis currently starts TCP connections with a RESP3 writer. Celery/Kombu uses
    # Redis' RESP2 default, so keep this development server protocol-compatible.
    setattr(_tcp_server, "Resp3Writer", _tcp_server.Resp2Writer)  # noqa: B010
    server = TcpFakeServer((args.host, args.port))
    try:
        print(f"Development Redis protocol server listening on {args.host}:{args.port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
