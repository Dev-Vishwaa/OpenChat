"""Build a locally signed Android companion with the pinned Android SDK and a JDK."""
from pathlib import Path
import hashlib
import os
import re
import secrets
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
BUILD = HERE / ".build" / "release"
BT = HERE / ".tools/build-tools/android-16"
FRAMEWORK = HERE / ".tools/platform/android-36/android.jar"
OUT = HERE.parent / "OpenChat.apk"
KEYS = HERE / ".release-key"


def build():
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
    call(aapt, "link", "-I", FRAMEWORK, "--manifest", HERE / "AndroidManifest.xml",
         "--java", ".", "-o", "resources.apk", "resources.zip")
    classes = BUILD / ("classes-" + secrets.token_hex(4))
    classes.mkdir()
    call(jdk / "javac.exe", "-encoding", "UTF-8", "--release", "8",
         "-classpath", FRAMEWORK, "-d", classes, HERE / "src/MainActivity.java",
         BUILD / "app/openchat/companion/R.java")
    call(*java, "-cp", BT / "lib/d8.jar", "com.android.tools.r8.D8", "--release",
         "--min-api", "26", "--lib", FRAMEWORK, "--output", "classes.zip",
         *sorted(classes.rglob("*.class")))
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
    info=call(aapt,"dump","badging","verified.apk",capture=True)
    required = ["package: name='app.openchat.companion'", "minSdkVersion:'26'", "targetSdkVersion:'36'",
                "launchable-activity: name='app.openchat.companion.MainActivity'"]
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
            if not name.startswith(("res/", "META-INF/")) and name not in {"classes.dex","AndroidManifest.xml","resources.arsc"}:
                raise RuntimeError("Unexpected file in package")
    os.replace(BUILD / "verified.apk", OUT)
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    (HERE/"OpenChat.apk.sha256").write_text(digest+"  OpenChat.apk\n", encoding="ascii")
    print(OUT.name, OUT.stat().st_size, digest)
    print("Android 8+, target API 36, launcher verified, Internet permission only.")


if __name__ == "__main__":
    build()
