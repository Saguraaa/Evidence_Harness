import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    (root / ".local").mkdir(exist_ok=True)
    with socket.socket() as a, socket.socket() as b:
        a.bind(("127.0.0.1", 0))
        b.bind(("127.0.0.1", 0))
        mp, ap = a.getsockname()[1], b.getsockname()[1]
    mcp, agent = f"http://127.0.0.1:{mp}", f"http://127.0.0.1:{ap}"
    with tempfile.TemporaryDirectory(dir=root / ".local", prefix="er-mcp-6-0-") as scratch:
        env = dict(
            os.environ,
            ER_AGENT_MODE="mock",
            ER_MCP_STORE_URL="sqlite://",
            HARNESS_MODE="fake",
            HARNESS_DATA_DIR=str(Path(scratch) / "harness"),
            ER_MCP_API_KEY="dev-key",
            FAKE_MCP_URL=mcp + "/mcp",
            FAKE_AGENT01_URL=agent + "/v1/chat/completions",
            NO_PROXY="127.0.0.1,localhost",
            PYTHON_DOTENV_DISABLED="1",
            PYTHONUTF8="1",
        )
        services = []
        try:
            for wd, app, port in [
                (root, "er_mcp.protocol.server:app", mp),
                (root, "fakes.fake_agent01:app", ap),
            ]:
                services.append(
                    subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "uvicorn",
                            app,
                            "--host",
                            "127.0.0.1",
                            "--port",
                            str(port),
                        ],
                        cwd=wd,
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                )
            opener = build_opener(ProxyHandler({}))
            for child, url, headers in zip(
                services, [mcp + "/health", agent + "/openapi.json"], [{}, {}]
            ):
                for _ in range(60):
                    if child.poll() is not None:
                        raise RuntimeError("Mock fixture exited before readiness")
                    try:
                        with opener.open(Request(url, headers=headers), timeout=0.5) as response:
                            assert response.status == 200
                        break
                    except HTTPError as exc:
                        raise RuntimeError(f"Mock fixture readiness returned HTTP {exc.code}") from None
                    except (URLError, TimeoutError):
                        time.sleep(0.2)
                else:
                    raise RuntimeError("Mock fixture readiness timeout")
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.e2e_fake",
                    "--mcp",
                    mcp + "/mcp",
                    "--agent",
                    agent + "/v1/chat/completions",
                ],
                cwd=root,
                env=env,
                check=True,
                timeout=130,
            )
        finally:
            for child in services:
                if child.poll() is None:
                    child.terminate()
            for child in services:
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


if __name__ == "__main__":
    main()
