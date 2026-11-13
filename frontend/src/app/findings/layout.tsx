import type { ReactNode } from "react";
import { FeatureShell } from "@/components/features/feature-shell";

export default function Layout({ children }: { children: ReactNode }) {
  return <FeatureShell>{children}</FeatureShell>;
}
