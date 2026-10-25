import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Dream — Pentest Dashboard",
  description: "Autonomous web-pentest results for Dream.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  // Dark-only: the `dark` class is fixed (no theme toggle).
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-background text-foreground antialiased">{children}</body>
    </html>
  );
}
