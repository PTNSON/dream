"use client";

import type { ReactNode } from "react";
import { Button, Empty, ErrorText } from "@/components/ui";
import { SystemProvider, useSystem } from "@/components/system/system-context";

function Gate({ children }: { children: ReactNode }) {
  const { data, error, reload } = useSystem();
  if (data) return <>{children}</>;
  return (
    <div className="mx-auto max-w-xl space-y-3 px-6 py-16">
      {error ? (
        <>
          <ErrorText message={error} />
          <Button onClick={() => void reload()}>Retry</Button>
        </>
      ) : (
        <Empty title="Loading system configuration…" />
      )}
    </div>
  );
}

/** Agents, MCP and Skills share one catalog load. */
export default function SystemLayout({ children }: { children: ReactNode }) {
  return (
    <SystemProvider>
      <Gate>{children}</Gate>
    </SystemProvider>
  );
}
