// OpenChat owns the input pipe. Closing it also stops the children on
// Windows, where subprocess.terminate() would skip their shutdown handlers.
import {pathToFileURL} from "node:url";
import path from "node:path";
const target = process.argv[2];
process.stdin.on("end", () => {
    if (!process.emit("SIGTERM", "SIGTERM")) process.exit(0);
    setTimeout(()=>process.exit(1), 12000).unref();
});
process.stdin.resume();
if (target === "web") {
    const {preview} = await import(pathToFileURL(path.resolve('node_modules/vite/dist/node/index.js')));
    const app = await preview({
        preview: {host: '127.0.0.1', port:Number(process.env.WEB_PORT), strictPort:true},
        logLevel: 'error',
    });
    process.on("SIGTERM", async () => { await app.close(); process.exit(0); });
} else {
    // The supervisor only starts its listener when it is the entry point.
    process.argv[1] = path.resolve("dist/index.js");
    await import(pathToFileURL(process.argv[1]));
}
