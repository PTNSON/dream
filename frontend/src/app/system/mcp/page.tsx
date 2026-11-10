import type { Metadata } from "next";
import { MCPPage } from "@/components/system/mcp-page";
export const metadata: Metadata = { title: "MCP — Dream" };
export default function Page() {
  return <MCPPage />;
}
