import type { Metadata } from "next";
import { InterceptionPage } from "@/components/system/interception-page";
export const metadata: Metadata = { title: "Interception rules — Dream" };
export default function Page() {
  return <InterceptionPage />;
}
