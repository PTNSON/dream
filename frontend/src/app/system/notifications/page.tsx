import type { Metadata } from "next";
import { NotificationsPage } from "@/components/system/notifications-page";
export const metadata: Metadata = { title: "Notifications — Dream" };
export default function Page() {
  return <NotificationsPage />;
}
