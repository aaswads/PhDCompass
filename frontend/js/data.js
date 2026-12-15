import { S, h, icon, api, post, toast, modal, closeModal, refresh, btn, empty, heading, select } from './core.js'
import {sourceText} from './fields.js'

// Keep a preview and the exact file it describes together until its dialog is closed.
const previews = new WeakMap()
let busy = false

function timestamp(iso) {
  const date = new Date(iso)
  return Number.isNaN(+date) ? h(iso) : h(date.toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'
  }))
}

function size(bytes) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

function download(format, label) {
  return `<a href="/api/export/${format}" download class="dc-file">${icon('download', 16)}${label}</a>`
}

function batches() {
  if (!S.batches.length) return empty('暂无导入记录', '确认导入后，这里会保存每个批次的结果。')
  return `<div class="table-wrap dc-scroll"><table>
    <thead><tr><th>批次</th><th>文件</th><th>导入时间</th><th>新增</th><th>更新</th><th>重复</th><th>跳过</th><th>详情</th></tr></thead>
    <tbody>${S.batches.map(({id, filename, created_at, report: r}) => `<tr>
      <td>#${h(id)}</td><td class="dc-name">${h(filename)}</td><td>${timestamp(created_at)}</td>
      <td>${h(r.new)}</td><td>${h(r.updated)}</td><td>${h(r.duplicate)}</td><td>${h(r.skipped)}</td>
      <td>${btn('data-report', '报告', 'eye', 'ghost', `data-id="${h(id)}"`)}</td>
    </tr>`).join('')}</tbody></table></div>`
}

function backups() {
  if (!S.backups.length) return ''
  return `<div class="dc-scroll">${S.backups.map(({name, size: bytes}, index) => `
    <div class="dc-backup">
      <span class="dc-name">${h(name)}</span><span class="small muted">${size(bytes)}</span>
      ${btn('data-restore', '恢复', 'restore', 'ghost', `data-index="${index}"`)}
    </div>`).join('')}</div>`
}

export function dataPage() {
  return `${heading('数据中心', '从 Excel 更新岗位，导出筛选结果或备份整个工作台。')}
  <div class="stack">
    <div class="dc-grid">
      <section class="dc-box">
        <h2 class="row">${icon('file-spreadsheet', 21)}导入岗位</h2>
        <p class="muted small">选择 .xlsx 文件，先核对字段和疑似重复项。原表保持不变。</p>
        <input id="dc-file" aria-label="选择岗位工作簿" type="file" accept=".xlsx">
        <div class="row">${btn('data-preview', '预览导入', 'upload', 'primary')}
          <span class="small muted">保留人工筛选、标签和备注</span>
        </div>
        <p class="dc-error" id="dc-file-error" role="alert"></p>
      </section>
      <section class="dc-box">
        <h2 class="row">${icon('download', 21)}导出数据</h2>
        <div>
          <p class="small muted">XLSX 和 JSON 包含历史记录，CSV 仅含岗位。</p>
          <div class="dc-files">${download('xlsx', 'XLSX')}${download('csv', 'CSV')}${download('json', 'JSON')}</div>
        </div>
        <div>
          <p class="small muted">下一轮检索可用的偏好文件</p>
          <div class="dc-files">${download('profile', '偏好配置 JSON')}${download('report', '偏好报告 Markdown')}</div>
        </div>
      </section>
    </div>
    <section class="dc-box">
      <h2 class="row">${icon('file-text', 21)}导入记录</h2>
      ${batches()}
    </section>
    <section class="dc-box">
      <div class="spread dc-head">
        <h2 class="row">${icon('database', 21)}本地备份</h2>
        ${btn('data-backup', '创建备份', 'database-export')}
      </div>
      <p class="muted small">备份保存在项目的 backups 文件夹，包含全部岗位、设置、材料附件、沟通记录和提醒。请妥善保管。恢复前会自动备份当前数据库。</p>
      ${backups()}
    </section>
  </div>`
}

function summary(r) {
  const counts = [['new','新增'], ['updated','更新'], ['duplicate','重复'], ['skipped','跳过']]
  const sheets = Object.entries(r.sheets || {}).map(([name, count]) => `${h(name)} ${h(count)} 条`)
  return `<div class="dc-counts">
      ${counts.map(([key, label]) => `<span>${label} <b>${h(r[key])}</b></span>`).join('')}
      ${r.conflicts?.length ? `<span>疑似重复 <b>${r.conflicts.length}</b></span>` : ''}
    </div>
    <div class="small muted">
      <div>共 ${h(r.total)} 条明细${sheets.length ? '　' + sheets.join(' · ') : ''}</div>
      ${r.ignored?.length ? `<div>未读取工作表　${h(r.ignored.join('、'))}</div>` : ''}
    </div>
    ${r.warnings?.length ? `<details class="dc-details" open>
      <summary>${r.warnings.length} 条提示</summary>
      <div class="dc-warnings small">${r.warnings.map(w => `<div>${h(w)}</div>`).join('')}</div>
    </details>` : ''}`
}

function report(batch) {
  const r = batch.report
  const fields = Object.entries(r.mapping || {}).filter(([, value]) => value)
  const choices = Object.entries(r.choices || {})
  modal('导入报告', `<div class="stack">
    <div class="dc-name"><strong>批次 #${h(batch.id)}　${h(batch.filename)}</strong>
      <div class="small muted">${timestamp(batch.created_at)}</div>
    </div>
    ${summary(r)}
    ${choices.length ? `<details class="dc-details"><summary>重复项处理</summary>
      ${choices.map(([key, value]) => `<div>${h(key)}　${value === 'skip' ? '跳过' : value === 'new' ? '新增' : '合并到 #' + h(value)}</div>`).join('')}
    </details>` : ''}
    ${fields.length ? `<details class="dc-details"><summary>字段映射</summary>
      <div class="dc-report-map">${fields.map(([key, col]) => `<span>${h(col)}</span><span class="muted">${h(r.fields?.[key] || key)}</span>`).join('')}</div>
    </details>` : ''}
    ${r.sha256 ? `<div class="small muted dc-name">原文件 SHA-256<br>${h(r.sha256)}</div>` : ''}
  </div>`)
}

function mapFields(r) {
  const headers = [['', '不指定列'], ...r.headers.map(header => [header, header])]
  return `<details class="dc-details" ${!r.samples.length ? 'open' : ''}>
    <summary>核对与调整字段映射</summary>
    <p class="small muted">未指定名称时取描述首行。学校中的 QS、所在地区中的国家会自动提取。其余原始列仍会保留。</p>
    <div class="dc-fields">
      ${Object.entries(r.fields).map(([key, label]) => `<label class="small">${h(label)}
        ${select(`dc-field-${key}`, headers, r.mapping[key], `data-field="${key}"`)}
      </label>`).join('')}
    </div>
    ${btn('data-remap', '按映射重新预览', 'eye')}
  </details>`
}

function conflictCard({key, title, school, url, candidates, sibling}, index) {
  const options = [['', '选择处理方式'], ['new', '作为独立岗位新增'], ['skip', '跳过这条记录'],
    ...candidates.map(c => [String(c.id), [`合并到 #${c.id}`,sourceText(c.title)].filter(Boolean).join(' · ')])]
  return `<div class="dc-conflict">
    <div class="small muted">${h(key)}　${h(sourceText(school))}</div>
    <strong>${h(sourceText(title))}</strong>
    ${sibling ? `<p class="small">与 ${h(sibling.key)} ${h(sourceText(sibling.title))} 共用岗位编号。</p>` : ''}
    <details><summary class="small">查看对照</summary>
      ${url?`<p class="small muted">导入链接　${h(url)}</p>`:''}
      ${candidates.map(c => `<div class="small">#${h(c.id)}　${h(sourceText(c.school))}　${h(sourceText(c.title))}
        <p class="muted">${h(c.url)}</p></div>`).join('')}
    </details>
    ${select(`dc-choice-${index}`, options, '', `required aria-label="处理第 ${index + 1} 条疑似重复" data-choice="${h(key)}"`)}
  </div>`
}

function preview(file, result, overrides) {
  const r = result
  const samples = r.samples.length ? `<div class="table-wrap">
      <table><thead><tr><th>位置</th><th>学校</th><th>岗位名称</th><th>匹配度</th><th>截止日期</th></tr></thead>
      <tbody>${r.samples.map(s => `<tr>
        <td>${h(s.sheet)}!${h(s.row)}</td>
        <td class="dc-name">${h(sourceText(s.school))}</td>
        <td class="dc-name">${h(sourceText(s.title))}</td>
        <td>${h(sourceText(s.score))}</td>
        <td>${h(sourceText(s.deadline))}</td></tr>`).join('')}
      </tbody></table></div>` : ''
  modal('导入预览', `<div class="stack" id="dc-preview">
    <div class="dc-name"><strong>${h(file.name)}</strong>　${size(file.size)}</div>
    ${summary(r)}
    ${mapFields(r)}
    ${samples ? `<section><h3>前 ${r.samples.length} 条有效记录</h3>${samples}</section>` : ''}
    ${r.conflicts.length ? `<section>
      <h3>疑似重复岗位</h3>
      <p class="small muted">共用招生链接的不同课题可分别新增。确认合并会更新来源字段，保留人工记录。</p>
      ${r.conflicts.map(conflictCard).join('')}
    </section>` : ''}
    <p class="dc-error" id="dc-preview-error" role="alert"></p>
    <div class="dc-footer">
      ${btn('data-cancel', '取消', '', 'ghost')}
      ${r.samples.length ? btn('data-commit', '确认导入', 'check', 'primary') : ''}
    </div>
  </div>`, true)
  previews.set(document.getElementById('dc-preview'), {file, overrides, result})
}

async function upload(action, el) {
  const dialog = document.querySelector('dialog[open] #dc-preview')
  const previous = previews.get(dialog)
  const file = previous?.file || document.getElementById('dc-file')?.files?.[0]
  if (!file || !/\.xlsx$/i.test(file.name)) throw new Error('请先选择一个 .xlsx 工作簿')
  const mapping = {...previous?.overrides}
  const choices = {}
  let remapped = false
  if (previous) {
    for (const field of dialog.querySelectorAll('select[data-field]')) {
      const key = field.dataset.field
      if (previous.result.mapping[key] !== field.value) {
        mapping[key] = field.value
        remapped = true
      }
    }
  }
  // A revised mapping needs a fresh preview. Never reuse choices made for other rows.
  const commit = action === 'data-commit' && previous && !remapped
  if (commit) {
    for (const field of dialog.querySelectorAll('select[data-choice]')) {
      if (!field.reportValidity()) return
      choices[field.dataset.choice] = field.value
    }
  }
  const body = new FormData()
  body.append('file', file)
  body.append('mapping', JSON.stringify(mapping))
  body.append('choices', JSON.stringify(choices))
  body.append('commit', commit ? 'true' : 'false')
  const result = await api('/api/import', {method: 'POST', body})
  if (commit) {
    closeModal()
    await refresh()
    const batch = S.batches.find(b => b.id === result.batch_id)
    if (batch) report(batch)
    toast(`导入完成，新增 ${result.new} 条，更新 ${result.updated} 条`)
  } else if (el.isConnected && (!dialog || dialog.closest('dialog')?.open !== false)) {
    if (previous) closeModal()
    preview(file, result, mapping)
    if (remapped) toast('已按新映射刷新预览，请确认结果')
  }
}

export async function dataAction(action, el) {
  if (busy) return
  if (action === 'data-cancel') return closeModal()
  if (action === 'data-report') return report(S.batches.find(b => String(b.id) === el.dataset.id))
  const backup = S.backups[Number(el.dataset.index)]
  if (action === 'data-restore') {
    modal('恢复本地备份', `<div class="stack">
      <p class="dc-name">${h(backup.name)}</p>
      <p>此操作会替换当前的岗位、筛选记录、设置、材料附件、联系资料和提醒。恢复前会保留一份当前数据库的备份。</p>
      <p class="dc-error" role="alert"></p>
      <div class="dc-footer">
        ${btn('data-cancel', '取消', '', 'ghost')}
        ${btn('data-restore-confirm', '确认恢复', 'restore', 'danger', `data-index="${Number(el.dataset.index)}"`)}
      </div>
    </div>`)
    return
  }
  busy = true
  const oldLabel = el.innerHTML
  el.disabled = true
  el.setAttribute('aria-busy', 'true')
  el.textContent = '处理中…'
  const feedback = document.querySelector('dialog[open] .dc-error') || document.getElementById('dc-file-error')
  if (feedback) feedback.textContent = ''
  try {
    if (action === 'data-backup') {
      await post('/api/backup', {})
      await refresh()
      toast('已创建本地备份')
    } else if (action === 'data-restore-confirm') {
      await post('/api/restore', {name: backup.name, confirm: true})
        S.workJob=null
      closeModal()
      await refresh()
      toast('已恢复备份，原数据库已另存')
    } else {
      await upload(action, el)
    }
  } catch (error) {
    if (feedback?.isConnected) feedback.textContent = error.message
    toast(error.message)
  } finally {
    busy = false
    if (el.isConnected) {
      el.disabled = false
      el.removeAttribute('aria-busy')
      el.innerHTML = oldLabel
    }
  }
}
