"use client";

import { useMemo, useState } from "react";
import { Box, ChevronDown, ChevronRight, Globe, Network, Server } from "lucide-react";
import { ErrorMessage, Input, Tag } from "../system/system-ui";
import { findingsPath, useFindingRead, type AssetNode, type FindingAssetTree } from "./findings-data";
import { FindingsResults, type FindingSelection } from "./findings-table";
import shared from "../system/governance.module.css";
import css from "./findings.module.css";

const typeRank: Record<string, number> = { root_domain: 0, subdomain: 1, ip: 1, service: 2, endpoint: 3 };
const icons = { root_domain: Globe, subdomain: Globe, ip: Network, service: Server, endpoint: Box };
export type AssetScope = { id: string; label: string } | null;

export function assetQuery(query: string, asset: AssetScope) {
  const result = new URLSearchParams(query);
  if (asset?.id === "unlinked") result.set("unlinked", "true");
  else if (asset) result.set("asset_id", asset.id);
  return result.toString();
}

export function FindingsAssetView({ query, revision, selection, scope, onScope }: {
  query: string; revision: number; selection: FindingSelection; scope: AssetScope; onScope: (scope: AssetScope) => void;
}) {
  const resource = useFindingRead<FindingAssetTree>(findingsPath("findings/asset-tree", query), revision);
  const [keyword, setKeyword] = useState("");
  const [closed, setClosed] = useState<Set<string>>(() => new Set());
  const tree = useMemo(() => {
    const nodes = new Map((resource.data?.items ?? []).map((node) => [node.id, node]));
    const children = new Map<string | null, AssetNode[]>();
    const parents = new Map<string, string>();
    for (const node of nodes.values()) {
      const parent = node.parent_id ? nodes.get(node.parent_id) : undefined;
      // Only connect increasing asset levels, including when legacy edges contain cycles.
      const validParent = parent && typeRank[parent.type] < typeRank[node.type] ? parent.id : null;
      if (validParent) parents.set(node.id, validParent);
      const list = children.get(validParent) ?? [];
      list.push(node);
      children.set(validParent, list);
    }
    const visible = new Set<string>();
    const search = keyword.trim().toLowerCase();
    if (search) {
      for (const node of nodes.values()) {
        if (!node.label.toLowerCase().includes(search)) continue;
        for (let id: string | undefined = node.id; id && !visible.has(id); id = parents.get(id)) visible.add(id);
      }
    }
    return { nodes, children, parents, visible, search };
  }, [resource.data, keyword]);

  function renderBranch(parent: string | null, depth = 0) {
    return (tree.children.get(parent) ?? []).filter((node) => !tree.search || tree.visible.has(node.id)).map((node) => {
      const Icon = icons[node.type as keyof typeof icons] ?? Box;
      const branch = tree.children.get(node.id)?.some((child) => !tree.search || tree.visible.has(child.id));
      const expanded = !!branch && (tree.search !== "" || !closed.has(node.id));
      return <div key={node.id}>
        <div className={css.treeRow} data-active={scope?.id === node.id}
          style={{ paddingInlineStart: depth * 12 }}>
          {branch ? <button type="button" className={css.branchControl} disabled={!!tree.search}
            aria-label={(expanded ? "Collapse " : "Expand ") + node.label} aria-expanded={expanded}
            onClick={() => setClosed((previous) => {
              const next = new Set(previous);
              if (expanded) next.add(node.id); else next.delete(node.id);
              return next;
            })}>{expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>
            : <span className={css.branchControl} />}
          <button type="button" className={css.treeLabel} aria-pressed={scope?.id === node.id}
            title={node.label} onClick={() => onScope(node)}>
            <Icon size={14} /><span>{node.label}</span><small>{node.count}</small>
          </button>
        </div>
        {expanded && renderBranch(node.id, depth + 1)}
      </div>;
    });
  }

  const trail: AssetNode[] = [];
  for (let id = scope?.id; id; id = tree.parents.get(id)) {
    const node = tree.nodes.get(id);
    if (node) trail.unshift(node);
  }
  const scopedQuery = assetQuery(query, scope);
  return <div className={css.assetLayout}>
    <section className={shared.panel + " " + css.assetTree} aria-label="Finding asset tree">
      <h2>Assets</h2>
      <Input type="search" aria-label="Search asset tree" placeholder="Search assets…"
        value={keyword} onChange={(event) => setKeyword(event.target.value)} />
      <ErrorMessage message={resource.error} />
      <div className={css.treeRows}>
        <div className={css.treeRow} data-active={scope === null}>
          <button type="button" className={css.treeLabel} aria-pressed={scope === null} onClick={() => onScope(null)}>
            <Network size={14} /><span>All assets</span><small>{resource.data?.total ?? "—"}</small>
          </button>
        </div>
        {renderBranch(null)}
        {!!resource.data?.unlinked && <div className={css.treeRow} data-active={scope?.id === "unlinked"}>
          <button type="button" className={css.treeLabel} aria-pressed={scope?.id === "unlinked"}
            onClick={() => onScope({ id: "unlinked", label: "Unlinked findings" })}>
            <Box size={14} /><span>Unlinked findings</span><small>{resource.data.unlinked}</small>
          </button>
        </div>}
        {resource.loading && !resource.data && <p className={css.muted}>Loading asset tree…</p>}
        {tree.search && !tree.visible.size && <p className={css.muted}>No matching assets.</p>}
        {resource.data?.truncated && <p className={css.muted}>Narrow the finding filters to see more assets.</p>}
      </div>
    </section>
    <div className={css.assetResults}>
      <nav className={css.crumbs} aria-label="Asset path">
        <button type="button" className={css.link} onClick={() => onScope(null)}>All assets</button>
        {trail.map((node) => <span className={shared.inline} key={node.id}>
          <ChevronRight size={14} /><button type="button" className={css.link} onClick={() => onScope(node)}>{node.label}</button>
        </span>)}
        {scope && !trail.length && <><ChevronRight size={14} /><Tag>{scope.label}</Tag></>}
      </nav>
      <FindingsResults key={scopedQuery} query={scopedQuery} revision={revision}
        selection={selection} heading={scope ? "Findings for " + scope.label : "Findings by asset"} />
    </div>
  </div>;
}
