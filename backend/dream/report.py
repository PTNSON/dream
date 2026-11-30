"""Report rendering — turn report_data() into Markdown or JSON.

Renders findings + attack surface + summary.
"""
from __future__ import annotations

import json
import re
from collections import Counter


def render_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def _sev(f: dict) -> str:
    return (f.get("severity") or "unspecified").lower()


_SEVERITY_ORDER = ('critical', 'high', 'medium', 'low', 'info', 'unspecified')


def _level(f: dict) -> str:
    level = _sev(f)
    return level if level in _SEVERITY_ORDER else 'unspecified'


def _by_severity(findings: list[dict]) -> list[dict]:
    """Most severe first; ties keep the oldest finding first."""
    return sorted(findings, key=lambda f: (_SEVERITY_ORDER.index(_level(f)), f.get('id', 0)))


# The reporter writes e.g. "**OWASP Category:** A05:2025 – Injection" in its Overview after
# reading the OWASP skill. Nothing is stored separately: the category is read back from the
# saved report text, so no category list is hard-coded here.
_OWASP_LINE = re.compile(r'\*\*OWASP Category:\*\*[ \t]*(A[ \t]*\d{1,2})([^\n]*)', re.I)


def owasp_category(f: dict) -> tuple[str, str] | None:
    """(code, label) from the finding's saved report, e.g. ('A05', 'A05:2025 – Injection')."""
    report = f.get('report')
    match = _OWASP_LINE.search(report) if isinstance(report, str) else None
    if not match:
        return None
    code = re.sub(r'\s+', '', match[1]).upper()
    label = (code + match[2]).strip().strip('*').strip()
    return code, label


def render_owasp_summary(findings: list[dict]) -> list[str]:
    """OWASP category × severity table over confirmed findings; only categories that occur."""
    confirmed = [f for f in findings if f.get('state') == 'confirmed']
    levels = ['critical', 'high', 'medium', 'low']
    levels += [lvl for lvl in ('info', 'unspecified') if any(_level(f) == lvl for f in confirmed)]
    rows: dict[str, Counter] = {}
    labels: dict[str, str] = {}
    unclassified = Counter()
    for f in confirmed:
        category = owasp_category(f)
        if category is None:
            unclassified[_level(f)] += 1
            continue
        code, label = category
        labels.setdefault(code, label)
        rows.setdefault(code, Counter())[_level(f)] += 1

    def row(label: str, counts: Counter) -> str:
        label = label.replace('|', '\\|')
        return '| ' + ' | '.join([label] + [str(counts[lvl]) for lvl in levels]
                                 + [str(sum(counts.values()))]) + ' |'

    years = {m[1] for m in (re.search(r':(\d{4})', label) for label in labels.values()) if m}
    header = f'OWASP {years.pop()}' if len(years) == 1 else 'OWASP category'
    total = Counter(unclassified)
    for counts in rows.values():
        total.update(counts)
    out = ['## Category summary', '',
           f'| {header} | ' + ' | '.join(lvl.title() for lvl in levels) + ' | Total |',
           '|---|' + '---:|' * (len(levels) + 1)]
    out += [row(labels[code], rows[code])
            for code in sorted(rows, key=lambda c: (int(re.sub(r'\D', '', c) or 0), c))]
    if unclassified:
        out.append(row('Unclassified', unclassified))
    out += [row('**Total**', total), '']
    return out


def _excerpt(value: str | None, limit: int) -> str:
    text = (value or '').strip()
    # Prefer the opening paragraph and stop before any fenced evidence.
    text = re.split(r'\n[ \t]*\n|^\s*(?:```|~~~)', text, maxsplit=1, flags=re.M)[0]
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(' ', 1)[0] or text[:limit]
        text = text.rstrip('.,;:') + '…'
    return re.sub(r'([\\`*_{}\[\]<>|])', r'\\\1', text)


def render_summary(task: dict, coverage: dict, findings: list[dict]) -> str:
    """Compact report for reading and sharing. Detailed exports use render_markdown."""
    confirmed = [finding for finding in findings if finding['state'] == 'confirmed']

    def severity(finding):
        level = _sev(finding)
        return level if level in _SEVERITY_ORDER else 'unspecified'

    counts = Counter(map(severity, confirmed))
    confirmed.sort(key=lambda finding: _SEVERITY_ORDER.index(severity(finding)))
    out = [f"# Penetration test report · Task #{task['id']}", '']
    if objective := _excerpt(task.get('goal'), 360):
        out += [f'**Objective:** {objective}', '']
    total = coverage['in_scope']
    out += ['## Summary', '', f'- **Confirmed findings:** {len(confirmed)}',
            f"- **Attack-surface coverage:** {coverage['tested']} of {total} exposures tested ({coverage['pct']}%)", '']
    if counts:
        out += [' · '.join(f'{level.title()} {counts[level]}' for level in _SEVERITY_ORDER if level in counts), '']
    out += ['## Findings', '']
    if not confirmed:
        out.append('_No confirmed findings._')
    for index, finding in enumerate(confirmed, start=1):
        title = _excerpt(finding.get('title'), 200) or f"Finding #{finding['id']}"
        out += [f"### {index}. [{severity(finding).upper()}] {title} (#{finding['id']})", '']
        # Worker's summary/detail up to its first line break (no character limit). A line that ends
        # with ':' introduces content on the following lines, so mark it as continued.
        detail = (finding.get('summary') or finding.get('detail') or '').strip().split('\n', 1)[0].strip()
        if detail.endswith(':'):
            detail = detail[:-1].rstrip() + '... (see the finding for full details)'
        if detail and detail != title:
            out += [detail, '']
        # The worker's proof of concept, verbatim, in a fence longer than any backtick run inside it.
        poc = str(finding.get('poc') or '').strip()
        if poc:
            fence = '`' * max(3, 1 + max((len(m) for m in re.findall(r'`+', poc)), default=0))
            out += ['**PoC:**', '', fence, poc, fence, '']
    return '\n'.join(out).rstrip() + '\n'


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
    out.append(f"- **Coverage:** {cov['tested']}/{cov['in_scope']} attack-surface exposures tested "
               f"({cov['pct']}%)")
    out.append(f"- **Findings:** {len(data['findings'])} · **Facts:** {len(data['facts'])} · "
               f"**Exposures:** {len(data['attack_surface'])}")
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

    # Attack surface
    out.append("## Attack surface")
    out.append("")
    if data["attack_surface"]:
        out.append("| Score | Method | Exposure | Type | Status | Findings |")
        out.append("|---:|---|---|---|---|---:|")
        for x in data["attack_surface"]:
            exposure = str(x["identifier"]).replace("|", "\\|")
            out.append(f"| {x['exposure_score']} | {x['method']} | `{exposure}` | {x['asset_type']} | "
                       f"{x['test_status']} | {x['findings_count']} |")
    else:
        out.append("_No attack surface recorded._")
    out.append("")

    return "\n".join(out)


def render_reports(data: dict) -> str:
    """Only the agent-synthesized per-finding reports (the 'Generate detailed reports' output)."""
    t = data["task"]
    out: list[str] = [f"# Task #{t['id']} — Detailed finding reports", ""]
    out.append(f"- **Objective:** {t.get('goal','')}")
    out.append("")
    reported = _by_severity([f for f in data["findings"]
                             if isinstance(f.get("report"), str) and f["report"].strip()])
    if not reported:
        out.append("_No generated reports yet. Use “Generate detailed reports” first._")
        return "\n".join(out)
    out.extend(render_owasp_summary(reported))
    for f in reported:
        out.append(f"## #{f['id']} — {f.get('title','(untitled)')}")
        out.append("")
        out.append(f"- **Severity:** {_sev(f)}")
        out.append(f"- **State:** {f.get('state','')}")
        if f.get('report_status') == 'stale':
            out.extend(["", "> **Report needs regeneration:** bound evidence changed after this report was written. "
                        "The text below is preserved historical content."])
        elif f.get('report_status') == 'unversioned':
            out.extend(["", "> **Report evidence version unknown:** this report has not been verified against the "
                        "current bound evidence. Regenerate it before treating it as current."])
        out.extend(["", f["report"], ""])
    return "\n".join(out)


def render(data: dict, fmt: str = "md") -> str:
    if fmt == "json":
        return render_json(data)
    if fmt == "reports":
        return render_reports(data)
    return render_markdown(data)
