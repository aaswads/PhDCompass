"""Read the installed skills' public search guidance, never their data or scripts.

Only the manifest is suitable for persistent storage. Treat the returned excerpts
as reference material within the workbench's existing read-only search contract.
"""
from hashlib import sha256
import os
from pathlib import Path
import re
import stat


_FILE_LIMIT = 64 * 1024
_EXCERPT_LIMIT = 5600  # characters per skill, including its selected references


def _read(path):
    # Check components before descending, including Windows junctions. No path
    # comes from a browser, candidate, front matter or Markdown link.
    if not path.is_absolute() or '..' in path.parts or path.drive.startswith('\\\\'):
        raise ValueError
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _FILE_LIMIT:
        raise ValueError
    with path.open('rb') as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError
        data = stream.read(_FILE_LIMIT + 1)
    if len(data) > _FILE_LIMIT or b'\0' in data:
        raise ValueError
    return data.decode('utf-8-sig').splitlines()


def _section(lines, heading, *prefixes):
    """Only accept the expected heading and explicitly selected rule lines."""
    if lines.count(heading) != 1:
        raise ValueError
    found = []
    for line in lines[lines.index(heading) + 1:]:
        if line.startswith('#'):
            break
        if line.lstrip().startswith(('```', '~~~')):
            raise ValueError
        if line.strip().startswith(prefixes):
            found.append(line.strip())
    if not all(any(line.startswith(prefix) for line in found) for prefix in prefixes):
        raise ValueError
    return found


def _radar(skill, gates):
    # Omit the standalone tool's budget, output, cache and file-bridge steps.
    plan = _section(skill, '## Run the radar', '2. Compile', '4. Classify', '6. Read', '8. Assess')
    rules = [line.partition('. Preserve')[0] + '.' if line.startswith('2. Compile') else line for line in plan]
    rules += _section(skill, '## Runtime Profile', '- `MatchContext`')
    evidence = _section(skill, '## Evidence and cache', 'Use discovery snippets', 'The current page contract')
    rules += [line.partition(' Preserve URL')[0].partition(' Old contracts')[0] for line in evidence]
    source = _section(gates, '## 候选核验的来源与申请入口', '申请 URL 需要')
    rules.append(source[0].partition('`candidate.source_provenance`')[0])
    rules += _section(gates, '### 单次核验补页', '列表上多个博士岗位')
    return rules


def _euro(skill, guide):
    rules = _section(skill, '## 工作流程', '2. **先定学位归属', '- 确定目标院系',
                     '- 在该院系', '3. 找岗位')
    rules += _section(skill, '## 必须主动提醒的坑', '- **"全奖"细节')
    rules += _section(guide, '### 岗位制（Position-based）— 先有 vacancy 再申请',
                      '| ', '**研究所官网**', '**大学官网**', '- ')
    return rules


def _compass(skill, principles, scan, sources, ranking):
    rules = _section(skill, '## 4. Strategy by region', '2. Write the **Eligibility checklist**')
    rules += _section(principles, '## Facts and sources', '- Every factual claim', '- Funding stays')
    rules += _section(principles, '## Eligibility, checked for every target', '- **')
    rules += _section(scan, '## 2. Open positions and programmes',
                      '- Query every', '- For programme-based', '- Open each')
    rules += _section(sources, '## Position and programme boards', '| ')
    rules += _section(ranking, '## Rules', '3. **Funding', '5. **Timing')
    return rules


_SKILLS = (
    ('phd-radar', 'PhD Radar', _radar, ('v5-quality-gates',)),
    ('euro-phd', 'Euro PhD', _euro, ('phd-guide',)),
    ('phd-compass', 'PhD Compass', _compass, ('rules', 'scan', 'sources', 'ranking-eligibility')),
)


def load(root=None):
    """Return (manifest, rules). An explicit root is the skills directory."""
    if root is None:
        root = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'skills'
    manifest, blocks = [], []
    for key, name, extract, refs in _SKILLS:
        paths = ['SKILL.md', *(f'references/{ref}.md' for ref in refs)]
        entry = dict(id=key, name=name, files=paths, ready=False, fingerprint='', message='')
        manifest.append(entry)
        try:
            folder = Path(root) / key
            skill = _read(folder / paths[0])
            if not skill or skill[0] != '---' or f'name: {key}' not in skill[1:skill.index('---', 1)]:
                raise ValueError
            lines = extract(skill, *(_read(folder / file) for file in paths[1:]))
            excerpt = '\n'.join(lines)
            if len(excerpt) > _EXCERPT_LIMIT or re.search(
                    r'(?i)\b(?:powershell|cmd\.exe|python3?|dashboard)\b|save file|'
                    r'套磁|登录|档案|[€£$]\s*\d|20\d\d[-/年]', excerpt):
                raise ValueError
        except FileNotFoundError:
            entry['message'] = '未安装或缺少检索规则文件'
        except OSError:
            entry['message'] = '无法读取本机技能文件'
        except ValueError:
            entry['message'] = '技能路径、文件大小或检索规则格式不符合要求'
        else:
            block = f'[{name}]\n{excerpt}'
            entry.update(ready=True, fingerprint=sha256(block.encode('utf-8')).hexdigest()[:12])
            blocks.append(block)
    return manifest, '\n\n'.join(blocks) if len(blocks) == len(_SKILLS) else ''
