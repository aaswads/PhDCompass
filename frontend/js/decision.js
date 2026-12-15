import {S,$,h,icon,btn,select,heading,goBtn,byId,empty,render,modal,toast,joined,
  isCandidate,isApplied,isActionable,dueSoon,deadlineOrder,dateLabel,dateKind,timing,reviewFirst,guideOrder,clockText} from './core.js'
import {institution} from './institution.js'
import {sourceText} from './fields.js'
import {priorityHint,tracks} from './planning.js'

const groups=[
  ['all','未提交','list',isCandidate],
  ['soon','14 天内','calendar-event',j=>isCandidate(j)&&dueSoon(j)],
  ['review','日期不完整','eye',j=>isCandidate(j)&&j.review_date],
  ['lead','导师线索','users',j=>isCandidate(j)&&j.effective_track==='lead'],
  ['sent','已投跟进','send',isApplied]
]
const filters={
  all:['全部',()=>true],fav:['仅心动',j=>j.favorite],active:['可推进',j=>isActionable(j)&&j.guide?.active!==false],pause:['暂缓跟进',j=>j.guide?.resume_on||j.guide?.group==='暂缓'||j.effective_track==='paused'],
  prep:['准备申请',j=>j.application==='准备申请'],missing:['未填兴趣',j=>j.interest==null],unplanned:['未写计划',j=>!j.plan]
}
const orders=[['guide','今日推荐顺序'],['date','最近节点优先'],['interest_estimate','比较倾向从高到低'],['priority','申请优先级从高到低'],['interest','个人兴趣从高到低'],['favorite','心动优先']]
let group='all',filter='all',sort='guide',selected=new Set(),expanded=false

export const decisionIds=()=>visible().map(j=>j.id)

function chosen(){
  return groups.find(g=>g[0]===group)[3]
}
function visible(){
  const jobs=S.jobs.filter(chosen()).filter(filters[filter][1])
  const rank=j=>j.effective_track==='paused'||j.days<0||j.eligible===0?2:j.effective_track==='lead'?1:0
  jobs.sort(sort==='guide'?guideOrder:(a,b)=>(sort==='date'?rank(a)-rank(b):(b[sort]??-1)-(a[sort]??-1))||
    deadlineOrder(a,b)||b.favorite-a.favorite||a.id-b.id)
  return jobs
}
function pairControl(){
  const verify=selected.size?btn('recheck-open','复核所选','shield-check','',`data-ids="${[...selected].join(',')}"`):''
  return verify+btn('dec-compare',selected.size?'比较已选 · '+selected.size+'/2':filter==='fav'?'比较心动岗位':'成对比较','scale',selected.size?'primary':'ghost',selected.size===1?'disabled':'')
}
function inferNext(j){
  if(j.guide)return j.guide.done?'今日已处理':j.guide.resume_on?j.guide.resume_on+' 恢复':j.guide.step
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
// Both lists use the same institution and date formatting. Keep raw titles and
// local cutoff times accessible even when the compact rows use Beijing time.
export function listIdentity(j,controls,heart='',status=''){
  const {name}=institution(j)
  const title=j.title||''
  const advisor=j.advisor&&!title.includes(j.advisor.split(/[（(]/)[0].trim())?j.advisor:''
  const caption=joined(name?title:'',advisor)
  return `<div class="list-identity">
    ${controls}
    <div class="list-copy">
      <div class="list-school">
        <button type="button" data-act="detail" ${byId(j)} class="link-title" title="${joined(j.school,j.title,j.region||j.country)}">${h(name||title||'#'+j.id)}</button>
        ${heart}
      </div>
      ${caption?`<div class="list-caption" title="${caption}">${caption}</div>`:''}
      ${status?`<small>${status}</small>`:''}
    </div>
  </div>`
}

export function listDate(j){
  const day=dateLabel(j),review=reviewFirst(j),kind=dateKind(j)
  const clock=!review&&j.deadline_clock
  const date=clock?clock.beijing.slice(0,10):day
  const parts=date?.split('-')||[]
  const showYear=parts.length===3&&parts[0]!==S.today?.slice(0,4)
  const md=showYear||parts.length<2?date:Number(parts.at(-2))+' 月 '+Number(parts.at(-1))+' 日'
  const relative=review?'':j.days===0?'今天':j.days===1?'明天':''
  const label=clock?(relative||md)+' '+clock.beijing.slice(11):relative?relative+'截止':md
  const note=joined(kind==='申请'?'':kind,review?'仅月日':j.days<0?'节点已过':'',clock?'北京时间':'',j.multiple_dates?'多节点':'')
  const tooltip=joined(kind,day,review?'仅月日':clockText(j)||timing(j),j.deadline_text)
  const warning=j.eligible===0?'条件不满足':j.recheck?.status==='closed'?'复核时关闭':''
  const urgency=review?'amber':j.days<0?'muted':j.days===0?'red':''
  return (day?`<div class="${urgency}" title="${tooltip}">${h(label)}</div>${note?`<small>${note}</small>`:''}`:'')+
    (warning?`<small class="red">${warning}</small>`:'')
}

function row(j){
  const id=byId(j),g=j.guide
  const check=`<input type="checkbox" data-dec-check="${j.id}" aria-label="选择比较 ${j.id}" ${selected.has(j.id)?'checked':''}>`
  const heart=j.favorite?`<span class="hearted" title="心动">${icon('heart',13)}</span>`:''
  const stats=j.comparison
  const showEstimate=sort==='interest_estimate'&&j.interest_estimate!=null
  const mark=showEstimate?'比较倾向 '+j.interest_estimate+'/100':
    sort==='priority'&&j.priority!=null?priorityHint(j):j.interest!=null?'兴趣 '+j.interest+'/10':''
  const record=showEstimate&&stats?.rated?`${stats.wins} 胜 ${stats.ties} 平 ${stats.losses} 负`:''
  const stage=j.effective_track==='open'||isApplied(j)?j.application:tracks[j.effective_track]
  const status=joined(stage==='未申请'?'':sourceText(stage),mark,record)
  const step=g?.done||g?.resume_on?inferNext(j):j.plan||inferNext(j)
  const process=g?btn(g.active?'guide-start':'guide-info',g.started?'继续':g.active?'处理':'查看','','list-action',id):''
  return `<tr class="dec-row" data-act="detail" ${id}>
    <td>${listIdentity(j,check,heart,status)}</td>
    <td class="list-date">${listDate(j)}</td>
    <td class="dec-next"><div title="${h(step)}">${h(step)}</div></td>
    <td><div class="list-ops">${process}
      ${btn('dec-plan',g?'':'编辑计划',g?'pencil':'','list-action dec-edit',`${id} aria-label="编辑计划" title="编辑计划"`)}
    </div></td>
  </tr>`
}
export function decisionPage(){
  const total=S.jobs.filter(isCandidate)
  const jobs=visible(), pool=S.jobs.filter(chosen())
  selected=new Set(jobs.filter(j=>selected.has(j.id)).map(j=>j.id))
  const counts=groups.map(([key,name,ic,test])=>`<button type="button" class="dec-tab" data-act="dec-tab" data-group="${key}" aria-pressed="${group===key}">
    ${icon(ic,16)}${name}<span>${S.jobs.filter(test).length}</span></button>`).join('')
  const opts=Object.entries(filters).filter(([key])=>group!=='sent'||['all','fav','unplanned'].includes(key)).map(([key,[name,test]])=>[key,name+' '+pool.filter(test).length])
  const active=[]
  if(group!=='all')active.push(btn('dec-clear',groups.find(g=>g[0]===group)[1],'x','list-chip','data-field="group" title="恢复未提交范围"'))
  if(filter!=='all')active.push(btn('dec-clear',filters[filter][0],'x','list-chip','data-field="filter" title="移除跟进筛选"'))
  return heading('申请决策',`${total.length} 个未提交 · ${total.filter(j=>j.favorite).length} 个心动`,goBtn('home','回到今日','arrow-left','ghost list-back'))+
    `<div class="dec-page">
      <div class="spread list-tools">
        <div class="row">
          ${btn('dec-filters','筛选'+(active.length?' '+active.length:''),'adjustments-horizontal','',`aria-expanded="${expanded}" aria-controls="dec-options"`)}
          ${select('dec-sort',orders,sort,'aria-label="决策排序"')}
          ${btn('dec-help','','info-circle','ghost','title="排序说明" aria-label="排序说明"')}
        </div>
        <div class="row"><span class="muted small">共 ${jobs.length} 个岗位</span>
          <span class="row" id="dec-pair">${pairControl()}</span></div>
      </div>
      <div id="dec-options" class="list-options" ${expanded?'':'hidden'}>
        <nav class="row" aria-label="申请范围">${counts}</nav>
        ${select('dec-filter',opts,filter,'aria-label="跟进筛选"')}
      </div>
      ${active.length?`<div class="row list-chips">${active.join('')}</div>`:''}
      ${jobs.length?`<table class="list-table dec-list" aria-label="申请决策">
        <thead><tr class="dec-head"><th>学校与岗位</th><th>下一节点</th><th>下一步</th><th>操作</th></tr></thead>
        <tbody>${jobs.map(row).join('')}</tbody></table>`:
        empty('该范围暂无岗位','换个筛选条件，或从待选岗位中补充申请信息。',btn('dec-tab','全部候选','list','','data-group="all"')+goBtn('shortlist','待选岗位','bookmark'))}
    </div>`
}
export function decisionAction(action,el){
  if(action==='dec-filters'){
    expanded=!expanded
    el.setAttribute('aria-expanded',String(expanded))
    $('#dec-options').hidden=!expanded
    return
  }
  if(action==='dec-clear'){
    if(el.dataset.field==='group')group='all'
    else filter='all'
    return render()
  }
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
    <div><h3>今日推荐顺序</h3><p>保留上次处理与置顶的岗位，然后按日期和申请行动排序。推荐分根据已有信息折算，不会写入兴趣分。</p>${btn('guide-help','查看完整排序依据','info-circle')}</div>
    <div><h3>范围与日期</h3><p>未提交包含未申请和准备申请的待选岗位。日期不完整、14 天内和导师线索可能重叠。已投跟进仅含未归档记录。系统按原表描述识别线索，可在编辑计划中改为申请路线或暂缓。</p></div>
    <div><h3>比较倾向 / 100</h3><p>100 ×（胜 + 平 ÷ 2 + 2）÷（胜 + 平 + 负 + 4）。包含历轮与其他岗位的比较，以两胜两负作初始权重，跳过和双弃不计。勾选两项可直接比较。</p></div>
    <div><h3>申请优先级 / 10</h3><p>个人兴趣、AI 匹配度、节点紧迫度的权重依次为 ${S.settings.priority.join('%、')}%。可在设置中调整。比较倾向不会代填兴趣分。暂缓、导师线索、不满足条件和明确已过期时不计算。</p></div>
    <p class="inset small">日期来源于导入资料、岗位复核或手动修改。月日提醒不参与紧迫度计算，请复核官方要求和当地截止时间。系统给出的下一步建议不会写入个人计划。</p></div>`)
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
