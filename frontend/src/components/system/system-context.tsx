"use client";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { systemRequest } from "@/lib/system-client";
import type { SystemCatalog, UsageStats } from "@/lib/system-types";
const Context = createContext<{
  data: SystemCatalog | null;
  error: string | null;
  loading: boolean;
  reload: () => Promise<void>;
} | null>(null);
export function SystemProvider({ children }: { children: ReactNode }) {
  const [data, setData] = useState<SystemCatalog | null>(null),
    [error, setError] = useState<string | null>(null),
    [loading, setLoading] = useState(true);
  const sequence = useRef(0);
  const reload = useCallback(async () => {
    const n = ++sequence.current;
    setLoading(true);
    try {
      const next = await systemRequest<SystemCatalog>("catalog");
      if (n === sequence.current) {
        setData(next);
        setError(null);
      }
    } catch (e) {
      if (n === sequence.current) setError((e as Error).message);
    } finally {
      if (n === sequence.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    void reload();
    return () => {
      sequence.current++;
    };
  }, [reload]);
  return (
    <Context.Provider value={{ data, error, loading, reload }}>
      {children}
    </Context.Provider>
  );
}
export function useSystem() {
  const value = useContext(Context);
  if (!value) throw new Error("System provider is missing");
  return value;
}
export function useUsageStats() {
  const [stats, setStats] = useState<UsageStats | null>(null),
    [error, setError] = useState<string | null>(null);
  const reload = useCallback(async () => {
    try {
      setStats(await systemRequest<UsageStats>("stats"));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { stats, error, reload };
}
