"use client";

import { useEffect, useState } from "react";
import { systemRequest } from "@/lib/system-client";
import type { InterceptApproval } from "@/lib/system-types";
import { cn } from "@/lib/utils";
import { PageHeader } from "../shared";
import { GuardRules } from "./rules";
import { GuardApprovals } from "./approvals";

type View = "rules" | "approvals";

export function GuardPage() {
  const [view, setView] = useState<View>("rules");
  const [pending, setPending] = useState(0);

  // Live pending count, so the badge draws you to the Approvals view.
  useEffect(() => {
    let alive = true;
    const load = () =>
      systemRequest<InterceptApproval[]>("intercept/approvals/pending")
        .then((r) => alive && setPending(r.length))
        .catch(() => {});
    void load();
    const t = window.setInterval(() => !document.hidden && void load(), 3000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  // A "See the rule" link from history jumps back to the rules view.
  useEffect(() => {
    const jump = () => window.location.hash === "#rules" && setView("rules");
    window.addEventListener("hashchange", jump);
    return () => window.removeEventListener("hashchange", jump);
  }, []);

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[1100px] space-y-5 px-6 py-6">
        <PageHeader title="Guard" description="Decide what happens before an agent runs a tool, and approve the calls that ask first." />

        <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-sm" role="tablist">
          {(
            [
              ["rules", "Rules"],
              ["approvals", "Approvals"],
            ] as [View, string][]
          ).map(([key, label]) => (
            <button
              key={key}
              role="tab"
              aria-selected={view === key}
              onClick={() => setView(key)}
              className={cn("inline-flex items-center gap-1.5 rounded-md px-4 py-1.5 font-medium transition-colors", view === key ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground")}
            >
              {label}
              {key === "approvals" && pending > 0 && (
                <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-amber-500 px-1 text-[11px] font-semibold text-white">{pending}</span>
              )}
            </button>
          ))}
        </div>

        {view === "rules" ? <GuardRules /> : <GuardApprovals />}
      </div>
    </div>
  );
}
