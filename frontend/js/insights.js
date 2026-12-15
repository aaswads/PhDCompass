import {$, S, h, icon, btn, heading, goBtn, modal, closeModal, toast, configure, refresh, profile} from './core.js'
import {learning} from './learning.js'
import {sourceText} from './fields.js'

const fields = [
  ['interests','明确的研究兴趣','想优先检索的方向或关键词，可用逗号或换行分隔'],
  ['avoid','降低优先级','希望减少的关键词，仍可保留少量探索机会'],
  ['hard','硬性申请条件','下一轮检索必须满足的要求'],
  ['soft','软性偏好','条件相近时，哪些因素会让你优先考虑？']
]
const dimensions = ['研究方向','研究方法','应用场景','职业发展','岗位属性','学校','排名','国家及地区','资助类型','数据来源']
const percent = v => v == null ? '' : Math.round(100*v) + '%'
const countWithRate = (count,rate) => count+' 个'+(rate==null?'':'（'+percent(rate)+'）')
const grade = v => v == null ? '' : (v > 0 ? '+' : '') + Number(v.toFixed(2))
const pageSize = 10
let dimension = dimensions[0]
let page = 0

function overview(p) {
  const metrics = [['初筛评价 / 曝光',p.evaluated+' / '+p.exposed],['初筛保留',countWithRate(p.shortlisted,p.shortlist_rate)],['成对比较',p.comparison.pairs+' 对'],['已投跟进',p.applications.active_submitted+' 个']]
  const comp=p.comparison
  return `<section class="pf-overview">
    <dl class="pf-metrics">${metrics.map(([title,val])=>`<div><dt>${title}</dt><dd>${h(val)}</dd></div>`).join('')}</dl>
    <details class="pf-notes"><summary>统计说明与样本量</summary><div class="pf-signals small muted">
      <div>研究兴趣样本 ${p.samples} 个 · ${h(p.confidence)}。初筛心动 ${p.favorites} 个。</div>
      <div>${comp.decisive} 对分出胜负，${comp.ties} 对平手，${comp.passes} 对跳过，${comp.neither} 对双弃。</div>
      <div>含归档的已投及后续状态共 ${p.applications.submitted} 个，单独统计。</div>
    </div>
    <div class="spread pf-guide">
      <span>${comp.unexplained_neither?`${comp.unexplained_neither} 对双弃未填写原因，保留其原有初筛评价。`:''}比较专轮不计算初筛保留率，申请进度不计入兴趣分。</span>
      ${btn('prefs-help','统计口径','info-circle','ghost')}
    </div></details></section>`
}

function table(p) {
  const groups = [...new Set([...dimensions,...p.rows.map(r=>r.dimension)])]
  const rows = p.rows.filter(r=>r.dimension === dimension &&
    (!['资助类型','排名','学校','国家及地区'].includes(dimension) || sourceText(r.name)===r.name))
  const max = Math.max(1,...rows.map(r=>r.total))
  const pages = Math.ceil(rows.length/pageSize)
  page = Math.max(0, Math.min(page, pages-1))
  const visible = rows.slice(page*pageSize, (page+1)*pageSize)
  const tabs = groups.map(label=>btn('prefs-filter',label,'','ghost',
    `aria-pressed="${label===dimension}" data-name="${h(label)}"`)).join('')
  const body = visible.map(r=>`<tr>
    <td><button type="button" class="pf-link" data-act="prefs-detail" data-index="${p.rows.indexOf(r)}">${h(r.name)}${icon('chevron-right',15)}</button></td>
    <td><span class="pf-count"><span><i style="width:${100*r.total/max}%"></i></span>${r.total}</span></td>
    <td>${r.exposed}</td><td>${r.evaluated}</td>
    <td>${r.shortlisted}${r.evaluated ? ` <small>${percent(r.shortlist_rate)}</small>` : ''}</td>
    <td>${r.favorites}${r.evaluated ? ` <small>${percent(r.favorite_rate)}</small>` : ''}</td>
    <td>${r.rejected}</td><td>${r.samples}</td>
    <td><span class="${r.score>0?'pf-plus':r.score<0?'red':'muted'}">${grade(r.score)}</span>
      <small>${h(r.confidence)}</small></td></tr>`).join('')
  return `<div class="pf-table-head"><div class="spread"><h2>偏好分布</h2>
      <span class="muted small">点击名称查看评价依据</span></div>
      <div class="pf-tabs" role="group" aria-label="分析维度">${tabs}</div></div>
    ${rows.length ? `<div class="table-wrap"><table class="pf-table" aria-label="${h(dimension)}统计">
      <thead><tr><th>${h(dimension)}</th><th>岗位数</th><th>曝光</th><th>初筛</th><th>初筛保留</th><th>心动</th><th>拒绝</th><th>样本</th><th>得分<span>及可信程度</span></th></tr></thead>
      <tbody>${body}</tbody></table></div>` : '<p class="muted pad">目前没有这个维度的数据。</p>'}
    ${pages > 1 ? `<div class="row pf-pager">${btn('prefs-prev','上一页','','',page===0?'disabled':'')}
      <span>第 ${page+1} / ${pages} 页</span>${btn('prefs-next','下一页','','',page===pages-1?'disabled':'')}</div>` : ''}`
}

function reasonBars(reasons) {
  const entries = Object.entries(reasons)
  const max = Math.max(1,...entries.map(([,n])=>n))
  return entries.map(([reason,n])=>`<div class="pf-reason"><span>${h(reason)}</span>
    <span class="pf-line"><i style="width:${100*n/max}%"></i></span><strong>${n}</strong></div>`).join('')
}

function nextSearch(p) {
  const [core,related,explore] = p.strategy
  const terms = [['增加检索',p.suggest_increase.join('、')],['降低优先级',p.suggest_decrease.join('、')],
                 ['硬性条件',p.explicit.hard],['软性偏好',p.explicit.soft]]
  return `<section class="panel pad stack">
    <div class="spread"><h2>下一轮检索建议</h2>${goBtn('settings','调整偏好','settings','ghost')}</div>
    <div class="pf-split">
      <div><div class="pf-ratio">${p.strategy.map(n=>`<span style="width:${n}%"></span>`).join('')}</div>
        <div class="pf-key">${[['核心',core],['相邻',related],['探索',explore]].map(([label,n])=>
          `<span>${label} <b>${n}%</b></span>`).join('')}</div>
        <p class="small muted">检索时优先满足硬性条件。即使某个方向暂时得分偏低，仍可保留探索机会。</p>
      </div>
      <dl class="pf-terms">${terms.map(([key,text])=>`<dt>${key}</dt><dd>${h(text)}</dd>`).join('')}</dl>
    </div>
    ${p.combinations?.length?`<div class="small"><h3>优先尝试的组合</h3>
      <ul>${p.combinations.map(c=>`<li>${h(c.terms.join(' × '))} · 正反馈 ${c.positive} / ${c.samples} · 心动 ${c.favorites} 个</li>`).join('')}</ul>
      <p class="muted">按同时包含两个标签的岗位统计。只作为检索建议，保留单项和探索机会。</p></div>`:''}
    <details><summary>查看自动建议的依据 · ${p.keyword_evidence.length} 条</summary>
      <p class="small muted">同一方向至少 ${p.min_keyword_samples} 份有效反馈，其中至少三分之二方向一致，初筛及明确修正的均分同向。降低优先级还需至少 3 份明确的相关原因。</p>
      <ul>${p.keyword_evidence.map(r=>`<li>${h(r.name)} · ${r.action==='increase'?'正反馈 '+r.positive:'负反馈 '+r.negative} / ${r.samples} · ${h(r.dimension)}</li>`).join('')}</ul>
    </details></section>`
}

function evidence(p) {
  if (!p.evaluated) return ''
  return `<div class="pf-split">
    <section class="panel pad"><h2>拒绝原因</h2>
      <p class="small muted">同一岗位可选择多个原因，每个原因只计一次。</p>
      ${reasonBars(p.reasons) || '<p class="muted">暂无原因记录。</p>'}
    </section>
    ${S.settings.blind?'':`<section class="panel pad"><h2>AI 推荐偏差</h2>
      <p class="small muted">高分为 8 分及以上，低分为 6 分及以下。</p>
      ${p.bias.length ? `<ul>${p.bias.map(text=>`<li>${h(text)}</li>`).join('')}</ul>` :
        '<p class="muted">当前样本尚未显示明显偏差。</p>'}
    </section>`}
  </div>`
}

// The axes, data and accessible descriptions are generated locally from actual observations.
function charts(p) {
  const scored = S.settings.blind ? [] : S.jobs.filter(j => j.score != null && j.interest != null)
  const rounds = p.trends?.rounds?.filter(r=>Number.isFinite(r.rate)) ??
    p.rounds.filter(r=>r.evaluated).map(r=>({...r,rate:r.shortlisted/r.evaluated,kept:r.shortlisted}))
  if (rounds.length < 2 && scored.length < 3) return ''
  const chart = (title,description,marks,ticks,top,mid)=>`
    <section class="panel pad"><h2>${title}</h2><p class="muted small">${description}</p>
    <svg class="pf-chart" role="img" aria-label="${title}" viewBox="0 0 410 166">
      <path d="M43 14H373 M43 74H373 M43 134H373"/>
      <g text-anchor="end"><text x="34" y="18">${top}</text><text x="34" y="78">${mid}</text><text x="34" y="138">0</text></g>
      ${marks}<g text-anchor="middle">${ticks}</g></svg></section>`
  let trend = '', scatter = ''
  if (rounds.length >= 2) {
    const points = rounds.map((r,i)=>({x:43+330*i/(rounds.length-1),y:134-120*r.rate,
      label:'第 '+h(r.round_id)+' 轮', values:h(r.kept)+' / '+h(r.evaluated)}))
    const line = `<polyline points="${points.map(q=>q.x+','+q.y).join(' ')}"/>` + points.map(q=>
      `<circle class="pf-datum" cx="${q.x}" cy="${q.y}" r="4"><title>${q.label}保留 ${q.values}</title></circle>`).join('')
    const ticks = points.filter((q,i)=>i%Math.ceil(points.length/5)===0)
      .map(q=>`<text x="${q.x}" y="156">${q.label}</text>`).join('')
    const min = p.trends?.min_samples || 1
    trend = chart('各轮初筛保留率',`共 ${rounds.length} 轮，每轮至少有 ${h(min)} 个已初筛岗位。`,line,ticks,'100%','50%')
  }
  if (scored.length >= 3) {
    const marks = scored.map(j=>`<circle cx="${43+33*j.score}" cy="${134-12*j.interest}" r="4" opacity=".65">
      <title>${h(j.title)} · AI ${j.score} · 兴趣 ${j.interest}</title></circle>`).join('')
    const ticks = [0,2,4,6,8,10].map(n=>`<text x="${43+33*n}" y="156">${n}</text>`).join('')
    scatter = chart('AI 匹配度与个人兴趣',`横轴为 AI 匹配度，纵轴为个人兴趣。共 ${scored.length} 个岗位。`,marks,ticks,10,5)
  }
  return `<div class="pf-split">${trend}${scatter}</div>`
}

export async function insightsPage() {
  const p = await profile()
  return heading('偏好分析','根据初筛和比较结果调整检索方向',
    `<a class="button" href="/api/export/profile" download>${icon('download')} JSON</a>
     <a class="button primary" href="/api/export/report" download>${icon('download')} 导出报告</a>`) +
    `<div class="stack pf-page">${overview(p)}${charts(p)}${learning(p)}
      <section class="panel" id="pf-breakdown">${table(p)}</section>
      ${evidence(p)}${nextSearch(p)}</div>`
}

function showRow(r) {
  modal(r.name,`<div class="stack pf-page">
    <div>${h(r.dimension)} · 共 ${r.total} 个岗位，已曝光 ${r.exposed} 个，已评价 ${r.evaluated} 个。
      <p>有效样本 ${r.samples} 个，${r.score==null?'数据不足，暂不计算偏好分。':`加权均分 ${grade(r.score)}，可信程度为「${r.confidence}」。`}</p></div>
    <dl class="pf-terms"><dt>待选</dt><dd>${countWithRate(r.shortlisted,r.shortlist_rate)}</dd>
      <dt>心动</dt><dd>${countWithRate(r.favorites,r.favorite_rate)}</dd>
      <dt>拒绝</dt><dd>${r.rejected} 个</dd><dt>比较胜出</dt><dd>${r.wins} 个岗位</dd>
      <dt>跨标签比较</dt><dd>${r.comparison.cross_wins} 胜 / ${r.comparison.cross_decisive} 对有胜负的组合</dd>
      <dt>得分组成</dt><dd>${r.base_score==null?'样本不足':`基础 ${grade(r.base_score)}，比较加分 ${grade(r.comparison_bonus)}`}</dd>
      <dt>已投及后续</dt><dd>${r.submitted} 个，含归档</dd>
      ${S.settings.blind?'':`<dt>高分被拒</dt><dd>${r.high_rejected} / ${r.high}</dd>
      <dt>低分心动</dt><dd>${r.low_favorites} / ${r.low}</dd>`}</dl>
    <div><h3>拒绝原因</h3>${reasonBars(r.reasons)||'<p class="muted">暂无原因记录。</p>'}</div>
    ${btn('prefs-edit','修正检索偏好','pencil','','data-name="'+h(r.name)+'"')}</div>`)
}

function explicitInputs() {
  return `<div class="pf-inputs">${fields.map(([key,label,hint])=>
    `<label>${label}<textarea name="${key}" rows="3" maxlength="5000" placeholder="${hint}">${h(S.settings.explicit[key])}</textarea></label>`).join('')}</div>`
}

const weights = [['keep','进入待选'],['favorite','标记心动'],['reject','不感兴趣'],['win','比较胜出']]
function proportions(key,title,labels) {
  return `<section class="panel pad stack"><h2>${title}</h2>
    <div class="pf-triplet">${labels.map((label,i)=>`
      <label>${label} (%)<input type="number" required name="${key}" min="0" max="100" step="1"
        value="${S.settings[key][i]}" data-ratio="${key}"></label>`).join('')}</div>
    <span class="muted small" id="pf-total-${key}" aria-live="polite">合计 100%</span></section>`
}

export function settingsPage() {
  const {theme} = S.settings
  return heading('系统设置','调整本机显示、筛选权重和下一轮检索偏好。') + `
    <div class="pf-page stack" id="pf-form">
      <section class="panel pad spread">
        <h2>显示主题</h2>
        <div class="row">${[['light','浅色','sun'],['dark','深色','moon']].map(([value,label,symbol])=>
          `<label class="pf-theme"><input name="theme" type="radio" value="${value}" ${theme===value?'checked':''}>
          ${icon(symbol)}${label}</label>`).join('')}</div></section>
      <section class="panel pad stack">
        <div><h2>检索偏好</h2><p class="muted small">明确设置优先于学习结果。硬性条件会随偏好报告导出，供下一轮检索使用。</p></div>
        ${explicitInputs()}</section>
      <div class="pf-split">
        ${proportions('priority','申请优先级权重',['个人兴趣','AI 匹配度','截止紧迫度'])}
        ${proportions('strategy','检索方向比例',['核心','相邻','探索'])}
      </div>
      <section class="panel pad stack"><div><h2>偏好学习权重</h2>
        <p class="muted small">已心动的岗位不重复计入待选分。跳过不参与评分，权重固定为 0。</p></div>
        <div class="pf-weights">${weights.map(([key,label])=>`
          <label>${label}<input name="${key}" type="number" required min="-100" max="100" step="any"
            value="${S.settings.weights[key]}"></label>`).join('')}</div>
      </section>
      <div class="row pf-save">${btn('prefs-cancel','放弃更改','','ghost')}${btn('prefs-save','保存设置','check','primary')}</div>
    </div>`
}

function ratio(key) {
  return [...document.querySelectorAll(`#pf-form input[name="${key}"]`)].map(input=>input.valueAsNumber)
}

document.addEventListener('input', event=>{
  const key = event.target.dataset.ratio
  if (!['priority','strategy'].includes(key)) return
  const n = ratio(key).reduce((sum,v)=>sum+(v||0),0)
  const status = $('#pf-total-'+key)
  status.textContent = n===100 ? '合计 100%' : `当前 ${n}%，请调整至 100%`
  status.classList.toggle('red', n!==100)
})

async function save(dialog) {
  const container = $(dialog ? '#pf-correction' : '#pf-form')
  const get = key=>container.querySelector(`[name="${key}"]`)
  const explicit = Object.fromEntries(fields.map(([key])=>[key,get(key).value.trim()]))
  const changes = {explicit}
  if (!dialog) {
    for (const input of container.querySelectorAll('input')) if (!input.reportValidity()) return
    for (const key of ['priority','strategy']) {
      changes[key] = ratio(key)
      if (changes[key].reduce((a,b)=>a+b)!==100) {
        get(key).focus()
        toast('每组比例相加需要等于 100%')
        return
      }
    }
    changes.weights = {skip:0,...Object.fromEntries(weights.map(([key])=>[key,get(key).valueAsNumber]))}
    changes.theme = container.querySelector('[name="theme"]:checked').value
  }
  await configure(changes)
  if (dialog) closeModal()
  await refresh()
  toast('设置已保存')
}

export async function prefsAction(action,el) {
  if (action==='prefs-save' || action==='prefs-apply') return save(action==='prefs-apply')
  if (action==='prefs-cancel') return refresh()
  if (action==='prefs-help') return modal('统计口径',`
    <div class="stack">
    <p>曝光按看过或操作过的岗位去重。待选率和心动率的分母是实际评价数。跳过不算评价，撤销后原操作失效。</p>
    <p>同一岗位只取最新有效初筛，按当前标签统计。申请状态单独计数。双弃只按明确选择的原因修正对应维度，无理由、跳过、平手和落败均不降低兴趣分。</p>
    <p>比较加分需要 5 份有效样本、5 对不同的跨标签胜负和 3 个不同的胜出岗位。只对超出半数的胜场加权，并对小样本折减。</p>
    <p>直接拒绝、未选原因时，按研究兴趣负反馈统计。明确填写原因时，只对相应维度扣分。自定义原因保留原文，不自动推断。</p>
    <p>样本少于 3 个时不评分。3 到 9 个为初步，10 到 29 个为一般，30 个以上为较高。分档只反映样本规模。</p>
    </div>`)
  if (action==='prefs-edit') return modal('修正检索偏好',`<div id="pf-correction" class="stack pf-page">
      <p>可将「${h(el.dataset.name)}」写入明确兴趣或降低优先级列表。修改会影响检索建议和个人偏好排序，原始评价将保留。</p>
    ${explicitInputs()}${btn('prefs-apply','保存偏好','check','primary')}</div>`,true)
  const p = await profile()
  if (action==='prefs-detail') return showRow(p.rows[Number(el.dataset.index)])
  if (action==='prefs-filter') {
    dimension = el.dataset.name
    page = 0
  } else page += action==='prefs-prev' ? -1 : 1
  const panel = $('#pf-breakdown')
  panel.innerHTML = table(p)
  panel.querySelector(action==='prefs-filter'?'[aria-pressed="true"]':'.pf-link')?.focus({preventScroll:true})
}
