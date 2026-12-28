import fs from "node:fs";
import path from "node:path";

// Only change product copy and artwork in the installed build. Keep package
// names, storage and protocol keys, license files and imported user data intact.
export function brandWorkspace(root) {
  const web = path.join(root, "apps/web");
  const src = path.join(web, "src");
  const edit = (file, convert) => {
    const before = fs.readFileSync(file, "utf8");
    const after = convert(before);
    if (before !== after) fs.writeFileSync(file, after);
  };
  const product = text => text.replace(/\ba Rakazo bot\b/g, "an OpenChat bot")
    .replace(/\bRakazo\b/g, "OpenChat");

  // Lingui uses the English phrase as the message ID. Keep the ID, source
  // and translations in sync, including languages without word boundaries.
  for (const file of fs.readdirSync(src, { recursive: true })) {
    if (file.endsWith(".po")) {
      edit(path.join(src, file), text => text
        .replaceAll("rakazo-shared", "Shared peer IDs")
        .replace(/rakazo/gi, "OpenChat"));
    } else if (/\.(ts|tsx)$/.test(file) && !file.includes(".test.")) {
      edit(path.join(src, file), text => product(text)
        .replace('placeholder="rakazo-<space>"', 'placeholder="workspace-<space>"')
        .replace("<Trans>rakazo-shared and IDs", "<Trans>Shared peer IDs and IDs"));
    }
  }
  for (const file of [
    "packages/auth/src/index", "packages/contracts/src/openai-compatible-ui",
    "packages/core/src/run-error", "packages/core/src/self-update",
    ...["account-import", "marketing-email", "team-chat-bridge", "diagnostics",
        "routes/context", "messaging-inbound"].map(name => "apps/api/src/" + name),
    ...["pi-oauth", "pi-models", "pi-runtime", "pi-runtime-subagent", "run-effects",
        "run-instructions", "user-device-gateway", "honcho-memory-provider",
        "run-tools-user-computer", "mcp-transport", "mcp-oauth", "automated-messages",
        "openrouter-usage", "history-compaction", "runtime-context"].map(name => "packages/adapters/src/" + name),
  ]) edit(path.join(root, file + ".ts"), product);
  // Change the suggested download name, keeping the archive schema compatible.
  edit(path.join(root, "apps/api/src/account-export.ts"), text =>
    text.replace("rakazo-export-", "openchat-bots-export-"));

  fs.copyFileSync(path.join(import.meta.dirname, "../../frontend/logo.jpg"),
    path.join(web, "public/openchat.jpg"));
  edit(path.join(web, "index.html"), text => product(text)
    .replace(/<link rel="icon" href="\/favicon\.ico"[^>]*>[\s\S]*?<link rel="apple-touch-icon"[^>]*>/,
      '<link rel="icon" href="/openchat.jpg" type="image/jpeg" />\n    <link rel="apple-touch-icon" href="/openchat.jpg" />'));
  edit(path.join(src, "pwa/plugin.ts"), text => text.replace(
    /const icons = \[192, 512\]\.map[\s\S]*?\}\)\);/,
    'const icons = [{ src: "/openchat.jpg", sizes: "any", type: "image/jpeg" }];'));
  for (const page of ["Welcome", "Auth"]) {
    edit(path.join(src, "pages", page + ".tsx"), text => text.replace(
      /<div className="flex (?:size-16|h-\[74px\]) [^"]+">\s*<span [^>]+\/>\s*<span [^>]+\/>\s*<\/div>/,
      '<img src="/openchat.jpg" alt="" className="size-16 rounded-full object-cover" />'));
  }
  edit(path.join(root, "packages/ui-web/src/bot-avatar.tsx"), text => product(text).replace(
    /<div className="flex h-11 w-11 items-center justify-center gap-1.5 rounded-full bg-card">\s*<span [^>]+\/>\s*<span [^>]+\/>\s*<\/div>/,
    '<img src="/openchat.jpg" alt="" className="size-11 rounded-full object-cover" />'));
  // Never fall back to a second login form inside OpenChat, including when a
  // cookie expires while the workspace is open. Reopening renews the session.
  edit(path.join(src, "App.tsx"), text => {
    const marker = "const user = session.data?.user;";
    if (text.includes("data-openchat-reconnect")) return text;
    if (!text.includes(marker)) throw Error("Review the workspace session gate");
    return text.replace(marker, marker + '\n  if (!user && window.self !== window.top) {\n' +
      '    return <main data-openchat-reconnect role="status" className="grid min-h-full place-items-center p-6 text-center text-sm">Return to OpenChat and reopen Bots to reconnect.</main>;\n  }');
  });
  // The enclosing application owns the session. Standalone access retains logout.
  edit(path.join(src, "components/SidebarFooter.tsx"), text => text
    .replace(/(?<!&& )(<Button\s+variant="ghost"\s+className="[^"]+"\s+disabled=\{signingOut\}\s+onClick=\{onLogOut\}\s*>[\s\S]*?<\/Button>)/,
      "{window.self === window.top && $1}"));
}
