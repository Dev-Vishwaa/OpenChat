"""Connect exactly one authorized Android device to this PC over USB."""
from pathlib import Path
import hashlib
import os
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import run
import local_session

ADB = HERE / ".tools/adb/platform-tools/adb.exe"
APK = ROOT / "OpenChat.apk"
PORTS = (8000, 5187)
APP = "app.openchat.companion/.MainActivity"


def adb(*args, script=None, timeout=30):
    profile = HERE / ".adb"
    profile.mkdir(mode=0o700, exist_ok=True)
    env = {k:v for k,v in os.environ.items() if k.upper() in
           {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "SYSTEMDRIVE"}}
    for key in ("USERPROFILE", "HOME", "ANDROID_SDK_HOME", "TMP", "TEMP"):
        env[key] = str(profile)
    env["ANDROID_USER_HOME"] = str(profile / ".android")
    # Preserve LF on Windows so the Android shell never appends CR to a ticket.
    result = subprocess.run([str(ADB), "-P", "5047", *args], env=env, cwd=HERE,
                            input=script.encode("ascii") if script else None,
                            timeout=timeout, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError("Android USB command failed. Unlock the device and check USB authorization.")
    return result.stdout.decode("utf8", "replace")


def select_device(devices):
    rows = [line.split() for line in devices.splitlines() if "\t" in line]
    if len(rows) != 1 or len(rows[0]) < 2:
        raise RuntimeError("Connect exactly one phone by USB or start one local Android emulator.")
    device, status = rows[0][:2]
    if status != "device":
        raise RuntimeError("Allow USB debugging on your phone for this PC, then run this file again.")
    if ":" in device or "_adb-tls-" in device:
        raise RuntimeError("Use a direct USB connection or a local Android emulator.")
    return device


def ready_server():
    def instance():
        return run.running_instance("127.0.0.1", PORTS[0])
    if not instance():
        print("Starting OpenChat on the PC…")
        subprocess.Popen([sys.executable, "-B", "run.py"], cwd=ROOT,
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    for _ in range(120):
        current = instance()
        if current and not local_session._launch_path().exists():
            return current
        time.sleep(.75)
    raise RuntimeError("OpenChat did not finish starting. Check start.bat, then reconnect.")


def connect(disconnect=False):
    if not ADB.is_file():
        raise RuntimeError("Android platform tools missing. See android/README.md.")
    device = select_device(adb("devices"))
    def phone(*args, **kwargs):
        return adb("-s", device, *args, **kwargs)
    active = {row[-2]:row[-1] for line in phone("reverse", "--list").splitlines()
              if len(row:=line.split()) >= 2 and row[-2].startswith("tcp:")}
    ports = ["tcp:" + str(p) for p in PORTS]
    if disconnect:
        for port in ports:
            if active.get(port) == port:
                phone("reverse", "--remove", port)
        adb("kill-server")
        print("OpenChat USB connection closed.")
        return
    if any(port in active and active[port] != port for port in ports):
        raise RuntimeError("A required phone port belongs to a different service. No changes made.")
    if not APK.is_file() or hashlib.sha256(APK.read_bytes()).hexdigest() != (
            HERE / "OpenChat.apk.sha256").read_text("ascii").split()[0]:
        raise RuntimeError("The APK is missing or does not match its build checksum.")
    if "package:" not in phone("shell", "pm", "path", "com.brave.browser"):
        raise RuntimeError("Install Brave Browser on Android before connecting.")
    print("Installing or updating OpenChat without removing existing app data…")
    if "Success" not in phone("install", "-r", str(APK), timeout=120):
        raise RuntimeError("Android did not install the APK. Confirm installation on your device.")
    instance = ready_server()
    new = []
    try:
        for port in ports:
            if port not in active:
                phone("reverse", "--no-rebind", port, port)
                new.append(port)
        # Use the same single-use launcher flow as the desktop. Only the digest
        # is stored on the PC. Keep the ticket off the host command line.
        ticket = local_session.launch_url("http://127.0.0.1:8000", instance).split("#launch=")[1]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", ticket):
            raise RuntimeError("Unexpected launcher ticket.")
        result = phone("shell", "-T", "sh", script="am start -W -n "+APP+" --es launch "+ticket+"\n")
        if "Status: ok" not in result:
            raise RuntimeError("Android did not start the app. Run this helper again.")
    except Exception:
        for port in new:
            phone("reverse", "--remove", port)
        raise
    print("OpenChat launched. Keep this PC running and the USB cable connected.")
    print("To reconnect, run OpenChat Android.bat again.")


if __name__ == "__main__":
    try:
        connect("--disconnect" in sys.argv)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc) if isinstance(exc, RuntimeError) else "Could not complete the Android connection.")
        raise SystemExit(1) from None
