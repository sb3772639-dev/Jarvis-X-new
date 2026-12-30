"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ErrorNote, Input, Button } from "@/components/ui";
import JarvisCore from "@/components/JarvisCore";
import { useAuth } from "@/lib/auth";

type InviteInfo = {
  email: string;
  role: string;
  organization: string | null;
};

function InviteForm() {
  const router = useRouter();
  const params = useSearchParams();
  const token = params.get("token") ?? "";
  const { acceptInvite } = useAuth();

  const [info, setInfo] = useState<InviteInfo | null>(null);
  // Lazy init: a link without a token fails honestly on first paint.
  const [checking, setChecking] = useState(() => Boolean(token));
  const [linkError, setLinkError] = useState(() =>
    token ? "" : "This invitation link is incomplete (missing token).",
  );
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // Validate the token early — the invitee sees WHO was invited before
  // typing anything, and an expired link fails honestly up front.
  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    (async () => {
      try {
        const { api } = await import("@/lib/api");
        const data = await api<InviteInfo>(
          `/auth/invite-info?token=${encodeURIComponent(token)}`,
        );
        if (!cancelled) setInfo(data);
      } catch (err) {
        if (!cancelled) {
          setLinkError(
            err instanceof Error ? err.message : "Invitation invalid or expired.",
          );
        }
      } finally {
        if (!cancelled) setChecking(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await acceptInvite({ invite_token: token, password, full_name: fullName });
      // middleware marker: dashboard routes check this cookie
      document.cookie = "jx_auth=1; path=/; max-age=604800; samesite=lax";
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not accept invite");
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-md">
        <div className="mb-2 flex justify-center">
          <JarvisCore state="idle" size={150} />
        </div>
        <Link
          href="/"
          className="mb-6 flex items-center justify-center gap-2.5"
        >
          <span className="text-lg font-extrabold tracking-wide text-white">
            JARVIS X <span className="text-jx-muted">Enterprise</span>
          </span>
        </Link>

        <form onSubmit={onSubmit} className="jx-card p-6 space-y-4">
          <div>
            <h1 className="text-xl font-bold text-white">Join your team</h1>
            <p className="mt-1 text-sm text-jx-muted">
              {checking
                ? "Checking your invitation…"
                : info
                  ? `You were invited as ${info.role}.`
                  : "Set a password to enter your workspace."}
            </p>
          </div>

          {checking ? null : linkError ? (
            <div className="space-y-3">
              <ErrorNote message={linkError} />
              <p className="text-center text-sm text-jx-muted">
                Ask your admin for a fresh link, or{" "}
                <Link
                  href="/login"
                  className="font-semibold text-zinc-400 hover:underline"
                >
                  sign in
                </Link>
                .
              </p>
            </div>
          ) : (
            <>
              {info && (
                <div className="rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-sm">
                  <p className="text-white">{info.email}</p>
                  <p className="text-jx-muted">
                    {info.organization ?? "Workspace"} · {info.role}
                  </p>
                </div>
              )}

              <ErrorNote message={error} />

              <Input
                label="Full name"
                autoComplete="name"
                required
                minLength={2}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Your name"
              />
              <Input
                label="Password"
                type="password"
                autoComplete="new-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••"
              />
              <Input
                label="Confirm password"
                type="password"
                autoComplete="new-password"
                required
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                placeholder="••••••••••"
              />

              <Button type="submit" disabled={busy} className="w-full">
                {busy ? "Please wait…" : "Accept & enter"}
              </Button>
            </>
          )}
        </form>
      </div>
    </div>
  );
}

export default function InvitePage() {
  return (
    <Suspense>
      <InviteForm />
    </Suspense>
  );
}
