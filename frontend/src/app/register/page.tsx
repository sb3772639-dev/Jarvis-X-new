"use client";

import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, tokens } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ErrorNote, Input, Button } from "@/components/ui";

export default function RegisterPage() {
  const router = useRouter();
  const { refreshMe } = useAuth();
  const [org, setOrg] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [locale, setLocale] = useState("en");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const strength = (() => {
    let s = 0;
    if (password.length >= 10) s++;
    if (/[A-Z]/.test(password)) s++;
    if (/[0-9]/.test(password)) s++;
    if (/[^A-Za-z0-9]/.test(password)) s++;
    return s;
  })();

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const data = await api<{ access_token: string; refresh_token: string }>(
        "/auth/register",
        {
          method: "POST",
          json: {
            organization_name: org,
            email,
            password,
            full_name: name,
            locale,
          },
        },
      );
      tokens.save(data);
      document.cookie = "jx_auth=1; path=/; max-age=604800; samesite=lax";
      // Me load karo warna dashboard guard `!me` dekh ke wapas /login par
      // bhej dega — user ko lagta hai sign-in hi fail ho gaya.
      await refreshMe();
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4 py-10">
      <div className="w-full max-w-lg">
        <Link href="/" className="mb-6 flex items-center justify-center gap-2.5">
          <Image src="/jarvis.svg" alt="Jarvis X" width={48} height={48} unoptimized className="h-12 w-12" />
          <span className="text-lg font-extrabold tracking-wide text-white">
            JARVIS X <span className="text-jx-muted">Enterprise</span>
          </span>
        </Link>

        <form onSubmit={onSubmit} className="jx-card p-6 space-y-4">
          <div>
            <h1 className="text-xl font-bold text-white">
              Create your company workspace
            </h1>
            <p className="mt-1 text-sm text-jx-muted">
              Free plan · no credit card · your data stays isolated to your
              organization.
            </p>
          </div>

          <ErrorNote message={error} />

          <Input
            label="Company / organization name"
            required
            minLength={2}
            value={org}
            onChange={(e) => setOrg(e.target.value)}
            placeholder="Acme (Pvt) Ltd"
          />
          <Input
            label="Your full name"
            required
            minLength={2}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Ali Khan"
          />
          <Input
            label="Work email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@company.com"
          />
          <div>
            <Input
              label="Password"
              type="password"
              autoComplete="new-password"
              required
              minLength={10}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="At least 10 characters"
              hint="Use upper, lower, digit and a symbol (3 of 4)."
            />
            {password && (
              <div className="mt-2 flex gap-1" aria-hidden>
                {[0, 1, 2, 3].map((i) => (
                  <span
                    key={i}
                    className={`h-1.5 flex-1 rounded-full ${
                      i < strength
                        ? strength >= 3
                          ? "bg-zinc-400"
                          : "bg-zinc-400"
                        : "bg-jx-line"
                    }`}
                  />
                ))}
              </div>
            )}
          </div>

          <label className="block">
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-jx-muted">
              Interface language
            </span>
            <select
              className="jx-input"
              value={locale}
              onChange={(e) => setLocale(e.target.value)}
            >
              <option value="en">English</option>
              <option value="roman_ur">Roman Urdu</option>
              <option value="ur">اردو (Urdu)</option>
            </select>
          </label>

          <Button type="submit" disabled={busy} className="w-full">
            {busy ? "Creating workspace…" : "Create workspace free"}
          </Button>

          <p className="text-center text-sm text-jx-muted">
            Already registered?{" "}
            <Link href="/login" className="font-semibold text-zinc-400 hover:underline">
              Sign in
            </Link>
          </p>
        </form>
      </div>
    </div>
  );
}
