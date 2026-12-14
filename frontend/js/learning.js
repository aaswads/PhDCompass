import {S,h} from './core.js'

const pct = x => Number.isFinite(x) ? (x * 100).toFixed(1) + '%' : '—'
const width = x => pct(Math.min(1, Math.max(0, x)))
const points = d => Math.abs(d) < .0005 && d !== 0 ? '不到 0.1' : (100*Math.abs(d)).toFixed(1)

function rollingNotes(r,blind) {
  if (!r) return ''
  return `<p><b>分段回测</b>　先用最早 40% 的岗位学习，将后续岗位按时间分为三段。每次仅用当时已有的记录预估下一段，至少两段达标才汇总，仅在各段内配对。</p>
    <ul>${r.blocks.map(b=>`<li>第 ${b.index} 段 · 可对照 ${b.paired} 个（保留 ${b.positive}，拒绝 ${b.negative}） · ${b.ready?
      `个人 ${pct(b.personal_auc)}${blind?'':`，原 AI ${pct(b.ai_auc)}`}`:'样本不足，未汇总'}</li>`).join('')}</ul>
    <p>每段至少用 20 个初筛岗位学习，检验至少有 10 个可对照岗位，其中保留与拒绝各至少 3 个。${r.ready?`达标的 ${r.usable_blocks} 段共有 ${r.pairs} 对，按配对数加权。`:''}</p>`
}

function ranking(fixed) {
  const blind = S.settings.blind
  const rolling = fixed.rolling?.ready
  const v = rolling ? fixed.rolling : fixed
  const ready = v.ready && Number.isFinite(v.personal_auc)
  const bar = (name,value)=>`<div class="pf-hit">
    <span>${name}</span><span class="pf-line" aria-hidden="true"><i style="width:${width(value)}"></i></span>
    <strong>${pct(value)}</strong></div>`
  const difference = v.delta === 0 ? '两种排序的命中率相同' :
    `本次个人排序比原 AI ${v.delta>0?'高':'低'} ${points(v.delta)} 个百分点`
  return `<section class="panel pad pf-learning">
    <div class="spread"><h2>两两排序命中率</h2><span class="muted small">${rolling?'分段回测':'历史回测'}</span></div>
    ${ready ? `<p>${blind ? '盲选中，仅显示个人排序结果' : difference}。</p>
      ${bar('个人排序',v.personal_auc)}${blind?'':bar('原 AI',v.ai_auc)}
      <p class="small muted">${rolling?`3 段中有 ${v.usable_blocks} 段达标，`:''}共 ${h(v.paired)} 个岗位。${rolling?'在各段内，':''}保留项排在拒绝项前面算命中，同分计半。</p>
      <p class="small muted">${!blind&&v.proxy_ai?`其中 ${h(v.proxy_ai)} 个原 AI 分为同批次近似值。`:''}历史回测不能预测未来表现。</p>` :
      `<p class="muted">可对照 ${h(v.paired)} 个岗位。${blind?'有效初筛样本不足，暂无法回测。':h(v.message || '初筛样本不足，暂无法回测。')}</p>`}
    <details class="pf-readmore"><summary>回测样本与局限</summary>
      ${rollingNotes(fixed.rolling,blind)}
      <p><b>另按前七成与后三成划分</b>　前期 ${h(fixed.train)} 个岗位用于学习，后期 ${h(fixed.test)} 个用于检验。可对照 ${h(fixed.paired)} 个，其中保留 ${h(fixed.positive)} 个，拒绝 ${h(fixed.negative)} 个。
        ${fixed.ready?`个人 ${pct(fixed.personal_auc)}${blind?'':`，原 AI ${pct(fixed.ai_auc)}`}。`:'样本不足，暂不比较。'}</p>
      <p>另有 ${h(fixed.excluded_seen)} 个岗位因前期已见而排除。检验时排除仅因实际条件或自定义原因拒绝的 ${h(fixed.excluded_practical)} 个。${blind?'':`其余岗位中，缺原 AI 分 ${h(fixed.missing_ai)} 个，个人证据不足 ${h(fixed.unscored)} 个。`}</p>
      ${blind?'<p>盲选期间隐藏排序对比。回测仅使用当时的标签和前期行为，不回填当前手动偏好。</p>':`<ul>${fixed.notes.map(s=>`<li>${h(s)}</li>`).join('')}</ul>`}
    </details>
  </section>`
}

function tagPoint(p) {
  const scored = Number.isFinite(p.rate)
  return `<div class="pf-point">
    <span>第 ${h(p.round_id)} 轮</span><span>保留 ${h(p.kept)} / ${h(p.samples)} · 心动 ${h(p.favorites)}</span>
    ${scored ? `<span class="pf-interval" aria-hidden="true">
        <i style="left:${width(p.low)};width:${width(p.high-p.low)}"></i><b style="left:${width(p.rate)}"></b></span>
      <span>${pct(p.rate)} <span class="muted">（${pct(p.low)} – ${pct(p.high)}）</span></span>` :
      '<span class="muted">样本不足</span>'}
  </div>`
}

function tagTrend(t) {
  const before = t.points.find(p=>p.round_id===t.from_round)
  const after = t.points.find(p=>p.round_id===t.to_round)
  const up = t.direction==='up', down = t.direction==='down'
  const label = up || down ? `${up?'上升':'下降'} ${points(t.delta)} 个百分点` :
    t.direction==='uncertain' ? '方向不确定' : '样本不足'
  return `<details class="pf-label-change">
    <summary><b>${h(t.name)}</b> · ${h(t.dimension)}
      <span class="${up?'pf-plus':down?'amber':'muted'}">${label}</span>
      ${before && after ? `<span class="pf-period">第 ${h(t.from_round)} 轮 ${pct(before.rate)} → 第 ${h(t.to_round)} 轮 ${pct(after.rate)}</span>` : ''}
    </summary>
    ${t.points.map(tagPoint).join('')}
  </details>`
}

function trends({min_samples,tags}) {
  const changed = tags.filter(t=>t.direction==='up' || t.direction==='down')
  const up = changed.filter(t=>t.direction==='up').length
  const down = changed.length-up
  const uncertain = tags.filter(t=>t.direction==='uncertain').length
  const count = changed.length+uncertain
  const lead = !count ? '还没有标签在两轮中都积累了足够的初筛样本。' :
    !changed.length ? `${count} 个标签可比较，变化方向仍不确定。` :
    `${count} 个可比较标签中，${up} 个保留率上升，${down} 个下降，${uncertain} 个方向不确定。`
  const single = tags.filter(t=>t.points.filter(p=>Number.isFinite(p.rate)).length===1).length
  return `<section class="panel pad pf-learning">
    <div class="spread"><h2>标签偏好变化</h2><span class="small muted">初筛保留率</span></div>
    <p>${lead}</p>
    <p class="muted small">每个标签取最近两轮样本达标的记录，每轮至少 ${h(min_samples)} 份相关初筛。${count?'两轮区间重叠时，暂不判断方向。':''}</p>
    ${!changed.length&&single ? `<p class="small">${single} 个标签已有一轮达标，仍需再积累一轮。</p>`:''}
    ${changed.length ? `<div class="pf-highlights">${changed.slice(0,2).map(t=>`<div class="spread">
       <b>${h(t.name)}</b><span class="${t.direction==='up'?'pf-plus':'amber'}">${t.direction==='up'?'↑':'↓'} ${points(t.delta)} 个百分点</span></div>`).join('')}</div>`:''}
    ${!tags.length?'':`<details class="pf-readmore"><summary>查看 ${tags.length} 个标签的逐轮样本</summary>
      <p>按当前研究标签回看，每轮每个岗位只计一次相关初筛，跳过和成对比较不计。各轮岗位构成可能不同。</p>
      <p>展开标签查看保留率和 95% Wilson 置信区间。区间越宽，估计越不精确。</p>
      <div class="pf-list">${tags.map(tagTrend).join('')}</div>
    </details>`}
  </section>`
}

function batchRow(r, detail=false) {
  const metric = (label,n,caption) => `<div><dt>${label}</dt><dd>${h(n)} <small>${h(caption)}</small></dd></div>`
  const date = `${h(r.day)}${r.batch_id==null?'':` · #${h(r.batch_id)}`}`
  return `<div class="pf-batch">
    <div><strong>${h(r.source)}${detail?'':` · ${h(r.runs)} 批`}</strong>
      ${detail?`<small>${date}</small>`:''}
      ${!r.evaluated ? `<small>${r.tracked?'尚未初筛':r.new?'无法追溯':'无新增'}</small>` :
        !r.sufficient?'<small class="amber">样本不足</small>':''}</div>
    <dl>
      ${metric('新增 / 返回',r.new,'/ '+r.returned)}
      ${metric('初筛 / 可追踪',r.evaluated,'/ '+r.tracked)}
      ${metric('保留',r.kept,r.rate==null?'':`· ${pct(r.rate)}`)}
      ${metric('心动',r.favorites,r.favorite_rate==null?'':`· ${pct(r.favorite_rate)}`)}
    </dl>
    ${detail?`<small>重复 ${h(r.duplicate)} · 更新 ${h(r.updated)} · 已过期 ${h(r.expired)} · 未收录 ${h(r.review)}</small>`:''}
  </div>`
}

function batches({sources,items}) {
  if (!sources.length) return ''
  return `<section class="panel pad pf-learning">
    <h2>检索批次反馈</h2>
    ${sources.map(r=>batchRow(r)).join('')}
    <details class="pf-readmore"><summary>逐批查看 · 共 ${items.length} 批</summary>
      <p>返回数按检索结果或表格明细行统计。反馈只计能追溯到首次入库批次的新增岗位，更新不重复计入。保留率与心动率均按已初筛岗位计算，少于 5 份反馈时请谨慎解读。</p>
      <div class="pf-list">${items.map(r=>batchRow(r,true)).join('')}</div>
    </details>
  </section>`
}

export function learning(p) {
  const panels = (p.validation ? ranking(p.validation) : '') + (p.trends ? trends(p.trends) : '')
  return (panels ? `<div class="pf-split pf-learn-split">${panels}</div>` : '') +
    (p.batches ? batches(p.batches) : '')
}
