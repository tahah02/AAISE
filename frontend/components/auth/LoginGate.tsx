"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Loader2, Lock, ShieldCheck, KeyRound, AlertCircle } from "lucide-react";
import {
  AuthUser,
  bootstrapAdmin,
  clearAuthToken,
  fetchAuthStatus,
  fetchCurrentUser,
  getAuthToken,
  loginUser,
  onUnauthorized,
} from "@/lib/api";

export interface AuthSessionContext {
  authEnabled: boolean;
  user: AuthUser | null;
  signOut: () => void;
}

interface LoginGateProps {
  children: (session: AuthSessionContext) => React.ReactNode;
}

export const LoginGate: React.FC<LoginGateProps> = ({ children }) => {
  const [checking, setChecking] = useState(true);
  const [authEnabled, setAuthEnabled] = useState(false);
  const [needsBootstrap, setNeedsBootstrap] = useState(false);
  const [requiresBootstrapSecret, setRequiresBootstrapSecret] = useState(false);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [bootstrapSecret, setBootstrapSecret] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const runSessionCheck = useCallback(async (isCancelled?: () => boolean) => {
    try {
      const st = await fetchAuthStatus();
      if (isCancelled?.()) return;
      setAuthEnabled(st.auth_enabled);
      setNeedsBootstrap(st.needs_bootstrap);
      setRequiresBootstrapSecret(Boolean(st.requires_bootstrap_secret));

      if (!st.auth_enabled) {
        setUser(null);
        return;
      }

      if (!st.needs_bootstrap && getAuthToken()) {
        const me = await fetchCurrentUser();
        if (isCancelled?.()) return;
        if (me) {
          setUser(me);
          return;
        }
        clearAuthToken();
      }
      setUser(null);
    } catch (err: unknown) {
      if (isCancelled?.()) return;
      setStatusError(
        err instanceof Error ? err.message : "Could not reach AAISE authentication service."
      );
      setUser(null);
    } finally {
      if (!isCancelled?.()) {
        setChecking(false);
      }
    }
  }, []);

  const handleRetryConnection = useCallback(() => {
    setChecking(true);
    setStatusError(null);
    void runSessionCheck();
  }, [runSessionCheck]);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) {
        void runSessionCheck(() => cancelled);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [runSessionCheck]);

  useEffect(() => {
    return onUnauthorized(() => {
      setUser(null);
      setFormError("Your session expired. Please sign in again.");
    });
  }, []);

  const handleSignOut = useCallback(() => {
    clearAuthToken();
    setUser(null);
    setPassword("");
    setBootstrapSecret("");
    setFormError(null);
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    setSubmitting(true);
    try {
      if (needsBootstrap) {
        const res = await bootstrapAdmin({
          username,
          email,
          password,
          bootstrapSecret,
        });
        setBootstrapSecret("");
        setPassword("");
        setNeedsBootstrap(false);
        setUser(res.user);
      } else {
        const res = await loginUser({ username, password });
        setPassword("");
        setUser(res.user);
      }
    } catch (err: unknown) {
      setFormError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  };

  if (checking) {
    return (
      <div className="h-screen w-screen bg-[#0d0e11] text-zinc-300 flex items-center justify-center">
        <div className="flex items-center gap-2.5 text-[13px]">
          <Loader2 className="h-4 w-4 animate-spin text-zinc-400" />
          <span>Checking workspace authentication...</span>
        </div>
      </div>
    );
  }

  if (statusError) {
    return (
      <div className="h-screen w-screen bg-[#0d0e11] text-zinc-200 flex items-center justify-center p-4">
        <div className="w-full max-w-md bg-[#121317] border border-white/[0.1] rounded-2xl p-6 space-y-4">
          <div className="flex items-center gap-2 text-rose-400 font-medium text-[14px]">
            <AlertCircle className="h-4 w-4" />
            <span>Backend Unavailable</span>
          </div>
          <p className="text-[12.5px] text-zinc-400">{statusError}</p>
          <button
            type="button"
            onClick={handleRetryConnection}
            className="w-full py-2 rounded-lg bg-zinc-100 hover:bg-white text-zinc-950 font-medium text-[12.5px] transition cursor-pointer"
          >
            Retry Connection
          </button>
        </div>
      </div>
    );
  }

  if (!authEnabled || user) {
    return (
      <>
        {children({
          authEnabled,
          user,
          signOut: handleSignOut,
        })}
      </>
    );
  }

  return (
    <div className="h-screen w-screen bg-[#0d0e11] text-zinc-200 flex items-center justify-center p-4">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-md bg-[#121317] border border-white/[0.1] rounded-2xl shadow-2xl overflow-hidden"
      >
        <div className="px-6 py-5 border-b border-white/[0.07] flex items-center gap-3">
          <div className="h-9 w-9 rounded-xl bg-white/[0.06] border border-white/[0.1] flex items-center justify-center text-zinc-100">
            {needsBootstrap ? <ShieldCheck className="h-5 w-5" /> : <Lock className="h-4 w-4" />}
          </div>
          <div>
            <h1 className="text-[15px] font-semibold text-zinc-100">
              {needsBootstrap ? "Initialize AAISE Administrator" : "Sign in to AAISE"}
            </h1>
            <p className="text-[11.5px] text-zinc-500">
              {needsBootstrap
                ? "Create the first administrator account for this workspace"
                : "Enter your credentials to access your assigned projects"}
            </p>
          </div>
        </div>

        <div className="p-6 space-y-3.5">
          <div>
            <label className="block text-[11px] font-medium text-zinc-400 mb-1.5">Username</label>
            <input
              type="text"
              required
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={submitting}
              placeholder={needsBootstrap ? "admin" : "username"}
              className="w-full bg-[#0d0e11] border border-white/[0.1] focus:border-zinc-400 focus:outline-none rounded-lg px-3 py-2 text-[13px] text-zinc-100 placeholder:text-zinc-600 transition"
            />
          </div>

          {needsBootstrap && (
            <div>
              <label className="block text-[11px] font-medium text-zinc-400 mb-1.5">Email</label>
              <input
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={submitting}
                placeholder="admin@company.com"
                className="w-full bg-[#0d0e11] border border-white/[0.1] focus:border-zinc-400 focus:outline-none rounded-lg px-3 py-2 text-[13px] text-zinc-100 placeholder:text-zinc-600 transition"
              />
            </div>
          )}

          <div>
            <label className="block text-[11px] font-medium text-zinc-400 mb-1.5">Password</label>
            <input
              type="password"
              required
              minLength={needsBootstrap ? 8 : 1}
              autoComplete={needsBootstrap ? "new-password" : "current-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={submitting}
              placeholder={needsBootstrap ? "At least 8 characters" : "••••••••"}
              className="w-full bg-[#0d0e11] border border-white/[0.1] focus:border-zinc-400 focus:outline-none rounded-lg px-3 py-2 text-[13px] text-zinc-100 placeholder:text-zinc-600 transition"
            />
          </div>

          {needsBootstrap && requiresBootstrapSecret && (
            <div>
              <label className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-400 mb-1.5">
                <KeyRound className="h-3 w-3" />
                <span>Bootstrap Secret</span>
              </label>
              <input
                type="password"
                required
                autoComplete="off"
                value={bootstrapSecret}
                onChange={(e) => setBootstrapSecret(e.target.value)}
                disabled={submitting}
                placeholder="Enter server bootstrap secret"
                className="w-full bg-[#0d0e11] [color-scheme:dark] border border-white/[0.1] focus:border-zinc-400 focus:outline-none rounded-lg px-3 py-2 text-[13px] text-zinc-100 placeholder:text-zinc-600 transition"
              />
            </div>
          )}

          {formError && (
            <div
              role="alert"
              className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-[12px]"
            >
              {formError}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full py-2.5 rounded-lg bg-zinc-100 hover:bg-white text-zinc-950 font-medium text-[13px] flex items-center justify-center gap-2 transition disabled:opacity-50 cursor-pointer"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>{needsBootstrap ? "Initializing..." : "Signing in..."}</span>
              </>
            ) : (
              <span>{needsBootstrap ? "Create Admin & Continue" : "Sign In"}</span>
            )}
          </button>
        </div>
      </form>
    </div>
  );
};
