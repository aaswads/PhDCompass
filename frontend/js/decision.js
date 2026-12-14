import {S,$,h,icon,btn,select,heading,goBtn,byId,empty,render,modal,toast,
  isCandidate,isApplied,isActionable,dueSoon,deadlineOrder,dateLabel,dateKind,dateColor,timing,reviewFirst} from './core.js'
import {monogram} from './dashboard.js'
import {priorityHint,tracks} from './planning.js'

const groups=[
  ['all','待决策','list',isCandidate],
  ['soon','14 天内','calendar-event',j=>isCandidate(j)&&dueSoon(j)],
  ['review','日期待核','eye',j=>isCandidate(j)&&j.review_date],
  ['lead','导师线索','users',j=>isCandidate(j)&&j.effective_track==='lead'],
  ['sent','已投跟进','send',isApplied]
]
const filters={
  all:['全部',()=>true],fav:['仅心动',j=>j.favorite],active:['可推进',isActionable],pause:['暂缓跟进',j=>j.effective_track==='paused'],
  prep:['准备申请',j=>j.application==='准备申请'],missing:['未填兴趣',j=>j.interest==null],unplanned:['未写计划',j=>!j.plan]
}
const orders=[['date','最近节点优先'],['interest_estimate','比较倾向从高到低'],['priority','申请优先级从高到低'],['interest','个人兴趣从高到低'],['favorite','心动优先']]
let group='all',filter='all',sort='date',selected=new Set()

function chosen(){
  return groups.find(g=>g[0]===group)[3]
}
function visible(){
  const jobs=S.jobs.filter(chosen()).filter(filters[filter][1])
  const rank=j=>j.effective_track==='paused'||j.days<0||j.eligible===0?2:j.effective_track==='lead'?1:0
  jobs.sort((a,b)=>(sort==='date'?rank(a)-rank(b):(b[sort]??-1)-(a[sort]??-1))||
    deadlineOrder(a,b)||b.favorite-a.favorite||a.id-b.id)
  selected=new Set(jobs.filter(j=>selected.has(j.id)).map(j=>j.id))
  return jobs
}
function pairControl(){
  return btn('dec-compare',selected.size?'比较已选 · '+selected.size+'/2':filter==='fav'?'比较心动岗位':'成对比较','scale','primary',selected.size===1?'disabled':'')
}
function inferNext(j){
  if(isApplied(j))return '更新跟进记录'
  if(j.effective_track==='paused')return '已暂缓'
  if(j.eligible===0)return '复核申请条件'
  if(j.effective_track==='lead')return '向导师核实名额'
  if(j.days<0)return '核对下一轮时间'
  if(j.days==null||reviewFirst(j))return '核实申请日期'
  if(j.due_kind==='奖学金')return '核对奖学金要求'
  if(j.due_kind==='导师')return '确认导师要求'
  if(j.due_kind==='推荐信')return '确认推荐信进度'
  return j.eligible==null?'核对申请条件':'准备申请材料'
}
function row(j){
  const id=byId(j), stat=j.comparison
  const label=j.effective_track==='open'||isApplied(j)?j.application:tracks[j.effective_track]
  const day=dateLabel(j), mark=j.interest_estimate
  const caption=isApplied(j)?j.application:priorityHint(j)
  return `<article class="dec-row" ${id}>
    <div class="dec-identity">
      <input type="checkbox" data-dec-check="${j.id}" aria-label="选择比较 ${j.id}" ${selected.has(j.id)?'checked':''}>
      ${monogram(j)}
      <div class="dec-copy">
        <div class="dec-school">
          <button data-act="detail" ${id} class="link-title" title="${h(j.school)}">${h(j.school||'学校待核')}</button>
          ${j.favorite?`<span class="hearted" title="心动">${icon('heart',15)}</span>`:''}
        </div>
        <div class="ellipsis small muted" title="${h(j.title)}">${h(j.title)}</div>
        <div class="dec-meta small muted">#${j.id} <span>${h(label)}</span>${j.interest!=null?' 兴趣 '+j.interest+'/10':''}</div>
      </div>
    </div>
    <div class="dec-date">
      <b class="${dateColor(j)}">${h(day||'日期待核')}</b>
      <div class="muted small">${day?h(dateKind(j))+' · '+timing(j):'暂无明确日期'}${j.multiple_dates?' · 多节点':''}</div>
    </div>
    <div class="dec-stat">
      <b class="dec-est">${mark??'—'}</b><small class="muted"> ${mark==null?'未比较':'/ 100'}</small>
      <div class="muted small">${stat.rated?`${stat.wins} 胜 ${stat.ties} 平 ${stat.losses} 负`:'暂无胜负或平局'}</div>
    </div>
    <div class="dec-next">
      <div class="ellipsis" title="${h(j.plan||inferNext(j))}">${h(j.plan||inferNext(j))}</div>
      <div class="small muted">${j.plan?'已记录':'建议'} · ${h(caption)}</div>
    </div>
    ${btn('dec-plan','编辑计划','pencil','dec-edit',id)}
  </article>`
}
export function decisionPage(){
  const total=S.jobs.filter(isCandidate)
  const jobs=visible(), pool=S.jobs.filter(chosen())
  const counts=groups.map(([key,name,ic,test])=>`<button type="button" class="dec-tab" data-act="dec-tab" data-group="${key}" aria-pressed="${group===key}">
    ${icon(ic,19)}<span>${name}</span><strong>${S.jobs.filter(test).length}</strong></button>`).join('')
  const opts=Object.entries(filters).filter(([key])=>group!=='sent'||['all','fav','unplanned'].includes(key)).map(([key,[name,test]])=>[key,name+' '+pool.filter(test).length])
  return heading('申请决策',`${total.length} 个候选尚未提交，含 ${total.filter(j=>j.favorite).length} 个心动。点击学校查看原始信息与申请链接。`,
    btn('dec-help','排序说明','info-circle','ghost')+`<span id="dec-pair">${pairControl()}</span>`)+
    `<div class="dec-page">
      <nav class="dec-tabs panel" aria-label="申请范围">${counts}</nav>
      <div class="spread dec-tools">
        <div class="row">
          ${select('dec-filter',opts,filter,'aria-label="跟进筛选"')}
          ${select('dec-sort',orders,sort,'aria-label="决策排序"')}
        </div>
        <span class="muted small">${sort==='date'?'申请路线优先，缺年份仅提醒核对':sort==='priority'?'缺项时保留空白，编辑计划可补个人兴趣':'有效对手少于 5 个时，比较倾向仅供参考'} · 共 ${jobs.length} 个</span>
      </div>
      ${jobs.length?`<section class="panel dec-list"><div class="dec-row dec-head">
        <div>院校与岗位</div><div>日期节点</div><div>比较倾向</div><div>下一步与优先级</div><div></div></div>
        ${jobs.map(row).join('')}</section>`:
        empty('该范围暂无岗位','换个筛选条件，或从待选岗位中补充申请信息。',btn('dec-tab','全部候选','list','','data-group="all"')+goBtn('shortlist','待选岗位','bookmark'))}
    </div>`
}
export function decisionAction(action,el){
  if(action==='dec-tab'){
    group=el.dataset.group
    filter='all'
    selected.clear()
    return render()
  }
  if(action==='dec-compare'){
    if(selected.size===1)return
    S.onlyFav=filter==='fav'
    S.pair=[...selected]
    selected.clear()
    location.hash='compare'
    return
  }
  if(action==='dec-help')modal('如何使用申请决策',`<div class="stack">
    <div><h3>范围与日期</h3><p>待决策包含未申请和准备申请的待选岗位。日期待核、14 天内和导师线索可能重叠。已投跟进仅含未归档记录。系统按原表描述识别线索，可在编辑计划中改为申请路线或暂缓。</p></div>
    <div><h3>比较倾向 / 100</h3><p>100 ×（胜 + 平 ÷ 2 + 2）÷（胜 + 平 + 负 + 4）。包含历轮与其他岗位的比较，以两胜两负作初始权重，跳过和双弃不计。勾选两项可直接比较。</p></div>
    <div><h3>申请优先级 / 10</h3><p>个人兴趣、AI 匹配度、节点紧迫度的权重依次为 ${S.settings.priority.join('%、')}%。可在设置中调整。比较倾向不会代填兴趣分。暂缓、导师线索、不满足条件和明确已过期时不计算。</p></div>
    <p class="inset small">日期来源于导入资料或手动修改。月日提醒不参与紧迫度计算，请复核官方要求和当地截止时间。系统给出的下一步建议不会写入个人计划。</p></div>`)
}
export function decisionEvents(){
  $('#view').addEventListener('change',event=>{
    const el=event.target
    if(el.id==='dec-filter'||el.id==='dec-sort'){
      if(el.id==='dec-filter')filter=el.value
      else sort=el.value
      render()
    }else if(el.dataset.decCheck){
      const id=Number(el.dataset.decCheck)
      if(el.checked&&selected.size>=2){el.checked=false;toast('一次只能选择两个岗位');return}
      if(el.checked)selected.add(id)
      else selected.delete(id)
      $('#dec-pair').innerHTML=pairControl()
    }
  })
}
