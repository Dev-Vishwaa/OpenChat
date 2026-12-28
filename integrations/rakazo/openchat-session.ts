import { timingSafeEqual } from "node:crypto";
import type { PrismaClient } from "@rakazo/db";
import type { BetterAuthPlugin } from "better-auth";
import { APIError, createAuthEndpoint, getSessionFromCtx } from "better-auth/api";
import { setSessionCookie } from "better-auth/cookies";

// The local launcher makes this call on behalf of an already paired browser.
// Never take an identity, a return URL or a password from the request.
export function openChatSession(prisma: PrismaClient): BetterAuthPlugin {
  return {
    id: "openchat-local",
    endpoints: {
      openChatSession: createAuthEndpoint("/openchat-session", { method: "POST" }, async (ctx) => {
        const denied = () => new APIError("FORBIDDEN", { message: "Open Bots from OpenChat." });
        const expected = Buffer.from(process.env.OPENCHAT_BOT_LINK ?? "");
        const supplied = Buffer.from(ctx.headers?.get("x-openchat-link") ?? "");
        const owner = process.env.OPENCHAT_BOT_OWNER;
        const expires = Number(ctx.headers?.get("x-openchat-expires")) * 1000;
        const remaining = expires - Date.now();
        if (!owner || !expected.length || expected.length !== supplied.length ||
            !timingSafeEqual(expected, supplied) || !Number.isSafeInteger(expires) ||
            remaining <= 0 || remaining > 12 * 3600 * 1000) throw denied();

        const users = await prisma.user.findMany({ select: { id: true }, take: 2 });
        if (users.length !== 1 || users[0]?.id !== owner) throw denied();
        const current = await getSessionFromCtx(ctx, { disableRefresh: true });
        if (current && current.user.id !== owner) throw denied();
        if (current && current.session.expiresAt.getTime() === expires) {
          return ctx.json({ ok: true });
        }

        const user = await ctx.context.internalAdapter.findUserById(owner);
        if (!user) throw denied();
        const session = await ctx.context.internalAdapter.createSession(
          owner, true, { expiresAt: new Date(expires) }, true,
        );
        if (!session) throw denied();
        await setSessionCookie(ctx, { session, user }, true);
        return ctx.json({ ok: true });
      }),
    },
  };
}
