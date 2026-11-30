"""OWASP classification: skill packaging and the category table read from report text (no DB)."""
import unittest
from pathlib import Path

from dream import report, skillkit
from dream.tools.reporter import ReportInput

SKILLS = Path(__file__).resolve().parents[1] / 'skills'

NAMES = {'A01': 'Broken Access Control', 'A05': 'Injection', 'A07': 'Authentication Failures'}


def finding(fid, severity, code=None, state='confirmed'):
    body = f'## 1. Overview\n**OWASP Category:** {code}:2025 – {NAMES[code]}\n\nText {fid}' if code \
        else f'## 1. Overview\nText {fid}'
    return {'id': fid, 'title': f'Finding {fid}', 'severity': severity, 'state': state,
            'report': body, 'report_status': 'current'}


class OwaspSkillTests(unittest.TestCase):
    def test_skill_is_knowledge_only_with_short_references_and_no_cwe(self):
        skill = {s.name: s for s in skillkit.load_dir(str(SKILLS))}['owasp-top10-2025']
        self.assertTrue(skill.knowledge_only)
        self.assertEqual(skillkit.visible_for('reporter'), ['owasp-top10-2025'])
        self.assertIn('**OWASP Category:**', skill.body)
        refs = sorted((Path(skill.directory) / 'references').glob('A*.md'))
        self.assertEqual(len(refs), 10)
        for ref in refs:
            text = ref.read_text(encoding='utf-8')
            self.assertLess(len(text.split()), 120, ref)
            self.assertNotIn('CWE', text, ref)
        self.assertFalse({s.name: s for s in skillkit.load_dir(str(SKILLS))}['web-exploit'].knowledge_only)

    def test_category_is_not_a_tool_or_storage_field(self):
        self.assertNotIn('owasp_category', ReportInput.model_fields)


class OwaspRenderTests(unittest.TestCase):
    def data(self, findings):
        return {'task': {'id': 7, 'goal': 'g', 'status': 'done', 'round_no': 1},
                'coverage': {'tested': 1, 'in_scope': 2, 'pct': 50},
                'goals': [], 'facts': [], 'attack_surface': [], 'findings': findings}

    def test_category_is_read_from_report_text(self):
        self.assertEqual(report.owasp_category(finding(1, 'high', 'A05')), ('A05', 'A05:2025 – Injection'))
        self.assertIsNone(report.owasp_category(finding(1, 'high')))
        self.assertIsNone(report.owasp_category({'report': None}))

    def test_table_lists_only_occurring_categories_counted_by_severity(self):
        findings = [finding(1, 'low', 'A05'), finding(2, 'critical', 'A01'), finding(3, 'high', 'A05'),
                    finding(4, 'medium'), finding(5, 'high', 'A07', state='dismissed')]
        md = '\n'.join(report.render_owasp_summary(findings))
        self.assertIn('| OWASP 2025 | Critical | High | Medium | Low | Total |', md)
        self.assertIn('| A01:2025 – Broken Access Control | 1 | 0 | 0 | 0 | 1 |', md)
        self.assertIn('| A05:2025 – Injection | 0 | 1 | 0 | 1 | 2 |', md)
        self.assertIn('| Unclassified | 0 | 0 | 1 | 0 | 1 |', md)
        self.assertIn('| **Total** | 1 | 1 | 1 | 1 | 4 |', md)
        self.assertNotIn('A07', md)          # dismissed findings are not counted
        self.assertNotIn('A03', md)          # categories with no finding are not listed
        self.assertLess(md.index('A01:2025'), md.index('A05:2025'))

    def test_only_generated_reports_get_table_and_severity_order(self):
        findings = [finding(1, 'low', 'A01'), finding(2, 'critical', 'A07'), finding(3, 'high')]
        for f in findings:
            f['source_intent'] = 'secret intent text'
        md = report.render_reports(self.data(findings))
        self.assertLess(md.index('## Category summary'), md.index('#2 — Finding 2'))
        self.assertLess(md.index('#2 — Finding 2'), md.index('#3 — Finding 3'))
        self.assertLess(md.index('#3 — Finding 3'), md.index('#1 — Finding 1'))
        self.assertEqual(md.count('**OWASP Category:** A07:2025'), 1)   # only the agent's own line
        self.assertNotIn('From intent', md)
        # Summary preview and Full Markdown keep their original output.
        full = report.render_markdown(self.data(findings))
        self.assertNotIn('Category summary', full)
        self.assertIn('- **From intent:** secret intent text', full)
        self.assertLess(full.index('#1 — Finding 1'), full.index('#2 — Finding 2'))
        summary = report.render_summary({'id': 7, 'goal': 'g'}, {'tested': 1, 'in_scope': 2, 'pct': 50}, findings)
        self.assertNotIn('Category summary', summary)
        self.assertNotIn('OWASP', summary)


if __name__ == '__main__':
    unittest.main()
