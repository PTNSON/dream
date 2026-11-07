"""Report rendering — turn report_data() into Markdown or JSON.

Renders findings + assets + summary.
"""
from __future__ import annotations

import json
import re


def render_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def _sev(f: dict) -> str:
    return (f.get("severity") or "unspecified").lower()


def render_markdown(data: dict) -> str:
    t = data["task"]
    cov = data["coverage"]
    out: list[str] = []
    out.append(f"# Task #{t['id']} — Report")
    out.append("")
    out.append(f"- **Objective:** {t.get('goal','')}")
    if t.get("description"):
        out.append(f"- **Description:** {t['description']}")
    out.append(f"- **Status:** {t.get('status','')}")
    out.append(f"- **Planner rounds:** {t.get('round_no', 0)}")
    out.append(f"- **Coverage:** {cov['tested']}/{cov['in_scope']} in-scope assets "
               f"({cov['pct']}%)")
    out.append(f"- **Findings:** {len(data['findings'])} · **Facts:** {len(data['facts'])} · "
               f"**Assets:** {len(data['assets'])}")
    out.append("")

    # Goals
    out.append("## Objectives")
    out.append("")
    if data["goals"]:
        for g in data["goals"]:
            mark = {"met": "[x]", "open": "[ ]", "abandoned": "[-]"}.get(g["state"], "[ ]")
            vc = f" _(class: {g['vulnclass']})_" if g.get("vulnclass") else ""
            out.append(f"- {mark} {g.get('text','')}{vc}")
    else:
        out.append("_No objectives recorded._")
    out.append("")

    # Findings
    out.append("## Findings")
    out.append("")
    if data["findings"]:
        for f in data["findings"]:
            out.append(f"### #{f['id']} — {f.get('title','(untitled)')}")
            out.append("")
            out.append(f"- **Severity:** {_sev(f)}")
            out.append(f"- **State:** {f.get('state','')}"
                       + (" (fixed)" if f.get("fixed") else ""))
            if f.get("source_intent"):
                out.append(f"- **From intent:** {f['source_intent']}")
            synthesized = f.get("report")
            has_report = isinstance(synthesized, str) and bool(synthesized.strip())
            if has_report:
                out.append("")
                if f.get('report_status') == 'stale':
                    out.append("> **Report needs regeneration:** bound evidence changed after this report "
                               "was written. The text below is preserved historical content.")
                    out.append("")
                elif f.get('report_status') == 'unversioned':
                    out.append("> **Report evidence version unknown:** this report has not been verified "
                               "against the current bound evidence. Regenerate it before treating it as current.")
                    out.append("")
                out.append(synthesized)
            if not has_report and f.get("detail"):
                out.append("")
                out.append(f["detail"])
            if not has_report and f.get("poc"):
                out.append("")
                out.append("**PoC:**")
                out.append("")
                out.append("```")
                out.append(str(f["poc"]))
                out.append("```")
            if f.get('bound_evidence'):
                out.extend(['', '**Explicitly bound evidence (declared order):**'])
                for binding in f['bound_evidence']:
                    out.append(f"- Binding #{binding['id']}: {binding['role']}, "
                               f"{binding['source_kind']} #{binding['source_id']}")
                    if binding.get('note'):
                        out.append(binding['note'])
                    excerpt = json.dumps(binding['content'], ensure_ascii=False, indent=2, default=str)
                    if len(excerpt) > 6000:
                        excerpt = excerpt[:6000] + '\n[excerpt truncated; full stored snapshot is in JSON export]'
                    fence = '`' * max(3, 1 + max((len(m) for m in re.findall(r'`+', excerpt)), default=0))
                    out.extend(['', fence + 'text', excerpt, fence, ''])
            if f.get("evidence"):
                out.append("")
                out.append("**Directly recorded traffic (not explicit proof bindings):**")
                for e in f["evidence"]:
                    out.append(f"  - `{e.get('method','')} {e.get('url','')}` "
                               f"→ {e.get('status','')}")
            if f.get("retests"):
                out.append("")
                out.append("**Retests:**")
                for r in f["retests"]:
                    pending = ' (pending finalization)' if r.get('finalized') is False else ''
                    out.append(f"  - {r['conclusion']}{pending} — {r.get('detail','')}")
                    checks = r.get('verification') or {}
                    refs = [f"{name} event #{checks[key]}" for name, key in
                            (('test', 'test_event_id'), ('control', 'control_event_id'), ('auth', 'auth_event_id'))
                            if checks.get(key) is not None]
                    if r.get('session_id') is not None:
                        out.append(f"    Session #{r['session_id']}" + (': ' + ', '.join(refs) if refs else ''))
            out.append("")
    else:
        out.append("_No findings reported._")
    out.append("")

    # Facts
    out.append("## Facts")
    out.append("")
    if data["facts"]:
        for fa in data["facts"]:
            conf = fa.get("confidence", "")
            out.append(f"- **#{fa['id']}** ({conf}) {fa.get('summary','')}")
    else:
        out.append("_No facts recorded._")
    out.append("")

    # Assets
    out.append("## Assets")
    out.append("")
    if data["assets"]:
        by_type: dict[str, list[dict]] = {}
        for a in data["assets"]:
            by_type.setdefault(a["type"], []).append(a)
        for atype in ("root_domain", "subdomain", "ip", "service", "endpoint"):
            items = by_type.get(atype)
            if not items:
                continue
            out.append(f"### {atype} ({len(items)})")
            for a in items:
                parents = ", ".join(p["key"] for p in a.get("parents", []))
                parent = f" · parent: {parents}" if parents else ""
                out.append(f"- `{a['key']}`{parent}")
            out.append("")
    else:
        out.append("_No assets recorded._")
    out.append("")

    return "\n".join(out)


def render(data: dict, fmt: str = "md") -> str:
    return render_json(data) if fmt == "json" else render_markdown(data)
