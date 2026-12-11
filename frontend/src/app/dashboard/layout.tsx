"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import Shell from "@/components/Shell";
import { Spinner } from "@/components/ui";
import { useAuth } from "@/lib/auth";

function DashboardGuard({ children }: { children: React.ReactNode }) {
  const { me, loading } = useAuth();
  const router = useRouter();
  const params = useSearchParams();

  useEffect(() => {
    if (!loading && !me) {
      const next = params.get("next") ?? "/dashboard";
      router.replace(`/login?next=${encodeURIComponent(next)}`);
    }
  }, [loading, me, router, params]);

  // Auth ready -> normal shell. Warna spinner + children hamesha render
  // (Next.js instant-navigation validation segment ko drop nahi hone deti),
  // content hidden rehta hai jab tak authorize na ho jaye.
  if (loading || !me) {
    return (
      <>
        <div className="flex min-h-screen items-center justify-center">
          <Spinner label="Authorizing" />
        </div>
        <div hidden>{children}</div>
      </>
    );
  }
  return <Shell>{children}</Shell>;
}

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center">
          <Spinner label="Loading" />
        </div>
      }
    >
      <DashboardGuard>{children}</DashboardGuard>
    </Suspense>
  );
}
