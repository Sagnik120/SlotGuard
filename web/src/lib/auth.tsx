import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, getToken, setToken, setUnauthorizedHandler } from './api';
import { setTimezone } from './format';
import type { AppMeta, TokenOut, User } from './types';

interface AuthState {
  user: User | null;
  meta: AppMeta | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<User>;
  register: (name: string, email: string, password: string) => Promise<User>;
  demo: (role: 'member' | 'admin') => Promise<User>;
  logout: () => void;
  refreshMeta: () => Promise<void>;
  setUser: (u: User) => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [meta, setMeta] = useState<AppMeta | null>(null);
  const [ready, setReady] = useState(false);

  const refreshMeta = useCallback(async () => {
    const m = await api<AppMeta>('/api/v1/meta');
    setTimezone(m.timezone);
    setMeta(m);
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(logout);
    (async () => {
      try {
        await refreshMeta();
      } catch {
        /* the API may still be booting: pages show their own errors */
      }
      if (getToken()) {
        try {
          setUser(await api<User>('/api/v1/auth/me'));
        } catch {
          setToken(null);
        }
      }
      setReady(true);
    })();
    return () => setUnauthorizedHandler(null);
  }, [logout, refreshMeta]);

  const accept = useCallback((t: TokenOut) => {
    setToken(t.token);
    setUser(t.user);
    return t.user;
  }, []);

  const value = useMemo<AuthState>(
    () => ({
      user,
      meta,
      ready,
      logout,
      refreshMeta,
      setUser,
      login: async (email, password) => accept(await api<TokenOut>('/api/v1/auth/login', { body: { email, password } })),
      register: async (name, email, password) => accept(await api<TokenOut>('/api/v1/auth/register', { body: { name, email, password } })),
      demo: async (role) => accept(await api<TokenOut>('/api/v1/auth/demo', { body: { role } })),
    }),
    [user, meta, ready, logout, refreshMeta, accept],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error('useAuth outside AuthProvider');
  return v;
}
