import {
  S, $, h, icon, post, toast, modal, closeModal, refresh, btn, empty, heading, select, joined,
  act, render, jobSummary, goBtn, byId, isCandidate, isActionable
} from './core.js'
import {reasons} from './discovery.js'
import {sourceText} from './fields.js'

const pairKey = (a,b) => [Math.min(a,b), Math.max(a,b)].join('/')
let activePair = null
let fullPool = false
let dimension = ''

export function leaveComparison(){
  activePair=null
  fullPool=false
  S.onlyFav=false
}

// 只在当前范围内找能互相比较的组。历史上的胜、负、平可连接两个岗位，
// 跳过、双弃和已撤销的评价都不能连接它们。
function coverage(pool, ratedPairs) {
  const neighbors = new Map(pool.map(job=>[job.id,new Set()]))
  for (const [a,b] of ratedPairs) {
    if (!neighbors.has(a) || !neighbors.has(b)) continue
    neighbors.get(a).add(b)
    neighbors.get(b).add(a)
  }
  const group = new Map()
  let groups=0, edges=0
  for (const [id,peers] of neighbors) {
    edges+=peers.size
    if (group.has(id)) continue
    const stack=[id]
    groups++
    group.set(id,groups)
    while (stack.length) {
      for (const peer of neighbors.get(stack.pop())) {
        if (!group.has(peer)) {
          group.set(peer,groups)
          stack.push(peer)
        }
      }
    }
  }
  return {neighbors,group,groups,edges:edges/2}
}

// 先比较没有共同参照的组，再比较组内没直接比过的岗位。只有在前两种组合
// 全部用尽后才跨轮复比。代价只决定展示顺序，不进入兴趣或优先级计算。
export function suggestPair(pool, ratedPairs, roundPairs, round) {
  const {neighbors,group,groups,edges} = coverage(pool,ratedPairs)
  const seen = new Set(), appearances = new Map()
  for (const [a,b] of roundPairs) {
    seen.add(pairKey(a,b))
    for (const id of [a,b]) appearances.set(id,(appearances.get(id)||0)+1)
  }
  const cost = j => 18*j.comparison.rated + 32*(appearances.get(j.id)||0) + 14*neighbors.get(j.id).size
  const sorted = [...pool].sort((a,b)=>a.elo-b.elo || cost(a)-cost(b) || a.id-b.id)
  const near = j => j.days!=null && j.days>=0 && j.days<=7
  const firstTier = groups>1 ? 0 : edges<pool.length*(pool.length-1)/2 ? 1 : 2
  let best = Infinity, tier = Infinity, ids = null
  for (let i=0; i<sorted.length-1; i++) {
    const a = sorted[i]
    for (let k=i+1; k<sorted.length; k++) {
      const b = sorted[k], lower = b.elo-a.elo + cost(a)
      if (tier===firstTier && lower>=best) break
      if (seen.has(pairKey(a.id,b.id))) continue
      const priority = group.get(a.id)!==group.get(b.id) ? 0 : neighbors.get(a.id).has(b.id) ? 2 : 1
      if (priority>tier) continue
      const affinity = (a.advisor && a.advisor===b.advisor ? 0 : 24) + (near(a)&&near(b) ? 0 : 18)
      const distance = lower + cost(b) + affinity
      if (priority<tier || distance<best) {
        ids = (round+seen.size)%2 ? [a.id,b.id] : [b.id,a.id]
        tier = priority
        best = distance
      }
    }
  }
  return {ids,tier,groups,edges}
}

function restriction(job) {
  if (!isCandidate(job)) return sourceText(job.application)
  if (job.eligible===0) return '条件不满足'
  if (job.days!=null && job.days<0) return '已过期'
  if (job.effective_track==='paused') return '已暂停'
  if (job.effective_track==='lead') return '导师线索'
  return ''
}

function comparisonCard(job,index) {
  const side = index ? '右侧' : '左侧'
  const vote = index ? 'right' : 'left'
  const warning = restriction(job)
  const stats = job.comparison
  return `<article class="panel pad cmp-card">
    <div class="spread small"><strong>岗位 ${index?'B':'A'} · #${job.id}</strong>
      ${warning?`<span class="badge amber">${h(warning)}</span>`:''}
      <span class="muted">${stats.rated?`有效比较 ${stats.rated} 次`:'尚无有效比较'}</span></div>
    ${jobSummary(job)}
    <button class="primary" data-act="cmp-vote" type="button" data-result="${vote}">
      ${icon(index?'arrow-right':'arrow-left')}<span class="cmp-wide">更喜欢${side}岗位</span>
      <span class="cmp-narrow">更喜欢岗位 ${index?'B':'A'}</span>
    </button>
  </article>`
}

function recordText(stats) {
  return `${stats.wins} 胜 · ${stats.ties} 平 · ${stats.losses} 负`
}

function rankingRow(job) {
  const stats = job.comparison
  return `<tr><td>
    <button type="button" class="ghost" data-act="detail" ${byId(job)}>${h(job.title)}</button>
    <div class="muted small">${joined('#'+job.id,job.school)}</div>
    <div class="small cmp-mobile-stats">${recordText(stats)} · 有效 ${stats.rated} 次<br>
      跳过 ${stats.passes} · 双弃 ${stats.neither} · ${stats.opponents} 个对手</div></td>
    <td class="cmp-stats">${recordText(stats)}<div class="muted small">跳过 ${stats.passes} · 双弃 ${stats.neither}</div></td>
    <td class="cmp-stats">${stats.rated} / ${stats.total}<div class="muted small">${stats.opponents} 个对手</div></td>
    <td>${stats.rated?job.elo.toFixed(1):''}</td>
    <td><strong>${job.interest_estimate??''}</strong>${stats.rated && stats.opponents<5?'<div class="muted small">样本少</div>':''}</td></tr>`
}

function ranks(pool) {
  const ranked = pool.filter(j=>j.comparison.total)
    .sort((a,b)=>Number(!!b.comparison.rated)-Number(!!a.comparison.rated)||b.elo-a.elo||b.comparison.rated-a.comparison.rated)
  return `<details class="cmp-ranks panel" ${ranked.length?'open':''}>
    <summary>比较记录 · ${ranked.length} 个岗位</summary>
    <p class="muted small">按 Elo 排序，初始 1500，调整系数为 32。每岗统计含其他轮次和范围外的对手。跳过、双弃都不计分。</p>
    <p class="muted small">相对偏好 = 100 ×（胜场 + 0.5 × 平局 + 2）÷（有效场次 + 4）。加入两胜两负的初始权重，减轻小样本波动。
    未满 5 个有效对手时仅供参考。该指标不改变个人兴趣评分或申请优先级。</p>
    ${ranked.length?`<div class="table-wrap"><table>
      <thead><tr><th>岗位</th><th class="cmp-stats">结果</th><th class="cmp-stats">有效 / 总场次</th><th>Elo</th><th>相对偏好 / 100</th></tr></thead>
      <tbody>${ranked.map(rankingRow).join('')}</tbody></table></div>`:''}</details>`
}

function scopeButton(key,label,iconName,selected) {
  return btn('cmp-scope',label,iconName,'',
    `aria-pressed="${key===selected}" data-pool="${key}" data-fav="${Number(key==='fav')}"`)
}

function selectPair(all) {
  const options = all.map(job=>[job.id,['#'+job.id,restriction(job)||(isActionable(job)?'可比较':''),job.school,job.title].filter(Boolean).join(' · ')])
  const control = side=>select('cmp-'+side,[['','请选择岗位'],...options],'','required')
  modal('指定两个待选岗位',`<div class="stack cmp-dialog">
    <p class="muted">可选择已比较过的组合，也可包含已投、暂停或已过期的岗位。本次评价后回到原范围。</p>
    <label>岗位 A${control('a')}</label><label>岗位 B${control('b')}</label>
    <div class="row">${btn('close','取消')}${btn('cmp-start','开始比较','scale','primary')}</div></div>`)
}

function neitherDialog() {
  modal('同时归档两个岗位',`<div class="stack">
    <p>可选两者共同的原因。不填原因时，归档不会降低对研究方向的偏好评分。</p>
    <div class="reasons">${reasons.map(r=>`<label><input type="checkbox" name="cmp-reason" value="${h(r)}">${h(r)}</label>`).join('')}</div>
    <input id="cmp-other" maxlength="1000" placeholder="其他共同原因（选填）" aria-label="其他共同原因">
    <div class="spread">${btn('close','取消')}${btn('cmp-archive','确认归档两者','archive','danger')}</div></div>`)
}

export function comparePage() {
  const all = S.jobs.filter(j=>!j.duplicate_of&&j.state==='shortlist')
  const fav = all.filter(j=>j.favorite)
  const available = all.filter(isActionable)
  const mode = S.onlyFav?'fav':fullPool?'all':'active'
  const pool = {fav,all,active:available}[mode]
  const round = S.settings.round_id
  const recommendation = suggestPair(pool,S.progress.rated_pairs,S.progress.pairs,round)
  if (S.pair?.length===2) {
    activePair = {round, ids:S.pair.map(Number), manual:true}
    S.pair=[]
  }
  const manual = activePair?.manual && activePair.round===round
  const ids = manual ? activePair.ids : recommendation.ids
  const pair = ids?.map(id=>all.find(job=>job.id===id))
  activePair = pair?.every(Boolean) && pair[0]!==pair[1] ? {round,ids,manual:!!manual} : null

  const undo = btn('cmp-undo','撤销','arrow-back-up','ghost',S.progress.undo==='compare'?'':'disabled')
  const newRound = btn('round','新一轮','arrows-shuffle','ghost','data-page="compare"')
  const header = heading('成对比较',`第 ${round} 轮 · 已看 ${S.progress.pairs.length} 对`,goBtn('home','回到今日','arrow-left','ghost'))
  const toolbar = `<div class="cmp-controls-area">
    <div class="spread cmp-toolbar"><div class="cmp-scope">
      ${scopeButton('active','可推进 '+available.length,'check',mode)}
      ${scopeButton('fav','心动 '+fav.length,'heart',mode)}
      ${scopeButton('all','全部待选 '+all.length,'bookmark',mode)}
    </div><div class="row cmp-tools">${undo}${newRound}${btn('cmp-pick','指定岗位','scale','',all.length<2?'disabled':'')}</div></div>
    <div class="spread small muted">
      <span title="只统计目前范围内岗位之间的胜、平、负。相同组合只算一对，未比较的岗位各自成组。">
        范围内累计有效 ${recommendation.edges} 对 · ${recommendation.groups} 个独立组</span>
      <details class="cmp-rules"><summary>比较范围说明</summary>
        <p>可推进范围排除已投、过期、条件不满足、已暂停和仅有导师线索的岗位。选择心动、全部待选或指定岗位可改变范围。</p></details></div>
  </div>`
  let body
  if (manual && !activePair) {
    body=empty('指定的岗位已不在待选池','请重新选择两个待选岗位。',btn('cmp-reset','返回自动配对'))
  } else if (activePair) {
    const explanation = manual?'已指定两个岗位，本次评价后返回自动配对。':[
      `这两个岗位来自不同组。还需至少 ${recommendation.groups-1} 对跨组胜负或平局，才能让所有岗位有共同参照。`,
      '这两个岗位尚未直接比过，优先补充有效比较较少、Elo 接近的组合。',
      '尚无新的组合。这两个岗位以往比过，本轮可再次评价。'
    ][recommendation.tier]
    body = `<div class="cmp-guidance small">${icon('info-circle',16)}${explanation}
      ${manual?btn('cmp-reset','取消指定','','ghost'):''}</div>
      <div class="cmp-pair">${pair.map(comparisonCard).join('')}</div>
      <div class="cmp-votes row">
        ${btn('cmp-vote','差不多','equal','','data-result="tie"')}
        ${btn('cmp-vote','暂时无法判断','chevron-right','','data-result="pass"')}
        ${btn('cmp-vote','两个都不感兴趣','x','danger','data-result="neither"')}
      </div>`
  } else if (pool.length<2) {
    body = empty('当前范围的岗位不足两个','可切换范围、管理待选岗位，或继续筛选。',all.length
      ? goBtn('shortlist','管理待选岗位','bookmark','primary')
      : goBtn('discovery','去筛选岗位','arrow-right','primary'))
  } else {
    body = empty('本轮已看完当前范围的所有组合','可查看下方排序，或开始新一轮比较。已有评分会保留。')
  }
  return header+`<div class="stack cmp-view">${toolbar}${body}${ranks(pool)}</div>`
}

const dimensions = () => [...new Set(S.tags.map(t=>t.dimension))]
const tagById = id => S.tags.find(t=>t.id===Number(id))

function tagRow(tag,counts) {
  const control=(action,label,ic,extra='')=>btn('cmp-'+action,'',ic,'ghost',
    `${byId(tag)} title="${label}" aria-label="${label} ${h(tag.name)}" ${extra}`)
  return `<tr>
    <th scope="row">${h(tag.name)}</th>
    <td>${counts.auto}</td><td>${counts.manual}</td>
    <td class="cmp-controls">${control('edit','编辑标签','pencil')}
      ${control('merge','合并到其他标签','git-merge',S.tags.length<2?'disabled':'')}
      ${control('delete','删除标签','trash')}</td>
  </tr>`
}

export function tagsPage() {
  const dims = dimensions()
  if (!dims.includes(dimension)) dimension=''
  const counts = new Map(S.tags.map(t=>[t.id,{auto:0,manual:0}]))
  for (const job of S.jobs) {
    for (const tag of job.tags) if(counts.has(tag.id)) counts.get(tag.id)[tag.origin]++
  }
  const add = btn('cmp-create','新增标签','plus','primary')
  const header = heading('标签管理','自动标签来自导入数据和本地关键词匹配。可在岗位详情中确认或移除。',add)
  if (!S.tags.length) return header+empty('还没有标签','添加标签后，可在岗位详情中使用。')
  const filters = ['',...dims].map(d=>btn('cmp-filter',d||'全部','','ghost',
    `data-dim="${h(d)}" aria-pressed="${d===dimension}"`)).join('')
  const groups = dims.filter(d=>!dimension || dimension===d).map(d=>{
    const tags = S.tags.filter(t=>t.dimension===d)
    return `<tr class="cmp-group"><th colspan="4" scope="rowgroup">${h(d)} <span class="muted">${tags.length}</span></th></tr>
      ${tags.map(t=>tagRow(t,counts.get(t.id))).join('')}`
  })
  return header+`<div class="stack"><div class="row cmp-filters">${filters}</div>
    <div class="table-wrap"><table class="cmp-tags">
      <thead><tr><th>标签名称</th><th>自动识别</th><th>人工确认</th><th>操作</th></tr></thead>
      ${groups.map(group=>`<tbody>${group}</tbody>`).join('')}
    </table></div></div>`
}

function tagDialog(kind,tag) {
  const title = {create:'新增标签',edit:'编辑标签',merge:'合并标签',delete:'删除标签'}[kind]
  const save = btn('cmp-save',title,kind==='delete'?'trash':'check',kind==='delete'?'danger':'primary',
    `data-kind="${kind}" data-id="${tag?.id||''}"`)
  let html
  if (kind==='create'||kind==='edit') {
    html = `<label>标签名称<input id="cmp-name" required maxlength="100" value="${h(tag?.name)}"></label>
      <label>维度<input id="cmp-dim" required maxlength="50" list="cmp-dims" placeholder="选择或输入新维度"
        value="${h(tag?.dimension||dimension||'研究方向')}"></label>
      <datalist id="cmp-dims">${dimensions().map(d=>`<option value="${h(d)}"></option>`).join('')}</datalist>`
  } else {
    const count = S.jobs.filter(j=>j.tags.some(t=>t.id===tag.id)).length
    html = `<p>「${h(tag.name)}」关联了 ${count} 个岗位。</p>`
    if(kind==='merge') {
      const targets = S.tags.filter(t=>t.id!==tag.id).map(t=>[t.id,t.dimension+' / '+t.name])
      html += `<label>合并到${select('cmp-target',[['','请选择目标标签'],...targets],'','required')}</label>
        <p class="muted">关联岗位将改用目标标签，原标签会删除。合并无法撤销。</p>`
    } else {
      html += '<p class="muted">将从所有关联岗位移除这个标签。岗位和历史行为仍会保留。删除无法撤销。</p>'
    }
  }
  modal(title,`<div class="stack cmp-dialog">${html}<div class="row">${btn('close','取消')}${save}</div></div>`)
  $('#cmp-name')?.focus()
}

async function saveTag(el) {
  const kind = el.dataset.kind
  const data = {kind:kind==='edit'?'update':kind}
  if (kind!=='create') data.id = Number(el.dataset.id)
  if (kind==='create'||kind==='edit') {
    if (!$('#cmp-name').reportValidity() || !$('#cmp-dim').reportValidity()) return
    data.name = $('#cmp-name').value.trim()
    data.dimension = $('#cmp-dim').value.trim()
  } else {
    data.confirm = true
    if (kind==='merge') {
      if (!$('#cmp-target').reportValidity()) return
      data.target_id = Number($('#cmp-target').value)
    }
  }
  try {
    await post('/api/tags',data)
  } catch(error) {
    const msg = $('#dialog .cmp-error')||document.createElement('p')
    msg.className='cmp-error red'
    msg.setAttribute('role','alert')
    msg.textContent=error.message
    $('#dialog .cmp-dialog').prepend(msg)
    return
  }
  closeModal()
  if (dimension && data.dimension) dimension=data.dimension
  await refresh()
  toast({create:'已新增标签',edit:'已保存标签',merge:'标签已合并',delete:'已删除标签'}[kind])
}

export async function compareAction(action,el) {
  const kind = action.slice(4)
  if (['create','edit','merge','delete'].includes(kind)) return tagDialog(kind,tagById(el.dataset.id))
  if (kind==='save') return saveTag(el)
  if (kind==='filter') {
    dimension=el.dataset.dim
  } else if (kind==='scope' || kind==='reset') {
    if(kind==='scope') {
      S.onlyFav = el.dataset.pool==='fav'
      fullPool = el.dataset.pool==='all'
    }
    activePair = null
  } else if (kind==='pick') {
    return selectPair(S.jobs.filter(job=>!job.duplicate_of&&job.state==='shortlist'))
  } else if (kind==='start') {
    const a=$('#cmp-a'), b=$('#cmp-b')
    if (!a.reportValidity() || !b.reportValidity()) return
    if (a.value===b.value) throw new Error('请选择两个不同的岗位')
    S.pair=[Number(a.value),Number(b.value)]
    closeModal()
  } else if ((kind==='vote'||kind==='archive') && activePair) {
    if (el.dataset.result==='neither') return neitherDialog()
    const extra={result:el.dataset.result}
    if(kind==='archive'){
      extra.result='neither'
      extra.reasons=[...document.querySelectorAll('[name=cmp-reason]:checked')]
        .map(e=>e.value).concat($('#cmp-other').value.trim()).filter(Boolean)
    }
    await act('compare',activePair.ids,extra)
    if(kind==='archive') closeModal()
    activePair = null
    toast(extra.result==='neither'?'两个岗位已归档，可撤销':extra.result==='pass'?'已跳过，评分不变':'已记录比较结果')
  } else if (kind==='undo' && S.progress.undo==='compare') {
    const previous = await act('undo',[],{expected_kind:'compare'})
    S.pair = previous.ids
    toast('已撤销上一次比较')
  }
  await render()
  const toolbar = $('.cmp-toolbar')
  if (toolbar && toolbar.getBoundingClientRect().top<0) toolbar.scrollIntoView({block:'start'})
}
