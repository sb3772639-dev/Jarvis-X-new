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

  if (loading || !me) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner label="Authorizing" />
      </div>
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
