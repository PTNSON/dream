import { SystemShell } from "@/components/system/system-shell";
export default function Layout({ children }: { children: React.ReactNode }) {
  return <SystemShell>{children}</SystemShell>;
}
