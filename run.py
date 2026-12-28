#!/usr/bin/env python3
"""
NemotronChat — Launch Script
Run this to start the server: python run.py
"""

from http.client import HTTPConnection, HTTPException
import re
import sys
import os
import subprocess
import threading

# Ensure backend is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))


def running_instance(host, port):
    """Identify an already-running OpenChat without starting a second listener."""
    connection = HTTPConnection(host, port, timeout=2)
    try:
        connection.request("GET", "/login")
        response = connection.getresponse()
        instance = response.getheader("X-OpenChat-Instance", "")
        if response.status == 200 and re.fullmatch("[0-9a-f]{32}", instance):
            return instance
    except (OSError, HTTPException):
        return None
    finally:
        connection.close()
    return None


def open_chat(base_url, instance):
    from local_session import launch_url
    from side_browser import brave_binary

    try:
        subprocess.Popen([brave_binary(), launch_url(base_url, instance)])
        return
    except OSError:
        pass
    print(f"Open {base_url} and enter the backup pairing code from the server terminal.")


def main():
    try:
        import uvicorn
    except ImportError:
        print("❌ uvicorn not installed. Run:")
        print("   pip install -r backend/requirements.txt")
        sys.exit(1)

    try:
        from diagnostics import inspect_install
        from side_browser import brave_binary
        try:
            os.environ["OPENCHAT_CHROMIUM"] = brave_binary()
        except FileNotFoundError:
            pass
        checks = inspect_install()
    except ImportError as exc:
        sys.exit(f"Missing required dependency ({exc.name}). Run the setup script for your platform.")
    if "--check" in sys.argv:
        import json
        print(json.dumps(checks, indent=2))
        return
    if checks["missing_core"]:
        sys.exit("Missing dependencies: " + ", ".join(checks["missing_core"]) + ". Run the setup script.")
    if not checks.get("docker_daemon") or not checks.get("docker_cli"):
        print("Docker is unavailable. Code execution and Office extraction require a running Docker engine.")
    if not checks.get("chromium"):
        print("Install Chromium with python -m playwright install chromium to enable PDF generation.")

    # Load config
    from config import HOST, PORT, NEMOTRON_API_KEY, CHAT_FRAME_BYTES

    if HOST not in {"127.0.0.1", "localhost", "::1"}:
        sys.exit("OpenChat local sessions require HOST=127.0.0.1, localhost, or ::1.")

    authority = "[::1]" if HOST == "::1" else HOST
    base_url = f"http://{authority}:{PORT}"
    instance = running_instance(HOST, PORT)
    if instance:
        print(f"Opening the existing OpenChat server at {base_url}")
        open_chat(base_url, instance)
        return

    if not NEMOTRON_API_KEY:
        print("NEMOTRON_API_KEY not set!")
        print("   1. Copy backend/.env.example to backend/.env")
        print("   2. Add your NVIDIA API key from https://build.nvidia.com")
        print()

    print(f"""
+==================================================+
|                                                  |
|   NemotronChat -- AI Assistant                   |
|   Powered by NVIDIA Nemotron                     |
|                                                  |
|   URL: {base_url}                      |
|   WebSocket: ws://{authority}:{PORT}/ws/chat          |
|                                                  |
+==================================================+
    """)

    class LocalServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                from local_session import INSTANCE_ID
                from main import app
                import bot_workspace
                # Only this launcher owns this server's shutdown signal.
                app.state.request_exit = self.request_exit
                if bot_workspace.PROFILE.is_file():
                    bot_workspace.stack.start()
                if os.environ.get("OPENCHAT_REGRESSION","1")!="0":
                    from verification.regression import watch
                    threading.Thread(target=watch, name="local-regression", daemon=True).start()
                threading.Thread(target=open_chat, args=(base_url, INSTANCE_ID), daemon=True).start()

        def request_exit(self):
            self.should_exit = True

    server_config = uvicorn.Config(
        "main:app",
        host=HOST,
        port=PORT,
        reload=False,
        log_level="info",
        ws_max_size=CHAT_FRAME_BYTES,
        timeout_graceful_shutdown=15,
        proxy_headers=False,
    )
    try:
        LocalServer(server_config).run()
    finally:
        import bot_workspace
        bot_workspace.stack.close()


if __name__ == "__main__":
    main()
