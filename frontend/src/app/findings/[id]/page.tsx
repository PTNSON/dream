import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { FindingDetail } from "@/components/features/finding-detail";

export const metadata: Metadata = { title: "Finding details — Dream" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[1-9][0-9]{0,18}$/.test(id) || BigInt(id) > 9223372036854775807n) notFound();
  return <FindingDetail id={id} />;
}
