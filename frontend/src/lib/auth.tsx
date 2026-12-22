"use client";

/**
 * Auth context — current user/org/role/permissions + login/logout helpers.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { api, tokens } from "./api";
import { useRouter } from "next/navigation";

export type Me = {
  user: {
    id: string;
    email: string;
    full_name: string;
    locale: string;
    mfa_enabled: boolean;
    last_login_at: string | null;
  };
  organization: { id: string; name: string; slug: string; locale: string };
  role: string;
  permissions: string[];
  session_id: string;
};

type AuthState = {
  me: Me | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<{ mfa_required: boolean }>;
  acceptInvite: (p: {
    invite_token: string;
    password: string;
    full_name: string;
  }) => Promise<void>;
  logout: () => Promise<void>;
  refreshMe: () => Promise<void>;
  can: (permission: string) => boolean;
};

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const router = useRouter();
  const [loading, setLoading] = useState(true);

  const refreshMe = useCallback(async () => {
    if (!tokens.has()) {
      setMe(null);
      setLoading(false);
      return;
    }
    try {
      const data = await api<Me>("/auth/me");
      setMe(data);
    } catch {
      setMe(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void refreshMe(), 0);
  }, [refreshMe]);

  const login = useCallback(async (email: string, password: string) => {
    const data = await api<{ mfa_required: boolean } & Record<string, string>>(
      "/auth/login",
      { method: "POST", json: { email, password } },
    );
    if (data.mfa_required) return { mfa_required: true };
    tokens.save({
      access_token: data.access_token,
      refresh_token: data.refresh_token,
    });
    const meData = await api<Me>("/auth/me");
    setMe(meData);
    return { mfa_required: false };
  }, []);

  const acceptInvite = useCallback(
    async (p: { invite_token: string; password: string; full_name: string }) => {
      const data = await api<{ access_token: string; refresh_token: string }>(
        "/auth/accept-invite",
        { method: "POST", json: p },
      );
      tokens.save(data);
      const meData = await api<Me>("/auth/me");
      setMe(meData);
    },
    [],
  );

  const logout = useCallback(async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } catch {
      /* session may already be gone */
    }
    tokens.clear();
    setMe(null);
    router.push("/login");
  }, [router]);

  const can = useCallback(
    (permission: string) => Boolean(me?.permissions.includes(permission)),
    [me],
  );

  const value = useMemo(
    () => ({ me, loading, login, acceptInvite, logout, refreshMe, can }),
    [me, loading, login, acceptInvite, logout, refreshMe, can],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
