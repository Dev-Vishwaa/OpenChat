// Offline, one-way import. Rebase pnpm junctions so the running copy never
// resolves packages or writes caches in the original checkout.
import fs from 'node:fs';
import path from 'node:path';
const root = fs.realpathSync(process.argv[2]);
const dest = path.join(import.meta.dirname, 'runtime');
const inside = (a, b) => b === a || b.startsWith(a + path.sep);
if (inside(root,dest) || !fs.existsSync(path.join(root,'apps/web/vite.config.ts'))) throw Error('Expected a separate Rakazo checkout');
const pending = new Set(['apps/api','apps/web','apps/worker','infra/sandboxes/supervisor','infra/sandboxes/computer']);
const links = new Map();
let count=0;
function copy(rel, workspace=false) {
    const source = path.join(root,rel);
    const target = path.join(dest,rel);
    const st = fs.lstatSync(source);
    if (st.isSymbolicLink()) {
        const real = fs.realpathSync(source);
        if (!inside(root,real)) throw Error('External link: '+rel);
        const mapped = path.relative(root,real);
        const parts = mapped.split(path.sep);
        if (parts[1] === '.pnpm') pending.add(parts.slice(0,3).join('/'));
        else if (parts[0]==='packages' || parts[0]==='apps' || parts[0]==='infra') pending.add(mapped.split(path.sep).join('/'));
        else throw Error('Unexpected dependency link: '+rel);
        links.set(target,path.join(dest,mapped));
    } else if (st.isDirectory()) {
        fs.mkdirSync(target,{recursive:true});
        for (const name of fs.readdirSync(source)) {
            if (['.bin','.turbo','.cache','.vite','.vite-temp','.git','.env'].includes(name)) continue;
            if (workspace && ['dist','e2e','coverage','test-results','playwright-report'].includes(name)) continue;
            if (workspace && /\.(?:test|spec)\.tsx?$/.test(name)) continue;
            copy(path.join(rel,name),workspace);
        }
    } else if (st.isFile()) {
        fs.mkdirSync(path.dirname(target), {recursive:true});
        if (!fs.existsSync(target)) fs.copyFileSync(source,target,fs.constants.COPYFILE_EXCL);
        count++;
    }
}
for (const name of ['LICENSE','package.json','pnpm-workspace.yaml','tsconfig.base.json','scripts/build-server.mjs','node_modules/esbuild','node_modules/tsx']) copy(name);
for (const name of pending) copy(name,!name.startsWith('node_modules/'));
for (const [to,from] of links) {
    if (!fs.existsSync(from)) throw Error('Missing dependency '+from);
    if (!fs.existsSync(to)) fs.symlinkSync(from,to,'junction');
    if (fs.realpathSync(to)!==fs.realpathSync(from)) throw Error('Link did not resolve locally');
}
console.log('Copied',count,'files in',pending.size,'packages. All',links.size,'dependency links are internal.');
