import {
  S, $, api, post, h, icon, btn, heading, empty, modal, closeModal, safeLink, select,
  render, toast
} from './core.js'
import {chrome} from './dashboard.js'

const states = {
  queued:'已排队', running:'检索中', verifying:'正在核验', preview:'历史未入库', empty:'无新增',
  failed:'检索失败', cancelled:'已取消', imported:'已完成'
}
const categories = {added:'已新增', duplicate:'重复', review:'未收录', expired:'已过期', historical:'历史未入库'}
const active = run => ['queued','running','verifying'].includes(run?.status)
const runPath = run => `/api/pool/${encodeURIComponent(run.id)}`
const title = run => `${run.batch} · ${states[run.status] || run.status}`
const count = val => Number.isFinite(val) ? val : 0
const byRunId = (rows,id) => rows.find(run=>String(run.id)===String(id))
const endpoint = '/api/pool'
const draft = {limit:'5', focus:'', refill:localStorage.getItem('poolRefill')!=='off'}
let taskList = null
let showing = null
let generation = 0
let timer = null

function time(iso) {
  const value = new Date(iso)
  return Number.isNaN(+value) ? h(iso) : value.toLocaleString('zh-CN',{
    year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'
  })
}

function connection(codex) {
  return `<div class="row pool-cli ${codex.ready?'':'amber'}">
    ${icon(codex.ready?'circle-check':'info-circle',17)}
    <span>${codex.ready?'Codex CLI 已就绪':'Codex CLI 未就绪'}</span>
    ${btn('pool-recheck','重新检测','rotate-clockwise','ghost')}
  </div>`
}

const cliInfo = codex => codex.message || codex.version

function launchForm(data) {
  const busy = data.runs.some(active)
  const cli = data.codex
  return `<section class="panel pad pool-form">
    <div class="spread"><h2>新建检索</h2><div id="pool-cli">${connection(cli)}</div></div>
    <p id="pool-cli-info" class="small ${cli.ready?'muted':'amber'}">${h(cliInfo(cli))}</p>
    <div>
      <label class="spread" for="pool-focus"><strong>补充要求（选填）</strong>
        <span class="muted small" id="pool-length">${draft.focus.length} / 1200</span></label>
      <textarea id="pool-focus" rows="4" maxlength="1200"
        placeholder="例如，只查找明确提供资助、至少还有四周可以申请的岗位。">${h(draft.focus)}</textarea>
    </div>
    <div class="pool-options">
      <label class="spread" for="pool-refill"><span>新增不足时，自动换来源补搜</span>
        <input id="pool-refill" type="checkbox" role="switch" ${draft.refill?'checked':''}></label>
      <p class="small muted pool-explain">${icon('shield-check',17)}
        <span>检索会将关键词、偏好和补充要求发送给 Codex，请勿填写个人身份信息。查重在本地完成。复核和补搜共用最多一次追加请求，均会消耗账号额度。关闭补搜后仍自动核验。</span>
      </p>
    </div>
    <div class="spread pool-launch">
      <label class="row">新增上限 <input id="pool-limit" type="number" min="1" max="15" step="1" required value="${h(draft.limit)}"> 条
        <span class="small muted">1–15</span></label>
      ${btn('pool-start',busy?'检索进行中':'开始联网检索','search','primary',!cli.ready||busy?'disabled':'')}
    </div>
  </section>`
}

function contextPanel(ctx) {
  const strategy = ['核心','相邻','探索'].map((name,i)=>
    `<span>${name} <b>${count(ctx.strategy?.[i])}%</b></span>`).join('')
  const lines = [['interests','研究兴趣'],['hard','硬性要求'],['soft','软性偏好'],['avoid','不感兴趣']]
  const terms = (name,values) => `<div class="pool-term">
    <h3>${name}</h3><div class="pool-words">${values?.length
      ? values.map(t=>`<span>${h(t)}</span>`).join('')
      : '<small class="muted">暂无建议关键词</small>'}</div></div>`
  return `<section class="panel pad pool-context">
    <div class="spread"><h2>本次检索依据</h2><a class="textlink" href="#settings">编辑偏好 ${icon('chevron-right',15)}</a></div>
    <p class="small muted">本地 <span id="pool-total">${count(ctx.total)}</span> 个岗位 · 已评价 ${count(ctx.evaluated)} 个 · 已比较 ${count(ctx.pairs)} 对</p>
    <div class="pool-mix">${strategy}</div>
    ${ctx.combinations?.length?`<div class="pool-term pool-combinations">
      <h3>优先尝试的组合</h3>${ctx.combinations.map(pair=>`<p>${h(pair.join(' × '))}</p>`).join('')}
      </div>`:''}
    ${terms('优先检索',ctx.increase)}${terms('降低优先级',ctx.decrease)}
    <p id="pool-fresh" class="small muted" ${ctx.fresh?'':'hidden'}>近期检索中至少一半岗位重复，下次将优先找近 30 天新发或更新的公告。</p>
    <details class="pool-explicit"><summary>查看手动设置的要求</summary>
      <dl>${lines.map(([key,name])=>`<dt>${name}</dt><dd>${h(ctx.explicit?.[key]||'未设置')}</dd>`).join('')}</dl>
    </details>
  </section>`
}

function historyMenu(runs) {
  if (!runs.length) return ''
  const options = runs.map(run=>[run.id,title(run)])
  return `<label>检索记录 ${select('pool-history',options,showing?.id)}</label>`
}

function progress(data) {
  const run = data.runs.find(active)
  if (!run) return ''
  return `<div class="pool-running spread">
    <div>
      <b class="row">${icon('search',17)}${h(run.batch)} · ${states[run.status]}</b>
      <p class="small">${h(run.message)}${run.searches?` · 已调用网页检索 ${count(run.searches)} 次`:''}</p>
      <p class="small muted">已运行 <span id="pool-elapsed">${elapsed(run)}</span> · 首次连接可能需要几分钟。保持本地服务运行即可离开此页。</p>
    </div>
    ${btn('pool-cancel','取消检索','x','danger',`data-id="${h(run.id)}"`)}
  </div>`
}

function elapsed(run) {
  const seconds=Math.max(0,Math.floor((Date.now()-Date.parse(run.created_at))/1000))||0
  return Math.floor(seconds/60)+' 分 '+seconds%60+' 秒'
}

function outcome(run,item) {
  if (run.status==='imported' && run.imported_indices?.includes(item.index)) return 'added'
  if (item.status==='new') return 'historical'
  return ['duplicate','expired'].includes(item.status) ? item.status : 'review'
}

function excludedReason(item,kind) {
  if (kind==='historical') return '此条历史记录未加入岗位库'
  if (kind==='added') return ''
  const fallback = {duplicate:'岗位库已有记录',expired:'岗位已截止或停止招生',review:'缺少充分的招生依据'}
  // Legacy review messages were instructions to the user. Keep the underlying
  // reason without suggesting that these read-only results need intervention.
  return (item.message || fallback[kind])
    .replace('请检查以下字段的缺失值或格式','字段缺失或格式不正确')
    .replace('需确认实际申请路径','未确认申请途径')
    .replace('需确认学校与岗位','学校和岗位的对应关系不明确')
    .replace('请核对学校别名','学校别名未确认')
}

function poolItem(item,run) {
  const kind=outcome(run,item)
  const properties = [
    ['研究摘要',item.description],['导师与团队',item.advisor],['研究方向',item.direction],
    ['研究方法',item.methods],['资助',item.funding],['语言要求',item.language],
    ['申请条件',item.eligibility],['岗位状态',({open:'公告开放',uncertain:'未确认开放',lead:'导师线索',closed:'已关闭'})[item.source_status]],['岗位编号',item.external_id],
    ['来源依据',item.evidence],['核查时间',item.checked_at]
  ]
  if (!S.settings.blind) properties.push(['匹配理由',item.reason])
  const detail = properties.filter(([,value])=>value!=null && value!=='')
    .map(([label,value])=>`<dt>${label}</dt><dd>${h(value)}</dd>`).join('')
  const deadline = item.deadline==='rolling'?'滚动受理':item.deadline==='unknown'?'日期未知':item.deadline
  return `<article class="pool-item">
    <div class="pool-line">
      <div>
        <div class="row small muted">
          <span class="pool-badge ${kind==='added'?'pool-green':kind==='review'?'amber':''}">${categories[kind]}</span>
          <span>${h(item.school||'学校未知')}${item.country?` · ${h(item.country)}`:''}</span>
          ${!S.settings.blind && item.score!=null?`<span>AI ${h(item.score)} / 10</span>`:''}
        </div>
        <h3>${h(item.title||'岗位名称未知')}</h3>
        <p class="small muted">${h(excludedReason(item,kind))}</p>
      </div>
      <div class="pool-source small">
        <span>${icon('calendar-event',16)}${h(deadline||'日期未知')}</span>
        ${safeLink(item.url,'岗位来源')||'<span class="muted">缺少来源</span>'}
      </div>
    </div>
    ${detail?`<details><summary>查看详情与依据</summary><dl>${detail}</dl></details>`:''}
  </article>`
}

function results(run) {
  if (!run) return `<div class="pool-blank">${icon('inbox',28)}
    <h3>暂无检索记录</h3><p>检索完成后，这里会显示新增岗位和未收录原因。</p></div>`
  const more=run.supplement
  const extra=more?.requested && !more.failed?` · 补搜返回 ${count(more.returned)} 条`:''
  const meta=`<span class="pool-meta muted small">${time(run.created_at)} · ${run.refill?'新增':'检索'}上限 ${count(run.limit)} 条${extra}${active(run)?'':` · 网页检索 ${count(run.searches)} 次`}</span>`
  if (active(run)) return meta
  if (run.status==='failed'||run.status==='cancelled') {
    return `<div class="pool-ended">
      <h3 class="${run.status==='failed'?'red':''}">${states[run.status]}</h3>
      <p class="pool-copy">${h(run.message)}</p>${meta}
    </div>`
  }

  // New in a legacy preview only meant eligible for import. The stored indices
  // distinguish jobs that actually entered the local pool from old omissions.
  const groups = {added:[],duplicate:[],expired:[],review:[],historical:[]}
  for (const item of run.items) groups[outcome(run,item)].push(item)
  const total = groups.added.length
  const reasons = new Map()
  for (const item of groups.review) {
    const reason=excludedReason(item,'review')
    reasons.set(reason,1+(reasons.get(reason)||0))
  }
  const archived = groups.duplicate.filter(item=>item.existing_state==='archived').length
  const summary = run.status==='preview'?'历史检索未入库':total?`已新增 ${total} 个岗位`:'本次没有新增岗位'
  const allArchived = archived>0 && archived===run.items.length
  const details = [...groups.added,...groups.review,...groups.duplicate,...groups.expired,...groups.historical]
  return `<div class="spread pool-outcome" role="status">
      <div><h3 class="row">${icon('circle-check',20)}${summary}</h3>
      <div class="pool-counts small">
        ${allArchived?`<span>找到的 ${archived} 个岗位均已归档，保留原有筛选结果。</span>`:`
          <span>重复 ${groups.duplicate.length}${archived?`（含已归档 ${archived}）`:''}</span>
          <span>已过期 ${groups.expired.length}</span>
          <span>未收录 ${groups.review.length+groups.historical.length}</span>`}
      </div></div>
      ${total?btn('pool-discover','筛选本批新增','arrow-right','primary',`data-batch="${h(run.batch)}"`):''}
    </div>
    ${total?`<div class="pool-added">${groups.added.map(item=>
      `<div><strong>${h(item.school)}</strong><span>${h(item.title)}</span></div>`).join('')}</div>`:''}
    ${reasons.size?`<div class="pool-reasons small"><strong>未收录原因</strong>
      ${Array.from(reasons,([reason,n])=>`<span>${h(reason)}${n>1?`（${n} 条）`:''}</span>`).join('')}</div>`:''}
    ${groups.historical.length?`<p class="small muted">其中 ${groups.historical.length} 条为旧版未入库的历史记录。</p>`:''}
    ${more?.failed?'<p class="small amber">追加请求未完成，以上结果仅包含首次检索中已确认的岗位和排除原因。</p>':
      run.status==='empty'?'<p class="small muted">没有找到符合本次条件的候选岗位。</p>':''}
    <div class="spread">
      ${details.length?`<button type="button" class="ghost" data-act="pool-toggle"
        aria-expanded="false" aria-controls="pool-evidence">${icon('chevron-down',16)}查看全部 ${details.length} 条记录与依据</button>`:''}
      ${meta}
    </div>
    ${details.length?`<div id="pool-evidence" hidden>
      ${run.focus?`<p class="pool-copy muted">补充要求　${h(run.focus)}</p>`:''}
      ${details.map(item=>poolItem(item,run)).join('')}</div>`:''}`
}

// Synchronize only after a commit or after returning to a page with a stale count.
// Calling refresh() here would rebuild the form and could log discovery exposures.
async function syncJobs(data,epoch,committed=false) {
  if (!committed && data.context.total===S.jobs.length) {
    if (S.poolActive && !data.runs.some(active)) S.profile=null
    S.poolActive=data.runs.some(active)
    return
  }
  const state=await api('/api/state')
  if (epoch!==generation || S.page!=='pool') return
  Object.assign(S,state)
  S.profile=null
  chrome()
}

function schedule(epoch) {
  if (generation!==epoch) return
  clearTimeout(timer)
  if (S.page==='pool' && taskList?.runs.some(active)) {
    timer=setTimeout(()=>reload(epoch),3000)
  }
}

async function reload(epoch,recheck=false) {
  try {
    const data=await api(endpoint+(recheck?'?recheck=true':''))
    if (epoch!==generation || S.page!=='pool' || !$('#pool-results')) return
    const before=showing
    const old=taskList
    const committed=data.runs.find(run=>run.status==='imported' && run.imported>0 &&
      active(byRunId(old.runs,run.id)))
    await syncJobs(data,epoch,Boolean(committed))
    if (epoch!==generation || S.page!=='pool' || !$('#pool-results')) return
    taskList=data
    showing=byRunId(data.runs,before?.id)||data.runs[0]
    $('#pool-total').textContent=count(data.context.total)
    $('#pool-fresh').hidden=!data.context.fresh
    if (committed && showing?.id!==committed.id) toast(`本次检索新增 ${count(committed.imported)} 个岗位，可在检索记录中查看`)
    $('#pool-alert').textContent=''
    const updated=progress(data)
    if (progress(old)!==updated) $('#pool-progress').innerHTML=updated
    const running=data.runs.find(active)
    if (running && $('#pool-elapsed')) $('#pool-elapsed').textContent=elapsed(running)
    if (old.runs.length!==data.runs.length || old.runs.some((run,i)=>title(run)!==title(data.runs[i]))) {
      $('#pool-menu').innerHTML=historyMenu(data.runs)
    }
    if (recheck || old.codex.ready!==data.codex.ready) {
      $('#pool-cli').innerHTML=connection(data.codex)
      const info=$('#pool-cli-info')
      info.textContent=cliInfo(data.codex)
      info.classList.toggle('amber',!data.codex.ready)
      info.classList.toggle('muted',data.codex.ready)
    }
    const start=$('[data-act="pool-start"]')
    start.disabled = !data.codex.ready || data.runs.some(active)
    start.innerHTML=icon('search')+(data.runs.some(active)?'检索进行中':'开始联网检索')
    if (before?.id!==showing?.id || before?.status!==showing?.status ||
        !active(showing) && before?.updated_at!==showing?.updated_at) {
      $('#pool-results').innerHTML=results(showing)
    }
  } catch(error) {
    if (epoch===generation && $('#pool-alert')) $('#pool-alert').textContent=error.message
  } finally {
    schedule(epoch)
  }
}

export async function poolPage() {
  const epoch=++generation
  clearTimeout(timer)
  const headingHTML=heading('更新候选池','按你的偏好检索，自动核验并将符合条件的新岗位加入未筛选池。')
  try {
    const data=await api(endpoint)
    if (epoch!==generation) return ''
    await syncJobs(data,epoch)
    if (epoch!==generation) return ''
    taskList=data
    showing=byRunId(data.runs,showing?.id)||data.runs[0]
    schedule(epoch)
    return headingHTML+`<div class="pool stack">
      <div class="pool-grid">${launchForm(data)}${contextPanel(data.context)}</div>
      <p id="pool-alert" role="alert" class="red"></p>
      <div id="pool-progress" role="status">${progress(data)}</div>
      <section class="panel pad pool-output">
        <div class="spread"><h2>检索结果</h2><div id="pool-menu">${historyMenu(data.runs)}</div></div>
        <div class="pool-run" id="pool-results">${results(showing)}</div>
      </section></div>`
  } catch(error) {
    return headingHTML+empty('无法读取候选池',error.message,btn('pool-retry','重新加载','rotate-clockwise'))
  }
}

export function leavePool() {
  ++generation
  clearTimeout(timer)
  showing=null
  taskList=null
}

export function poolEvents() {
  const view=$('#view')
  view.addEventListener('input',({target:el})=>{
    if (el.id==='pool-focus') {
      draft.focus=el.value
      $('#pool-length').textContent=`${draft.focus.length} / 1200`
    }
    if (el.id==='pool-limit') draft.limit=el.value
    if (el.id==='pool-refill') {
      draft.refill=el.checked
      localStorage.setItem('poolRefill',el.checked?'on':'off')
    }
  })
  view.addEventListener('change',({target:el})=>{
    if (el.id==='pool-history') {
      showing=byRunId(taskList.runs,el.value)
      $('#pool-results').innerHTML=results(showing)
    }
  })
}

export async function poolAction(action,el) {
  if (action==='pool-retry') return render()
  if (action==='pool-recheck') return reload(++generation,true)
  if (action==='pool-toggle') {
    const evidence=$('#pool-evidence')
    evidence.hidden=!evidence.hidden
    el.setAttribute('aria-expanded',String(!evidence.hidden))
    el.innerHTML=evidence.hidden
      ? icon('chevron-down',16)+`查看全部 ${showing.items.length} 条记录与依据`
      : icon('chevron-up',16)+'收起记录与依据'
    return
  }
  if (action==='pool-cancel') {
    const run=byRunId(taskList.runs,el.dataset.id)
    if (!active(run)) return
    return modal('取消检索',`<div class="stack"><p>停止 ${h(run.batch)} 的联网检索？已发起的请求可能已消耗当前账号额度。</p>
      <div class="row">${btn('close','继续检索')}${btn('pool-stop','确认取消','x','danger',`data-id="${h(run.id)}"`)}</div></div>`)
  }
  let url, body
  if (action==='pool-start') {
    const limit=$('#pool-limit'),focus=$('#pool-focus')
    if (!limit.reportValidity() || !focus.reportValidity()) return
    if (!taskList.codex.ready || taskList.runs.some(active)) return
    url=endpoint+'/start'
    body={limit:limit.valueAsNumber,focus:focus.value.trim(),refill:$('#pool-refill').checked}
  } else if (action==='pool-stop') {
    url=runPath({id:el.dataset.id})+'/cancel'
    body={}
  } else return
  const epoch=++generation
  clearTimeout(timer)
  el.disabled=true
  el.setAttribute('aria-busy','true')
  try {
    const run=await post(url,body)
    if (active(run)) S.poolActive=true
    if (epoch!==generation || S.page!=='pool') return
    if (action!=='pool-start') closeModal()
    showing=run
    toast(action==='pool-start'?'已提交联网检索':'已请求取消检索')
    await render()
  } catch(error) {
    if (epoch===generation && $('#pool-alert')) {
      $('#pool-alert').textContent=error.message
      schedule(epoch)
    }
    throw error
  } finally {
    if (el.isConnected) {
      el.disabled=false
      el.removeAttribute('aria-busy')
    }
  }
}
