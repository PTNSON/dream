"use client";

import { useCallback, useEffect, useState } from "react";
import { Bell, Inbox, Mail, Radio } from "lucide-react";
import { putSystem, systemRequest } from "@/lib/system-client";
import { dateTime } from "@/lib/task-types";
import { Button, ErrorMessage, Field, Refresh, Select, Sheet, Tag, Toggle } from "./system-ui";
import { CursorPager, GovernanceEmpty, GovernanceHeading, GovernanceTable, GovernanceTabs, useCursorPage } from "./governance-ui";
import css from "./governance.module.css";
import styles from "./system.module.css";

type NotificationSettings = { enabled: boolean; total: number; today: number; last_delivery: string | null };
type Delivery = {
  id: string;
  task_id: string | null;
  event: keyof typeof eventLabels;
  delivered_at: string;
  data: { title?: string; goal?: string; severity?: string; finding_id?: number | string };
};
const eventLabels = { "finding.created": "Finding created", "task.completed": "Task completed", "task.timeout": "Task timed out" };
const settingsPath = "notifications/settings";

export function NotificationsPage() {
  const [settings, setSettings] = useState<NotificationSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [channel, setChannel] = useState(false);
  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setSettings(await systemRequest<NotificationSettings>(settingsPath));
      setError(null);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void reload(); }, [reload]);

  async function toggle(enabled: boolean) {
    setSaving(true);
    try {
      await putSystem(settingsPath, { enabled });
      await reload();
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return <div className={css.page}>
    <GovernanceHeading icon={<Bell size={20} />} title="Notifications"
      description="Manage the in-app channel and check which finding and task events were delivered.">
      <Refresh busy={loading || saving} onClick={() => void reload()} />
      {settings && <div className={css.inline}>
        <span>Notifications</span>
        <Toggle checked={settings.enabled} disabled={saving || loading} onChange={(enabled) => void toggle(enabled)}
          label="Enable notifications" />
      </div>}
    </GovernanceHeading>
    <ErrorMessage message={error} />
    {settings && <div className={css.stats}>
      <Stat label="Channels enabled" value={settings.enabled ? "1 / 1" : "0 / 1"} />
      <Stat label="Delivered today" value={String(settings.today)} />
      <Stat label="Total deliveries" value={String(settings.total)} />
      <Stat label="Latest delivery" value={settings.last_delivery ? dateTime(settings.last_delivery) : "—"} />
    </div>}
    <div className={css.panel}>
      <div className={css.sectionHead}>Delivery settings</div>
      <p className={css.settingsBody + " " + css.notice}>
        Dream adds new findings, completed tasks and timed-out tasks to the in-app history as they happen.
        Turning notifications off pauses new entries and keeps past deliveries available.
      </p>
    </div>
    <GovernanceTabs label="Notification settings" onChange={() => void reload()} tabs={[
      { key: "channels", label: "Channels", content:
        <div className={css.cards}>
          <section className={css.panel + " " + css.channel}>
            <div className={css.inline}><Inbox size={17} /><strong>In-app</strong>
              {settings && <Tag tone={settings.enabled ? "green" : "neutral"}>{settings.enabled ? "Enabled" : "Disabled"}</Tag>}
            </div>
            <p className={css.muted}>Finding and task updates in Dream.</p>
            <div className={css.actions}><Button onClick={() => setChannel(true)}>View channel</Button></div>
          </section>
          <section className={css.panel + " " + css.channel + " " + css.channelUnavailable}>
            <div className={css.inline}><Mail size={17} /><strong>External channels</strong><Tag>Unavailable</Tag></div>
            <p className={css.muted}>Dream currently delivers to the in-app channel.</p>
          </section>
        </div>,
      },
      { key: "deliveries", label: "Delivery history", content: <DeliveryHistory onRefreshStats={() => void reload()} /> },
    ]} />
    <Sheet compact open={channel} onClose={() => setChannel(false)} title="In-app channel"
      description="Finding and task notifications delivered inside Dream.">
      <div className={styles.editorBody}>
        {settings && <div className={css.checkRow}>
          <span>Channel status</span>
          <Toggle checked={settings.enabled} disabled={saving || loading} label="Enable in-app channel"
            onChange={(enabled) => void toggle(enabled)} />
        </div>}
        <h3 className="mt-4 font-semibold">Events</h3>
        <ul className={css.sheetList}>
          {Object.values(eventLabels).map((label) => <li key={label} className={css.checkRow}>{label}</li>)}
        </ul>
        <ErrorMessage message={error} />
      </div>
    </Sheet>
  </div>;
}

function Stat({ label, value }: { label: string; value: string }) {
  return <div className={css.panel + " " + css.stat}><span>{label}</span><strong>{value}</strong></div>;
}

function DeliveryHistory({ onRefreshStats }: { onRefreshStats: () => void }) {
  const [event, setEvent] = useState("all");
  return <DeliveryPage key={event} event={event} onEvent={setEvent} onRefreshStats={onRefreshStats} />;
}

function DeliveryPage({ event, onEvent, onRefreshStats }: {
  event: string; onEvent: (event: string) => void; onRefreshStats: () => void;
}) {
  const deliveries = useCursorPage<Delivery>("notifications/deliveries", event === "all" ? "" : "&event=" + event, 50);
  const [selected, setSelected] = useState<Delivery | null>(null);
  return <>
    <div className={css.filters}>
      <Field label="Event type">
        <Select label="Event type" value={event} onValueChange={onEvent}
          options={[{ value: "all", label: "All events" }, ...Object.entries(eventLabels).map(([value, label]) => ({ value, label }))]} />
      </Field>
      <Refresh busy={deliveries.loading} onClick={() => {
        deliveries.reload();
        onRefreshStats();
      }} />
    </div>
    <ErrorMessage message={deliveries.error} />
    <div className={css.panel}>
      {deliveries.rows.length ? <GovernanceTable label="Notification deliveries" headers={["Time", "Event", "Channel", "Status", "Details"]}>
        {deliveries.rows.map((row) => <tr key={row.id}>
          <td className={css.muted}>{dateTime(row.delivered_at)}</td>
          <td>
            {row.data.severity && <Tag>{row.data.severity}</Tag>}{" "}
            {row.data.title || row.data.goal || eventLabels[row.event]}
          </td>
          <td>In-app</td><td><Tag tone="green">Delivered</Tag></td>
          <td><Button onClick={() => setSelected(row)}>Inspect</Button></td>
        </tr>)}
      </GovernanceTable> : <GovernanceEmpty icon={<Radio />}
        title={deliveries.loading ? "Loading deliveries…" : deliveries.error ? "Delivery history unavailable" : "No deliveries found"} />}
      <CursorPager {...deliveries} />
    </div>
    <Sheet compact open={selected !== null} onClose={() => setSelected(null)}
      title={selected ? eventLabels[selected.event] : "Notification delivery"} description="Delivery to the in-app channel.">
      {selected && <div className={styles.editorBody}>
        <div className={css.inline}><Tag tone="green">Delivered</Tag>{dateTime(selected.delivered_at)}</div>
        {selected.task_id && <p className="mt-3">Task #{selected.task_id}</p>}
        <div className={css.detail}><h3>Event data</h3><pre>{JSON.stringify(selected.data, null, 2)}</pre></div>
      </div>}
    </Sheet>
  </>;
}
