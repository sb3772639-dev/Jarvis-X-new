"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNote, Input, Button } from "@/components/ui";
import JarvisCore from "@/components/JarvisCore";
import { useAuth } from "@/lib/auth";

function LoginForm() {
  const { login } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [mfa, setMfa] = useState(false);
  const [tempToken, setTempToken] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (mfa) {
        const { api } = await import("@/lib/api");
        const data = await api<{ access_token: string; refresh_token: string }>(
          "/auth/mfa/verify",
          { method: "POST", json: { temp_token: tempToken, code } },
        );
        const { tokens } = await import("@/lib/api");
        tokens.save(data);
        document.cookie = "jx_auth=1; path=/; max-age=604800; samesite=lax";
        window.location.href = params.get("next") ?? "/dashboard";
        return;
      }
      const res = await login(email, password);
      if (res.mfa_required) {
        // temp token comes back through the raw login call
        const { api } = await import("@/lib/api");
        const raw = await api<Record<string, string>>("/auth/login", {
          method: "POST",
          json: { email, password },
        });
        setTempToken(raw.temp_token ?? "");
        setMfa(true);
        return;
      }
      document.cookie = "jx_auth=1; path=/; max-age=604800; samesite=lax";
      router.replace(params.get("next") ?? "/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-md">
        {/* Holographic core — pehli nazar me JARVIS (§24) */}
        <div className="mb-2 flex justify-center">
          <JarvisCore state="idle" size={150} />
        </div>
        <Link href="/" className="mb-6 flex items-center justify-center gap-2.5">
          <span className="text-lg font-extrabold tracking-wide text-white">
            JARVIS X <span className="text-jx-muted">Enterprise</span>
          </span>
        </Link>

        <form onSubmit={onSubmit} className="jx-card p-6 space-y-4">
          <div>
            <h1 className="text-xl font-bold text-white">
              {mfa ? "Two-factor verification" : "Welcome back"}
            </h1>
            <p className="mt-1 text-sm text-jx-muted">
              {mfa
                ? "Enter the 6-digit code from your authenticator app."
                : "Sign in to your company workspace."}
            </p>
          </div>

          <ErrorNote message={error} />

          {!mfa ? (
            <>
              <Input
                label="Work email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com"
              />
              <Input
                label="Password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••"
              />
            </>
          ) : (
            <Input
              label="Authentication code"
              inputMode="numeric"
              autoComplete="one-time-code"
              required
              maxLength={8}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="123456"
            />
          )}

          <Button type="submit" disabled={busy} className="w-full">
            {busy ? "Please wait…" : mfa ? "Verify & enter" : "Sign in"}
          </Button>

          {!mfa && (
            <p className="text-center text-sm text-jx-muted">
              New company?{" "}
              <Link href="/register" className="font-semibold text-zinc-400 hover:underline">
                Create your workspace
              </Link>
            </p>
          )}
          {mfa && (
            <button
              type="button"
              className="w-full text-center text-sm text-jx-muted hover:text-white"
              onClick={() => {
                setMfa(false);
                setCode("");
              }}
            >
              ← Back to password sign-in
            </button>
          )}
        </form>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
