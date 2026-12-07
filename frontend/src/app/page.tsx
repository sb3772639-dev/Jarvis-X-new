import Link from "next/link";

import { Year } from "@/components/Year";

/** Marketing landing page — public, SEO-friendly, no client hooks needed. */

const FEATURES = [
  {
    icon: "⬡",
    title: "AI Agents",
    body: "Jarvis orchestrates 10 specialist agents — research, finance, HR, CRM, marketing, support, documents, security and computer control.",
  },
  {
    icon: "◆",
    title: "Business modules",
    body: "Tasks & projects, CRM pipeline, HR & recruitment, invoices & quotations, inventory — all org-isolated and permission-aware.",
  },
  {
    icon: "⚖",
    title: "Human approval gates",
    body: "Emails, deletions, payments and computer control never run autonomously. A human approves every sensitive action.",
  },
  {
    icon: "🛡",
    title: "Enterprise security",
    body: "Multi-tenant isolation, RBAC, MFA, audit logs, prompt-injection guard, rate limiting and an emergency kill switch.",
  },
  {
    icon: "🌐",
    title: "English · اردو · Roman Urdu",
    body: "Jarvis understands all three languages natively and replies in the language your team actually uses.",
  },
  {
    icon: "🖥",
    title: "Runs on your hardware",
    body: "Local-first with Ollama models — no GPU required, no paid API needed. Your data stays on your machine.",
  },
];

const PLANS = [
  { name: "Free", price: "$0", note: "3 seats, local AI, core modules" },
  { name: "Starter", price: "$19", note: "10 seats, HR + invoicing, trial" },
  { name: "Pro", price: "$49", note: "Multi-agent, workflow builder" },
  { name: "Business", price: "$149", note: "Integrations, desktop agent, SSO-ready" },
];

const STEPS = [
  { n: "01", title: "Create your workspace", body: "Register your company — data is isolated to your organization from the first second." },
  { n: "02", title: "Invite your team", body: "Assign roles from viewer to owner. Rank-limited invitations keep authority intact." },
  { n: "03", title: "Talk to Jarvis", body: "Ask in English, Urdu or Roman Urdu. Approve the sensitive steps, watch the audit trail." },
];

export default function HomePage() {
  return (
    <main id="main">
      {/* ---------------------------------------------------------- hero */}
      <header className="relative overflow-hidden">
        <nav className="mx-auto flex max-w-6xl items-center justify-between px-5 py-5">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-400 to-indigo-500 font-black text-black">
              JX
            </span>
            <span className="text-sm font-extrabold tracking-wide text-white">
              JARVIS X <span className="text-jx-muted">Enterprise</span>
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Link href="/login" className="jx-btn jx-btn-ghost !py-1.5">
              Sign in
            </Link>
            <Link href="/register" className="jx-btn jx-btn-primary !py-1.5">
              Start free
            </Link>
          </div>
        </nav>

        <div className="mx-auto max-w-6xl px-5 pb-16 pt-14 text-center sm:pt-20">
          <div className="mx-auto mb-5 inline-flex items-center gap-2 rounded-full border border-cyan-400/30 bg-cyan-400/8 px-4 py-1.5 text-xs font-semibold text-cyan-300">
            <span className="jx-dot jx-dot-live" aria-hidden />
            Multi-tenant AI operating platform for companies
          </div>

          <h1 className="mx-auto max-w-3xl text-4xl font-black leading-tight tracking-tight text-white sm:text-6xl">
            One AI platform that runs your{" "}
            <span className="jx-grad-text">entire company</span>
          </h1>

          <p className="mx-auto mt-5 max-w-2xl text-base text-jx-muted sm:text-lg">
            JARVIS X becomes the intelligent digital assistant and operations
            partner of your business — agents, CRM, HR, finance, workflows,
            documents and secure computer control. In English, Urdu and Roman
            Urdu.
          </p>

          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <Link href="/register" className="jx-btn jx-btn-primary !px-6 !py-3">
              Create your workspace →
            </Link>
            <a href="#features" className="jx-btn jx-btn-ghost !px-6 !py-3">
              See capabilities
            </a>
          </div>

          <p className="mt-4 text-xs text-jx-muted">
            Free plan · no credit card · local AI by default (Ollama)
          </p>

          {/* Terminal-style demo */}
          <div className="jx-glass mx-auto mt-12 max-w-3xl overflow-hidden rounded-xl text-left">
            <div className="flex items-center gap-1.5 border-b border-jx-line px-4 py-2.5">
              <span className="h-2.5 w-2.5 rounded-full bg-red-400/70" />
              <span className="h-2.5 w-2.5 rounded-full bg-amber-400/70" />
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/70" />
              <span className="ml-2 text-[11px] text-jx-muted">
                jarvis — company command center
              </span>
            </div>
            <div className="space-y-2 p-4 font-mono text-[13px]">
              <div>
                <span className="text-emerald-400">you ›</span>{" "}
                <span className="text-jx-text">
                  meri company ki outstanding invoices batao
                </span>
              </div>
              <div>
                <span className="text-cyan-400">jarvis ›</span>{" "}
                <span className="text-jx-muted">
                  3 invoices overdue, total $4,820. Highest: INV-2026-00012
                  ($2,100). Shall I draft a reminder email? (approval required)
                </span>
              </div>
              <div>
                <span className="text-amber-400">guard ›</span>{" "}
                <span className="text-jx-muted">
                  send_email → waiting for human approval ⚖
                </span>
              </div>
            </div>
          </div>
        </div>
      </header>

      {/* ------------------------------------------------------- features */}
      <section id="features" className="mx-auto max-w-6xl px-5 py-16">
        <h2 className="text-center text-3xl font-black tracking-tight text-white">
          Everything a modern company needs
        </h2>
        <p className="mx-auto mt-3 max-w-xl text-center text-jx-muted">
          Not a chatbot bolted onto spreadsheets — a complete operating system
          with real modules, real permissions and real audit trails.
        </p>

        <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f) => (
            <div key={f.title} className="jx-card p-5">
              <div className="text-2xl text-cyan-400" aria-hidden>
                {f.icon}
              </div>
              <h3 className="mt-3 font-bold text-white">{f.title}</h3>
              <p className="mt-1.5 text-sm leading-relaxed text-jx-muted">
                {f.body}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* ---------------------------------------------------------- steps */}
      <section className="mx-auto max-w-6xl px-5 py-16">
        <h2 className="text-center text-3xl font-black tracking-tight text-white">
          Live in three steps
        </h2>
        <div className="mt-10 grid grid-cols-1 gap-4 md:grid-cols-3">
          {STEPS.map((s) => (
            <div key={s.n} className="jx-card p-6">
              <div className="jx-grad-text text-3xl font-black">{s.n}</div>
              <h3 className="mt-3 font-bold text-white">{s.title}</h3>
              <p className="mt-1.5 text-sm text-jx-muted">{s.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ---------------------------------------------------------- plans */}
      <section id="pricing" className="mx-auto max-w-6xl px-5 py-16">
        <h2 className="text-center text-3xl font-black tracking-tight text-white">
          Simple, honest pricing
        </h2>
        <p className="mx-auto mt-3 max-w-xl text-center text-jx-muted">
          Payments run through real providers only — Stripe, JazzCash and
          Easypaisa. No fake checkout, ever.
        </p>
        <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {PLANS.map((p) => (
            <div key={p.name} className="jx-card flex flex-col p-5">
              <h3 className="font-bold text-white">{p.name}</h3>
              <div className="mt-2 text-3xl font-black jx-grad-text">
                {p.price}
                <span className="text-sm font-normal text-jx-muted">/mo</span>
              </div>
              <p className="mt-2 flex-1 text-sm text-jx-muted">{p.note}</p>
              <Link
                href="/register"
                className="jx-btn jx-btn-ghost mt-4 w-full"
              >
                Start free
              </Link>
            </div>
          ))}
        </div>
      </section>

      {/* ----------------------------------------------------------- CTA */}
      <section className="mx-auto max-w-6xl px-5 pb-20 pt-6">
        <div className="jx-glass rounded-2xl p-8 text-center sm:p-12">
          <h2 className="text-2xl font-black tracking-tight text-white sm:text-3xl">
            Ready to give your company an AI brain?
          </h2>
          <p className="mx-auto mt-3 max-w-xl text-jx-muted">
            Set up your workspace in under a minute. Local AI by default —
            upgrade to hosted models whenever you want.
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-3">
            <Link href="/register" className="jx-btn jx-btn-primary !px-6 !py-3">
              Create free workspace →
            </Link>
            <Link href="/login" className="jx-btn jx-btn-ghost !px-6 !py-3">
              Sign in
            </Link>
          </div>
        </div>
      </section>

      <footer className="border-t border-jx-line px-5 py-8">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 text-xs text-jx-muted">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-cyan-400 to-indigo-500 text-[10px] font-black text-black">
              JX
            </span>
            JARVIS X Enterprise © <Year />
          </div>
          <div className="flex gap-5">
            <a href="#features" className="hover:text-cyan-300">Features</a>
            <a href="#pricing" className="hover:text-cyan-300">Pricing</a>
            <Link href="/login" className="hover:text-cyan-300">Sign in</Link>
          </div>
        </div>
      </footer>
    </main>
  );
}
