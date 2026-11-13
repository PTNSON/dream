import type { Metadata } from "next";
import { AssetBlockingPage } from "@/components/system/asset-blocking-page";
export const metadata: Metadata = { title: "Asset blocking — Dream" };
export default function Page() {
  return <AssetBlockingPage />;
}
