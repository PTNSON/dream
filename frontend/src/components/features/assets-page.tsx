"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { systemRequest } from "@/lib/system-client";
import { dateTime } from "@/lib/task-types";
import { CubeFocusIcon } from "@phosphor-icons/react/dist/csr/CubeFocus";
import {
  PageHeading,
  Refresh,
  Tag,
  Empty,
  Input,
  Sheet,
  Notice,
  Button,
  ErrorMessage,
} from "../system/system-ui";
import { Card } from "../ui/card";
import styles from "../system/system.module.css";

type Asset = {
  id: string;
  type: string;
  canonical_key: string;
  label: string;
  created_at: string;
  last_seen: string | null;
  context_only?: boolean;
};
type AssetPage = {
  nodes: Asset[];
  edge_nodes: Asset[];
  total_nodes: number;
  total_edges: number;
  page: {
    nodes: { after_id: string; has_more: boolean; next_after_id: string };
  };
};
type AssetDetail = Asset & {
  payload: Record<string, unknown> | null;
  parents: number;
  children: number;
};
type AssetNeighbors = { center: Asset; nodes: Asset[]; has_more: boolean };
type AssetTaskRef = { id: string; goal: string; status: string };

const TYPES = ["root_domain", "subdomain", "ip", "service", "endpoint"] as const;

export function AssetsPage() {
  const [page, setPage] = useState<AssetPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [type, setType] = useState<string>("");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<AssetDetail | null>(null);
  const [neighbors, setNeighbors] = useState<AssetNeighbors | null>(null);
  const [tasks, setTasks] = useState<AssetTaskRef[]>([]);
  const [afterId, setAfterId] = useState("0");

  const path = useMemo(() => {
    const params = new URLSearchParams({ q: query, after_id: afterId, node_limit: "50" });
    if (type) params.set("type", type);
    return `assets/graph?${params.toString()}`;
  }, [type, query, afterId]);

  const load = useCallback(
    async (reset: boolean) => {
      setLoading(true);
      try {
        const result = await systemRequest<AssetPage>(path);
        if (reset) {
          setPage(result);
        } else {
          setPage((previous) =>
            previous && previous.page.nodes.after_id !== "0"
              ? {
                  ...result,
                  nodes: [
                    ...previous.nodes.filter(
                      (node) => !result.nodes.some((n) => n.id === node.id),
                    ),
                    ...result.nodes,
                  ],
                }
              : result,
          );
        }
        setError(null);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Could not load assets.");
      } finally {
        setLoading(false);
      }
    },
    [path],
  );

  useEffect(() => {
    void load(true);
  }, [load]);

  useEffect(() => {
    if (!selected) {
      setDetail(null);
      setNeighbors(null);
      setTasks([]);
      return;
    }
    const controller = new AbortController();
    (async () => {
      try {
        const [d, n, t] = await Promise.all([
          systemRequest<AssetDetail>(`assets/${selected}`),
          systemRequest<AssetNeighbors>(
            `assets/${selected}/neighbors?direction=children`,
          ),
          systemRequest<{ tasks: AssetTaskRef[] }>(`assets/${selected}/tasks`),
        ]);
        if (controller.signal.aborted) return;
        setDetail(d);
        setNeighbors(n);
        setTasks(t.tasks);
      } catch {
        if (!controller.signal.aborted) setDetail(null);
      }
    })();
    return () => controller.abort();
  }, [selected]);

  const nodes = page?.nodes ?? [];

  return (
    <>
      <PageHeading
        title="Assets"
        description="Every discovered target asset across all tasks — domains, subdomains, IP addresses, services and endpoints, with the tasks that touched them."
      >
        <Refresh onClick={() => void load(true)} busy={loading} />
      </PageHeading>
      <div className={styles.toolbar}>
        <div className={styles.filterTabs}>
          <button
            type="button"
            aria-pressed={type === ""}
            onClick={() => {
              setType("");
              setAfterId("0");
            }}
          >
            All
          </button>
          {TYPES.map((value) => (
            <button
              type="button"
              key={value}
              aria-pressed={type === value}
              onClick={() => {
                setType(value);
                setAfterId("0");
              }}
            >
              {value.replace("_", " ")}
            </button>
          ))}
        </div>
        <Input
          aria-label="Search assets"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setAfterId("0");
          }}
          placeholder="Search hosts, URLs, keys…"
          style={{ maxWidth: 280 }}
        />
        <span>
          {page ? `${nodes.length} of ${page.total_nodes} assets · ${page.total_edges} links` : "—"}
        </span>
      </div>
      {error && <ErrorMessage message={error} />}
      {nodes.length ? (
        <>
          <div className={styles.grid}>
            {nodes.map((asset) => (
              <Card className={styles.card} key={asset.id}>
                <button
                  className={styles.cardMain}
                  onClick={() => setSelected(asset.id)}
                >
                  <div className={styles.cardTop}>
                    <CubeFocusIcon size={19} className={styles.cardIcon} />
                    <div className={styles.cardName}>{asset.label}</div>
                  </div>
                  <p className={`${styles.cardDescription} ${styles.mono}`}>
                    {asset.canonical_key}
                  </p>
                  <div className={styles.cardMeta} style={{ marginTop: 14 }}>
                    <Tag tone="blue">{asset.type.replace("_", " ")}</Tag>
                    {asset.context_only && <Tag>context</Tag>}
                  </div>
                </button>
                <footer className={styles.cardFooter}>
                  <span className={styles.muted}>
                    last seen {dateTime(asset.last_seen)}
                  </span>
                </footer>
              </Card>
            ))}
          </div>
          {page?.page.nodes.has_more && (
            <div
              className={styles.tableFooter}
              style={{ borderTop: 0, padding: "18px 0" }}
            >
              <span>
                showing {nodes.length} of {page.total_nodes}
              </span>
              <div className={styles.actions}>
                <Button
                  disabled={loading}
                  onClick={() => setAfterId(page.page.nodes.next_after_id)}
                >
                  Load more
                </Button>
              </div>
            </div>
          )}
        </>
      ) : (
        !loading && (
          <Empty title="No matching assets">
            Assets appear here once a task discovers targets in scope.
          </Empty>
        )
      )}
      <Sheet
        open={!!selected}
        onClose={() => setSelected(null)}
        title={detail?.label ?? "Asset"}
        description="Asset detail, its direct children and the tasks that referenced it."
      >
        {detail && (
          <div className={styles.editorBody}>
            <div className={styles.cardMeta} style={{ marginBottom: 16 }}>
              <Tag tone="blue">{detail.type.replace("_", " ")}</Tag>
              <span>created {dateTime(detail.created_at)}</span>
              <span>last seen {dateTime(detail.last_seen)}</span>
              <span>
                <b>{detail.parents}</b> parents · <b>{detail.children}</b>{" "}
                children
              </span>
            </div>
            <h3 className={styles.formSection}>Canonical key</h3>
            <pre className={styles.code}>{detail.canonical_key}</pre>
            {detail.payload &&
              Object.keys(detail.payload).filter(
                (key) => !["url", "domain", "ip"].includes(key),
              ).length > 0 && (
                <>
                  <h3 className={styles.formSection} style={{ marginTop: 20 }}>
                    Payload
                  </h3>
                  <pre className={styles.code}>
                    {JSON.stringify(detail.payload, null, 2)}
                  </pre>
                </>
              )}
            <h3 className={styles.formSection} style={{ marginTop: 20 }}>
              Children
            </h3>
            {neighbors?.nodes.length ? (
              <div className={styles.bindingList}>
                {neighbors.nodes.map((child) => (
                  <div className={styles.bindingRow} key={child.id}>
                    <div>
                      <label>{child.label}</label>
                      <p className={styles.mono}>{child.canonical_key}</p>
                    </div>
                    <Tag tone="blue">{child.type.replace("_", " ")}</Tag>
                  </div>
                ))}
              </div>
            ) : (
              <p className={styles.muted}>No child assets recorded.</p>
            )}
            <h3 className={styles.formSection} style={{ marginTop: 20 }}>
              Tasks ({tasks.length})
            </h3>
            {tasks.length ? (
              <div className={styles.recentList}>
                {tasks.map((task) => (
                  <div className={styles.historyRow} key={task.id}>
                    <strong>
                      #{task.id} {task.goal.slice(0, 90)}
                    </strong>
                    <span>{task.status}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className={styles.muted}>No task referenced this asset yet.</p>
            )}
            <div style={{ marginTop: 20 }}>
              <Notice>
                Asset discovery is automatic: workers anchor findings and
                results to the assets they target.
              </Notice>
            </div>
          </div>
        )}
      </Sheet>
    </>
  );
}
