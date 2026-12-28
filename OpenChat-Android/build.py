"""Build a locally signed standalone OpenChat app with the pinned Android SDK and a JDK."""
from pathlib import Path
import hashlib
import os
import re
import secrets
import shutil
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = HERE / ".build" / "release"
BT = HERE / ".tools/build-tools/android-16"
FRAMEWORK = HERE / ".tools/platform/android-36/android.jar"
OUT = HERE / "OpenChat-Standalone.apk"
KEYS = HERE / ".signing"


def sync_shared_assets():
    """Copy shared mascot sprites and logo from frontend/ so they are not duplicated in git."""
    src_mascots = ROOT / "frontend" / "mascots"
    dst_mascots = HERE / "assets" / "mascots"
    dst_mascots.mkdir(parents=True, exist_ok=True)
    for path in src_mascots.iterdir():
        if path.name.endswith(("-60.png", "-still.png", ".css")):
            shutil.copyfile(path, dst_mascots / path.name)
    logo = ROOT / "frontend" / "logo.jpg"
    if logo.is_file():
        shutil.copyfile(logo, HERE / "assets" / "logo.jpg")


def build(test=False):
    if not test:
        sync_shared_assets()
    BUILD = HERE / ".build" / ("instrumentation" if test else "release")
    project = HERE / "tests" if test else HERE
    package = "app/openchat/tests" if test else "app/openchat/mobile"
    src = project if test else project/"src"
    classpath = [FRAMEWORK,HERE/".tools/jsoup.jar"]
    if test:
        classpath.append(max((HERE/".build/release").glob("classes-*"),key=lambda p:p.stat().st_mtime))
    BUILD.mkdir(parents=True, exist_ok=True)
    KEYS.mkdir(mode=0o700, exist_ok=True)
    env = dict(os.environ, TEMP=str(BUILD), TMP=str(BUILD), ANDROID_USER_HOME=str(BUILD))
    def call(*args, capture=False):
        return subprocess.run(list(map(str, args)), env=env, cwd=BUILD,
                              check=True, stdout=subprocess.PIPE if capture else None,
                              text=True, encoding="utf-8", errors="replace").stdout

    props = subprocess.run(["java", "-XshowSettings:properties", "-version"], cwd=BUILD,
                           capture_output=True, text=True, check=True, env=env).stderr
    jdk = Path(re.search(r"java.home = (.+)", props)[1].strip()) / "bin"
    java = [jdk / "java.exe", "-Djava.io.tmpdir=" + str(BUILD), "-Duser.home=" + str(BUILD)]
    aapt = BT / "aapt2.exe"
    signer = [*java, "-jar", BT / "lib/apksigner.jar"]
    call(aapt, "compile", "--dir", HERE / "res", "-o", "resources.zip")
    call(aapt, "link", "-I", FRAMEWORK, "--manifest", project / "AndroidManifest.xml",
         "-A", project / "assets", "--java", ".", "-o", "resources.apk", "resources.zip")
    classes = BUILD / ("classes-" + secrets.token_hex(4))
    classes.mkdir()
    call(jdk / "javac.exe", "-encoding", "UTF-8", "--release", "8",
         "-classpath", os.pathsep.join(map(str, classpath)), "-d", classes, *sorted(src.glob("*.java")),
         BUILD / package / "R.java")
    call(*java, "-Xmx1300m", "-cp", BT / "lib/d8.jar", "com.android.tools.r8.D8", "--release",
         "--min-api", "28", "--lib", FRAMEWORK, "--output", "classes.zip",
         *([] if test else [HERE/".tools/jsoup.jar"]), *sorted(classes.rglob("*.class")))
    with zipfile.ZipFile(BUILD / "resources.apk") as res, \
            zipfile.ZipFile(BUILD / "classes.zip") as dex, zipfile.ZipFile(BUILD / "unsigned.apk","w") as out:
        for f in res.infolist():
            out.writestr(f, res.read(f))
        out.writestr("classes.dex", dex.read("classes.dex"), compress_type=zipfile.ZIP_DEFLATED)
    call(BT / "zipalign.exe", "-f", "4", "unsigned.apk", "aligned.apk")
    store = KEYS / "openchat.p12"
    password = KEYS / "local-password"
    if not password.exists() and not store.exists():
        with password.open("x", encoding="ascii") as handle:
            handle.write(secrets.token_urlsafe(36))
    env["OC_SIGN_PASSWORD"] = password.read_text(encoding="ascii").strip()
    if not store.exists():
        call(jdk / "keytool.exe", "-genkeypair", "-keystore", store,
             "-storepass:env", "OC_SIGN_PASSWORD", "-storetype", "PKCS12",
             "-alias", "openchat", "-keyalg", "RSA", "-keysize", "3072",
             "-validity", "10000", "-dname", "CN=OpenChat Local")
    call(*signer, "sign", "--ks", store, "--ks-pass", "env:OC_SIGN_PASSWORD",
         "--v4-signing-enabled", "false", "--out", "verified.apk", "aligned.apk")
    call(*signer, "verify", "--verbose", "verified.apk")
    call(BT / "zipalign.exe", "-c", "4", "verified.apk")
    if test:
        os.replace(BUILD/"verified.apk",BUILD/"checks.apk")
        return
    info=call(aapt,"dump","badging","verified.apk",capture=True)
    required = ["package: name='app.openchat.mobile'", "minSdkVersion:'28'", "targetSdkVersion:'36'",
                "launchable-activity: name='app.openchat.mobile.MainActivity'"]
    for field in required:
        if field not in info:
            print(info[:1100])
            raise RuntimeError("Missing Android metadata " + field)
    perms = re.findall(r"uses-permission: name='([^']+)'",info)
    if perms != ["android.permission.INTERNET"]:
        raise RuntimeError("Unexpected permissions")
    with zipfile.ZipFile(BUILD/"verified.apk") as apk:
        assert apk.testzip() is None and apk.read("classes.dex").startswith(b"dex\n")
        for name in apk.namelist():
            if name.startswith("assets/") and any(mark in apk.read(name) for mark in (b"nvapi-", b"AIzaSy", b"127.0.0.1:8000",b"127.0.0.1:5187")): raise RuntimeError("Unexpected private setting or desktop address in "+name)
            if not name.startswith(("res/", "assets/", "META-INF/")) and name not in {"classes.dex","AndroidManifest.xml","resources.arsc"}:
                raise RuntimeError("Unexpected file in package")
    os.replace(BUILD / "verified.apk", OUT)
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    (HERE/"OpenChat-Standalone.apk.sha256").write_text(digest+"  OpenChat-Standalone.apk\n", encoding="ascii")
    print(OUT.name, OUT.stat().st_size, digest)
    print("Android 9+, target API 36, launcher verified, Internet permission only.")


if __name__ == "__main__":
    import sys
    build("--tests" in sys.argv)
