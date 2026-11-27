"""Bind the test API once. Keep its socket while Next chooses the browser origin."""
import asyncio
from contextlib import ExitStack
import os
import socket
import subprocess
import sys

import uvicorn


def main():
    api_port, web_port_override = map(int, sys.argv[1:3])
    challenge = sys.argv[3].encode("ascii")

    with ExitStack() as resources:
        sock = resources.enter_context(socket.socket())
        sock.bind(("127.0.0.1", api_port))
        if not api_port and sock.getsockname()[1] == web_port_override:
            other = resources.enter_context(socket.socket())
            other.bind(("127.0.0.1", 0))
            sock.close()
            sock = other
        print(f"Bound API {sock.getsockname()[1]}", flush=True)
        web_port = int(input())
        os.environ["CLOUDFORGE_ALLOWED_ORIGINS"] = f"http://127.0.0.1:{web_port}"
        subprocess.run([sys.executable, "-B", "-m", "cloudforge", "init-db"], check=True)
        from cloudforge.main import app

        async def test_app(scope, receive, send):
            if scope["type"] == "http" and scope["path"] == "/v1/__e2e_ready":
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": challenge})
            else:
                await app(scope, receive, send)

        server = uvicorn.Server(uvicorn.Config(test_app))
        asyncio.run(server.serve(sockets=[sock]))


if __name__ == "__main__":
    main()
