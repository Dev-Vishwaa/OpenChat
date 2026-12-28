"""Local regression watcher for checkout builds. No provider, uploads or conversation input."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "verification" / "regression-status.json"


def snapshot(root=ROOT):
    result = {}
    for relative in ("backend","backend/tools","frontend","tests","verification","."):
        folder = root/relative
        if not folder.is_dir() or folder.is_symlink():
            continue
        for file in folder.iterdir():
            if relative=="." and file.name!="run.py":
                continue
            if file.name.startswith(".") or file.suffix not in {".py",".js",".css",".html",".ps1"} or file.is_symlink():
                continue
            try:
                stat = file.stat()
            except FileNotFoundError:
                continue
            result[str(file.relative_to(root))]=(stat.st_mtime_ns,stat.st_size)
    return result


def command(args, folder):
    env = {**os.environ,"TMP":folder,"TEMP":folder,"TMPDIR":folder,
           "PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1","OPENCHAT_REGRESSION":"0",
           "NEMOTRON_API_KEY":"","OPENCHAT_CHECK_SCREENSHOTS":"0",
           "PYTHONPATH":os.pathsep.join(str(ROOT/name) for name in ("tests","backend","verification"))}
    try:
        result=subprocess.run([sys.executable,*args],cwd=ROOT,env=env,capture_output=True,
                              timeout=300,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except (OSError,subprocess.TimeoutExpired):
        return {"status":"could not complete"}
    # No raw tracebacks, prompts, pairing tickets or environment values in the report.
    log=(result.stderr+result.stdout).decode("utf-8","replace")
    count=re.search(r"Ran (\d+) tests?",log)
    skipped=re.search(r"skipped=(\d+)",log)
    failures=re.findall(r"^(?:FAIL|ERROR): (test_[a-zA-Z_0-9]+)",log,re.M)
    return dict(status="passed" if result.returncode==0 and count else "failed",
                ran=int(count[1]) if count else 0,skipped=int(skipped[1]) if skipped else 0,
                failures=failures[:10])


def verify(quick=False):
    with tempfile.TemporaryDirectory(dir=ROOT,prefix=".regression-") as folder:
        args=["-m","unittest"]
        args+=["test_answer_checks","test_decisions","test_workflow"] if quick else ["discover","-s","tests"]
        result={"backend":command(args,folder)}
        if not quick:
            brave=Path(os.environ.get("OPENCHAT_CHROMIUM",""))
            if brave.is_file() and brave.name.lower() in {"brave.exe","brave","brave-browser"}:
                result["browser"]=command(["verification/browser_rendering.py"],folder)
            else:
                result["browser"]={"status":"skipped, set OPENCHAT_CHROMIUM to Brave"}
        return result


def record(result):
    data={"updated":time.time(),**result}
    with tempfile.NamedTemporaryFile("w",dir=REPORT.parent,delete=False) as stream:
        json.dump(data,stream,indent=2)
    os.replace(stream.name,REPORT)


def watch(scan=snapshot, run=verify, save=record, pause=time.sleep):
    last=scan()
    pending=None
    while True:
        pause(3)
        try:
            current=scan()
            if current==last:
                pending=None
            elif current!=pending:
                pending=current
            else:
                # Changes made during a run are picked up on the next scan.
                save({"status":"running"})
                results=run()
                save(results)
                last,pending=current,None
        except OSError:
            pause(5)


if __name__=="__main__":
    if "--watch" in sys.argv:
        watch()
    else:
        result=verify("--quick" in sys.argv)
        if "--quick" not in sys.argv:
            record(result)
        print(json.dumps(result))
        if not all(row["status"]=="passed" for row in result.values()):
            raise SystemExit(1)
