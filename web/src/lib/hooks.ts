import { useCallback, useEffect, useRef, useState } from 'react';

/** Load data, expose {data, error, loading, reload}. Keeps stale data visible while reloading. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = [], opts: { pollMs?: number } = {}) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const seq = useRef(0);

  const reload = useCallback(async () => {
    const mine = ++seq.current;
    setLoading(true);
    try {
      const v = await fnRef.current();
      if (mine === seq.current) {
        setData(v);
        setError(null);
      }
    } catch (e) {
      if (mine === seq.current) setError(e as Error);
    } finally {
      if (mine === seq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    if (!opts.pollMs) return;
    const id = setInterval(() => {
      if (document.visibilityState === 'visible') reload();
    }, opts.pollMs);
    return () => clearInterval(id);
  }, [opts.pollMs, reload]);

  return { data, error, loading, reload, setData };
}

export function useNow(intervalMs = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

export function useTitle(title: string) {
  useEffect(() => {
    document.title = `${title} · SlotGuard`;
  }, [title]);
}
