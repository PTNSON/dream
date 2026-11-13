import type { Metadata } from "next";
import { ApprovalsPage } from "@/components/system/approvals-page";
export const metadata: Metadata = { title: "Approval records — Dream" };
export default function Page() {
  return <ApprovalsPage />;
}
