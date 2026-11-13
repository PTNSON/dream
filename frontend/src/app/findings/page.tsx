import type { Metadata } from "next";
import { FindingsPage } from "@/components/features/findings-page";

export const metadata: Metadata = { title: "Findings — Dream" };

export default function Page() {
  return <FindingsPage />;
}
