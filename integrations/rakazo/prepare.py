"""One-time configuration for the checkpoint's private, offline Rakazo copy."""
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys

from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
APP = HERE / "runtime"
PRIVATE = HERE.parents[1] / "backend" / "data" / "rakazo"
PROFILE = PRIVATE / "profile.json"


def pin_owner(container):
    """Bind the private installation once. Never choose between multiple users."""
    query = """SELECT u.id FROM "user" u
      WHERE (SELECT count(*) FROM "user") = 1
        AND EXISTS (SELECT 1 FROM account a WHERE a."userId"=u.id AND a."providerId"='credential')
        AND EXISTS (SELECT 1 FROM bots b WHERE b."userId"=u.id);"""
    result = subprocess.run(["docker","exec","-i",container,"psql","-U","rakazo","-d","rakazo",
                             "-X","-At","-v","ON_ERROR_STOP=1"],input=query,text=True,
                            capture_output=True,check=True)
    owner = result.stdout.strip()
    if not owner or len(owner.splitlines()) != 1:
        raise SystemExit("Automatic access requires a single existing workspace owner.")
    with (PRIVATE/"owner-id").open("x",encoding="utf8") as file:
        file.write(owner)


def configure(original):
    if PROFILE.exists():
        raise SystemExit("Already imported. Preserving the existing OpenChat database.")
    source = original.resolve()
    fields = dotenv_values(source / ".env", interpolate=False)
    if not fields.get("ENCRYPTION_KEY"):
        raise SystemExit("Missing the original storage encryption setting.")
    container = "openchat-rakazo-import"
    mounts = json.loads(subprocess.check_output(["docker","inspect",container,"--format","{{json .Mounts}}"]))
    if not any(m["Destination"] == "/var/lib/postgresql" and m["Type"] == "bind"
               and m["Source"].replace("\\","/").lower().endswith("/openchat_improvement_checkpoint/backend/data/rakazo/postgres")
               for m in mounts):
        raise SystemExit("Import PostgreSQL must use the checkpoint copy.")
    if not (PRIVATE/"postgres/18/docker/PG_VERSION").is_file():
        raise SystemExit("Missing database.")
    # Only home files and artifacts, never the development environment or logs.
    data = source/"data"
    for name in ("homes","artifacts"):
        folder = data/name
        if folder.is_symlink() or folder.is_junction() or any(
            f.is_symlink() or f.is_junction() for f in folder.rglob("*")):
            raise SystemExit("Unexpected link in data.")
        shutil.copytree(folder, PRIVATE/"files"/name, dirs_exist_ok=True)
    generate = lambda: secrets.token_hex(32)
    runtime_key = generate()
    settings = {k:fields[k] for k in (
        "ENCRYPTION_KEY","SECRET_STORE","MASTER_KEY_PROVIDER","CONTENT_ENCRYPTION",
        "MAX_UPLOAD_SIZE_MB","MAX_ATTACHMENTS_PER_MESSAGE","TICKET_BOARD_ENABLED","PHONE_CALLS_ENABLED",
        "SANDBOX_IDLE_MS","COMPUTER_MAX_ACTIVE_MS","SANDBOX_COMMAND_TIMEOUT_MS",
        "SANDBOX_TEAM_SCREEN_LIMIT","GRAPHILE_WORKER_CONCURRENCY","MODEL_STREAM_MAX_RETRIES"
    ) if fields.get(k)}
    settings.update(BETTER_AUTH_SECRET=generate(), SCREEN_PROXY_SECRET=generate(),
                    SANDBOX_SUPERVISOR_TOKEN=generate(), DB_PASSWORD=runtime_key)
    # Keep old sessions and automatic schedules confined to their originating install.
    # Definitions, run history, bot identities and credentials survive the move.
    sql = f"""BEGIN;
    ALTER ROLE rakazo PASSWORD '{generate()}';
    ALTER ROLE rakazo_dev PASSWORD '{runtime_key}';
    UPDATE routines SET active=false WHERE active;
    UPDATE user_model_role_choices SET "modelId"='nvidia/nemotron-3.5-lightning-30b-a3b',
        "thinkingLevel"=NULL WHERE provider='nvidia' AND role='main' AND position=0;
    COMMIT;"""
    result = subprocess.run(["docker","exec","-i",container,"psql","-U","rakazo","-d","rakazo",
                             "-X","-v","ON_ERROR_STOP=1"],input=sql,text=True,capture_output=True)
    if result.returncode:
        raise SystemExit("Import transaction did not complete.")
    pin_owner(container)
    PROFILE.write_text(json.dumps(settings,indent=2),encoding="utf8")
    print("Local home and attachment files copied. Database configured.")


if __name__ == "__main__":
    configure(Path(sys.argv[1]))
