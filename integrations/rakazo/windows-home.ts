import {lstat,realpath} from "node:fs/promises";
import path from "node:path";
import type Docker from "dockerode";

// NTFS does not expose Linux UID/GID or POSIX permissions. Ask the Docker
// Desktop VM to check the same bind mount as the unprivileged bot user.
export async function checkWindowsHome(docker: Docker, data: string, root: string,
                                        image: string, user: string) {
  const homes = path.join(data,"homes");
  if (path.dirname(root) !== homes || path.resolve(await realpath(root)) !== root ||
      !(await lstat(root)).isDirectory()) throw Error("Invalid bot home location");
  const check = await docker.createContainer({
    Image:image, User:user, WorkingDir:"/tmp", NetworkDisabled:true,
    Entrypoint:["python3","-I","-c"], Cmd:[
      'import os, tempfile\n' +
      'base="/home/rakazo"\n' +
      'def fail(err): raise err\n' +
      'for folder, dirs, files in os.walk(base, followlinks=False, onerror=fail):\n' +
      '    if not os.access(folder,os.R_OK|os.W_OK|os.X_OK): raise PermissionError()\n' +
      '    for name in files:\n' +
      '        f=os.path.join(folder,name)\n' +
      '        if not os.path.islink(f) and not os.access(f,os.R_OK): raise PermissionError()\n' +
      'with tempfile.NamedTemporaryFile(dir=base) as item: item.write(b"ok")'
    ],
    HostConfig:{NetworkMode:"none",CapDrop:["ALL"],SecurityOpt:["no-new-privileges:true"],
      ReadonlyRootfs:true, Binds:[root+":/home/rakazo"]},
  });
  try {
    await check.start();
    const result = await check.wait();
    if (result.StatusCode !== 0) throw Error("Docker Desktop cannot write to this bot's home.");
  } finally {
    await check.remove({force:true});
  }
}
