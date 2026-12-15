"""Synthetic installation. No user data, external skills or networking needed."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.services import search_skills


def skill(name, body):
    return f'---\nname: {name}\n---\n{body}\n## Other tasks\n- PRIVATE_OTHER_TASK\n'


FILES = {
    'phd-radar/SKILL.md': skill('phd-radar', """## Run the radar
1. PRIVATE_PROFILE
2. Compile direct-vacancy queries. Preserve metadata.
4. Classify matching leads
6. Read each official page
8. Assess every verified result
9. Save Dashboard
## Runtime Profile
- `MatchContext` intent
## Evidence and cache
Use discovery snippets as leads. Preserve URL records.
The current page contract covers funding. Old contracts are obsolete."""),
    'phd-radar/references/v5-quality-gates.md': """## 候选核验的来源与申请入口
申请 URL 需要核验
### 单次核验补页
列表上多个博士岗位逐个辨别
## 其他
python -m example""",
    'euro-phd/SKILL.md': skill('euro-phd', """## 工作流程
2. **先定学位归属**
   - 确定目标院系
   - 在该院系查找职位
3. 找岗位 EURAXESS
4. 套磁
## 必须主动提醒的坑
- **"全奖"细节** 校方说明"""),
    'euro-phd/references/phd-guide.md': """## 不涉及的栏目
€83,000
### 岗位制（Position-based）— 先有 vacancy 再申请
| sources | university.example |
**研究所官网**
- 研究所
**大学官网**
- 招聘页面
### 其他
- 套磁""",
    'phd-compass/SKILL.md': skill('phd-compass', """## 4. Strategy by region
2. Write the **Eligibility checklist**
3. Save file"""),
    'phd-compass/references/rules.md': """## Facts and sources
- Every factual claim has a URL
- Funding stays unknown
## Eligibility, checked for every target
- **Mobility rules**""",
    'phd-compass/references/scan.md': """## 2. Open positions and programmes
- Query every relevant platform
- For programme-based systems
- Open each vacancy
## 6. Record
- PRIVATE_TRACKER""",
    'phd-compass/references/sources.md': """## Position and programme boards
| fellowship.example | world |
## Fetch notes
2026-09-01""",
    'phd-compass/references/ranking-eligibility.md': """## Rules
3. **Funding
5. **Timing""",
}


class SearchSkillsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / 'skills'
        for path, data in FILES.items():
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(data, encoding='utf-8-sig')

    def test_only_search_sections_and_approved_files_are_used(self):
        with patch.dict(os.environ, {'CODEX_HOME': str(self.root.parent)}):
            with patch.object(search_skills, '_read', wraps=search_skills._read) as read:
                manifest, rules = search_skills.load()
        opened = [c.args[0].relative_to(self.root).as_posix() for c in read.call_args_list]
        self.assertCountEqual(opened, FILES.keys())
        self.assertEqual([r['id'] for r in manifest], ['phd-radar', 'euro-phd', 'phd-compass'])
        for row in manifest:
            self.assertTrue(row['ready'])
            self.assertRegex(row['fingerprint'], '^[a-f0-9]{12}$')
            self.assertIn(row['name'], rules)
        for phrase in ('direct-vacancy', '申请 URL', '目标院系', 'university.example',
                       'Eligibility checklist', 'fellowship.example', 'Mobility rules'):
            self.assertIn(phrase, rules)
            self.assertNotIn(phrase, json.dumps(manifest, ensure_ascii=False))
        for phrase in ('PRIVATE', '€', '2026', 'python', '套磁', 'Dashboard', 'Save file'):
            self.assertNotIn(phrase, rules)
        self.assertNotIn(str(self.root), str(manifest))

    def test_reload_fingerprints_effective_rules_only(self):
        before, _ = search_skills.load(self.root)
        ref = 'phd-compass/references/scan.md'
        path = self.root / ref
        path.write_text(FILES[ref].replace('PRIVATE_TRACKER', 'CHANGED'), encoding='utf8')
        self.assertEqual(search_skills.load(self.root)[0], before)
        path.write_text(FILES[ref].replace('Open each vacancy', 'Open each new advert'), encoding='utf8')
        after, rules = search_skills.load(self.root)
        self.assertEqual(before[:2], after[:2])
        self.assertNotEqual(before[2]['fingerprint'], after[2]['fingerprint'])
        self.assertIn('Open each new advert', rules)

    def test_missing_incompatible_and_unsafe_sources_fail_closed(self):
        path = self.root / 'euro-phd/SKILL.md'
        original = FILES['euro-phd/SKILL.md']
        for data in [None, b'', b'\xff', b'x' * 65537, original.replace('name: euro-phd', 'name: other'),
                     original.replace('## 工作流程', '## Changed'),
                     original.replace('EURAXESS', 'python -m test'),
                     original.replace('EURAXESS', '套磁'),
                     original.replace('EURAXESS', 'large' * 1300)]:
            with self.subTest(size=None if data is None else len(data)):
                if data is None:
                    path.unlink()
                else:
                    path.write_bytes(data.encode('utf-8') if isinstance(data, str) else data)
                manifest, rules = search_skills.load(self.root)
                self.assertEqual([r['ready'] for r in manifest], [True, False, True])
                self.assertEqual(manifest[1]['fingerprint'], '')
                self.assertTrue(manifest[1]['message'])
                self.assertEqual(rules, '')

    def test_linked_skill_document_is_not_followed(self):
        doc = self.root / 'phd-radar/SKILL.md'
        other = self.root.parent / 'outside.md'
        doc.rename(other)
        try:
            doc.symlink_to(other)
        except OSError:  # Windows without symbolic link privilege
            doc.hardlink_to(other)
        manifest, rules = search_skills.load(self.root)
        self.assertFalse(manifest[0]['ready'])
        self.assertFalse(rules)

    def test_untrusted_relative_or_parent_paths_are_rejected(self):
        for folder in (Path('relative'), self.root / '..' / 'skills'):
            manifest, rules = search_skills.load(folder)
            self.assertFalse(any(item['ready'] for item in manifest))
            self.assertFalse(rules)
