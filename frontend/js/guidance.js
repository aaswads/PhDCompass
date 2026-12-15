import {S,$,h,icon,btn,byId,goBtn,empty,joined,safeLink,deadline,dueSoon,isCandidate,guideOrder,reviewFirst,clockText,
  findJob,post,render,toast,modal,closeModal,refresh,workLinks,onCalendar} from './core.js'
import {sourceText} from './fields.js'
import {institution} from './institution.js'
import {engraving} from './engraving.js'
import {weekPanel,selectWeekDay} from './homeWeek.js'

const groups=['立即处理','优先准备','核对条件','联系导师','已投跟进','暂缓','今日已处理']
let tab='全部', expanded=false
const ordered=()=>S.jobs.filter(j=>j.guide).sort(guideOrder)
const category=g=>g.done?'今日已处理':g.resume_on?'暂缓':g.group
const name=j=>j.school||j.title||'#'+j.id
const reason=j=>joined(j.favorite?'已心动':'',j.guide.reason,j.guide.pinned?'手动置顶':'')
const action=(j,label,cls='')=>btn(j.guide.active?'guide-start':'guide-info',label,'arrow-right',cls,byId(j))
const heart=j=>j.favorite?`<span class="focus-heart" aria-label="心动">${icon('heart',13)}</span>`:''
const flag=g=>`<span class="task-label ${g.active&&g.group==='立即处理'?'urgent':''}">${h(category(g))}</span>`
const nextStep=j=>j.plan&&j.guide.active?j.plan:j.guide.step
const actionDate=j=>j.guide.group==='已投跟进'?'':deadline(j)
const todayDue=()=>S.jobs.filter(j=>dueSoon(j)&&j.days===0).sort(guideOrder)
const status=g=>g.resume_on?g.resume_on+' 恢复':g.done?'今天已处理':g.reason

function course(j){
  const title=j.school?j.title:''
  const advisor=j.advisor||''
  const known=advisor.replace(/[（(].*$/,'').trim()
  return joined(title,known&&title?.includes(known)?'':advisor)
}

function nextLabel(j){
  const g=j.guide
  if(g.started)return '继续上次'
  if(j.plan)return '查看计划'
  if(g.attention&&g.group!=='立即处理')return '查看提醒'
  if(g.group==='已投跟进')return j.application==='面试中'?'准备面试':'跟进申请'
  if(g.group==='联系导师')return '核实招生信息'
  if(reviewFirst(j))return '核对年份'
  if(j.recheck?.status==='uncertain')return '核对受理状态'
  if(j.due_kind==='奖学金')return '核对资助条件'
  if(j.due_kind==='推荐信')return '检查推荐信'
  if(j.due_kind==='导师')return '核对联系要求'
  if(g.group==='优先准备')return g.ready?'核对附件':'准备材料'
  return g.group==='核对条件'?g.reason:'核对申请要求'
}

function when(j,hero=false){
  const g=j.guide
  if(g.group==='已投跟进'||g.group==='联系导师'||g.attention&&g.group!=='立即处理')
    return h(g.reason)
  if(reviewFirst(j)){
    const [month,day]=(j.review_md||'').split('-')
    const date=month&&day?Number(month)+' 月 '+Number(day)+' 日':''
    return `<span class="amber">${joined(date,hero?'仅月日':'')}</span>`
  }
  if(!j.due)return hero?h(g.reason):''
  const clock=j.deadline_clock
  const day=clock?.beijing?.slice(0,10)||j.due
  let date=day
  if(j.days===0)date='今天'
  else if(j.days===1)date='明天'
  else if(day.slice(0,4)===S.today.slice(0,4))date=Number(day.slice(5,7))+' 月 '+Number(day.slice(8))+' 日'
  const kind=j.due_kind==='申请'?'':j.due_kind||''
  const time=clock?(hero?' 北京时间 ':' ')+clock.beijing.slice(11):''
  const suffix=hero||(!clock&&j.days<=1)?(clock?' ':'')+kind+'截止':''
  const value=date+time+suffix
  return `<span class="${j.days===0?'red':''}" title="${joined(j.due_kind,clockText(j)||day)}">${h(value)}</span>`
}

function focus(j){
  const g=j.guide, {name:school,alias}=institution(j)
  const headline=school||name(j)
  const start=g.started?'继续上次':j.plan||g.attention||g.group!=='立即处理'?nextLabel(j):'查看申请要求'
  return `<section class="today-focus" data-focus-id="${j.id}">
    <div class="focus-art" aria-hidden="true">${engraving()}</div>
    <div class="row focus-label"><strong>${icon('compass',17)} ${g.started?'上次处理到这里':'今日优先'}</strong>
      <span>${when(j,true)}</span>${g.pinned?'<b>已置顶</b>':''}</div>
    <h2 class="${headline.length>35?'long-name':''}"><button type="button" data-act="detail" ${byId(j)} title="查看岗位详情 · #${j.id}">${h(headline)}${alias?`<small>${h(alias)}</small>`:''}${heart(j)}</button></h2>
    <div class="focus-title">${course(j)}</div>
    <p>${h(nextStep(j))}</p>
    <div class="row focus-tools"><button type="button" class="primary" data-act="guide-start" ${byId(j)} title="${g.started?'继续上次':'开始今日申请'}">${h(start)} ${icon('arrow-right',17)}</button>
      ${btn('guide-info','为什么先看','','ghost',byId(j))}
      ${btn('guide-defer','改天处理','','ghost',byId(j))}</div>
  </section>`
}

function alternatives(list){
  return `<section class="today-next"><div class="spread next-header"><h2>接下来</h2>
    <a href="#decision" class="textlink">全部申请 ${icon('arrow-right',16)}</a></div>
  ${list.slice(1,6).map((j,i)=>`<button type="button" data-act="detail" ${byId(j)}>
    <span class="next-number">0${i+2}</span><span class="next-body"><b>${h(institution(j).name||name(j))}${heart(j)}</b>
    <span class="muted" title="${course(j)}">${course(j)}</span></span>
    <span class="next-action" title="${h(nextStep(j))}">${h(nextLabel(j))}<small>${when(j)}</small></span>
    ${icon('chevron-right',16)}</button>`).join('')||'<p class="muted">完成当前任务后，今天的队列就处理完了。</p>'}</section>`
}

function queueItem(j){
  const g=j.guide
  return `<article class="task-row" data-task="${j.id}">
    <div class="task-index">${g.active?String(g.rank).padStart(2,'0'):icon(g.done?'check':'calendar-event',17)}</div>
    <div class="task-job"><button class="link-title" data-act="detail" ${byId(j)} title="${h(j.title)}">${h(name(j))}</button>${heart(j)}
      <div class="ellipsis muted small">#${j.id} ${j.school?h(j.title):''}</div></div>
    <div>${flag(g)}<div class="muted small">${h(status(g))}</div></div>
    <div class="task-text">${h(g.active?(j.plan||g.step):g.step)}</div>
    <div class="row">${g.done||g.resume_on?btn('guide-restore','恢复','restore','',byId(j)):action(j,g.started?'继续':g.active?'处理':'查看',g.started?'primary':'')}</div></article>`
}

export function personalReminders(){
  const items=[]
  for(const job of S.jobs.filter(onCalendar)){
    const next=job.contact_summary?.next_on
    if(next&&next<=S.today)items.push({job,day:next,title:'跟进导师联系'})
    for(const r of job.reminders||[]){
      if(!r.done&&r.day<=S.today)items.push({job,day:r.day,title:r.title,id:r.id})
    }
  }
  if(!items.length)return ''
  items.sort((a,b)=>a.day.localeCompare(b.day)||guideOrder(a.job,b.job))
  const row=({job,day,title,id})=>`<div class="notice-line">
    <b class="${day===S.today?'':'amber'}">${day===S.today?'今天':h(day)}</b>
    <div><strong>${h(title)}</strong><div class="muted small">${joined('#'+job.id,name(job))}</div></div>
    <div class="row">${id?btn('cal-open','查看','calendar-event','ghost',byId(job)+' data-day="'+h(day)+'"')+
      btn('guide-ack','完成','check','',byId(job)+' data-reminder="'+id+'"'):
      btn('contact-open','跟进导师','users','',byId(job))}</div></div>`
  return `<section class="panel notices"><div class="spread"><h2>我的提醒 <span class="muted small">${items.length}</span></h2>
    <a href="#calendar" class="textlink">全部日程 ${icon('arrow-right',15)}</a></div>
    ${items.slice(0,2).map(row).join('')}
    ${items.length>2?`<details><summary>还有 ${items.length-2} 项提醒</summary>${items.slice(2).map(row).join('')}</details>`:''}</section>`
}

export function todayPanel(c){
  const all=ordered(), active=all.filter(j=>j.guide.active), first=active[0]
  const done=all.filter(j=>j.guide.done).length
  const soon=S.jobs.filter(dueSoon)
  const saved=soon.filter(j=>!j.guide?.active&&j.guide)
  const counts=groups.map(k=>[k,all.filter(j=>category(j.guide)===k).length])
  if(!counts.some(([key,n])=>key===tab&&n))tab='全部'
  const rows=tab==='全部'?all:all.filter(j=>category(j.guide)===tab)
  const due=todayDue()
  const quick=`<div class="today-counts">
    <button data-act="guide-today" ${due.length?'':'disabled'}>${icon('calendar-event')}今天截止 <b>${due.length}</b></button>
    <a href="#due">${icon('list')}14 天内提醒 <b>${soon.length}</b></a>
    <a href="#favorites">${icon('heart')}心动 <b>${c.favorites}</b></a>
    <a href="#applied">${icon('send')}已申请 <b>${c.applied}</b></a>
    ${c.discovery?`<a href="#discovery">${icon('stack-2')}继续筛选 <b>${c.discovery}</b></a>`:''}
    <button data-act="guide-tab" data-group="今日已处理" ${done?'':'disabled'}>${icon('circle-check')}今日已处理 <b>${done}</b></button>
  </div>`
  const idle=all.length?empty('今天没有其他行动','可以查看已处理和暂缓的岗位，随时恢复。',goBtn('decision','查看申请决策','list')):
    empty('还没有可推进的申请','把感兴趣的岗位加入待选后，这里会给出第一步。',
      c.discovery?goBtn('discovery','开始筛选','stack-2','primary'):goBtn('pool','更新候选池','search','primary'))
  const open=typeof document!=='undefined'&&$('#tasks[open]')
  return `<div class="today">
    ${first?focus(first):''}
    ${personalReminders()}
    ${saved.length?`<div class="task-alert">${icon('calendar-event')}<a href="#due">未来 14 天还有 ${saved.length} 个已处理或推迟的节点，查看日期</a></div>`:''}
    <div class="today-grid">${first?alternatives(active):idle}
      <section class="week-schedule">${weekPanel()}</section></div>
    ${quick}
    ${all.length?`<details class="task-queue" id="tasks" ${open?'open':''}>
      <summary>申请队列 <span class="muted small">${active.length} 项可处理</span></summary>
      <div class="row">${btn('guide-help','排序依据','info-circle','ghost')}${btn('recheck-open','复核近期岗位','shield-check','ghost','data-recheck-scope="soon"')}</div>
      <div class="task-tabs" aria-label="按申请行动筛选">${[['全部',all.length],...counts].map(([key,n])=>`<button data-act="guide-tab" data-group="${key}" aria-pressed="${tab===key}" ${n?'':'disabled'}>${key} <span>${n}</span></button>`).join('')}</div>
      <div class="panel task-list">${(expanded?rows:rows.slice(0,6)).map(queueItem).join('')}
      ${rows.length>6?btn('guide-more',expanded?'收起':'展开全部 '+rows.length+' 项',expanded?'chevron-up':'chevron-down','full ghost'):''}</div></details>`:''}
    </div>`
}

export function guideHelp(){
  modal('今日排序依据',`<div class="stack">
    <h3>先处理你选中的岗位</h3><p>上次开始的任务排在最前，接着是手动置顶。已关闭、过期、不满足条件和暂停的岗位不参与推荐。已处理的任务次日恢复，改天处理的任务到指定日期恢复。</p>
    <h3>再看日期和行动类型</h3><p>优先看 3 天内的节点，按北京时间的日历日排列。同一天先看完整日期，再核对缺年份的月日。其后依次是 14 天内的提醒、面试、其他候选、导师线索和已投跟进。只有日期、没有时区的公告保留原日历日。</p>
    <p>今天和更早的个人提醒、导师跟进会排在今天的明确截止之后。完成今日任务不会关闭个人提醒。</p>
    <h3>同一优先级比较已有证据</h3><p>个人倾向 30%、${S.settings.blind?'':'AI 匹配 25%、'}时间紧迫度 20%、复核资助 15%、材料进度 10%。有清单时按已完成项占比计算，空清单沿用手动标记。只用有值的项，按已知权重之和折算成百分制。分数只用于安排查看顺序。</p>
    <p>手填兴趣优先。没有手填时，参考心动、明确偏好、成对比较和历史标签。少于 5 个不同对手时降低比较影响。月日提醒不计算紧迫度，盲选时排除 AI 匹配。</p>
    <p class="inset">今日操作不更改原有兴趣分、申请优先级或投递状态。需要记录提交时，请编辑申请计划。</p></div>`)
}

function breakdown(g){
  if(!g.coverage)return ''
  return `<details class="score-detail"><summary>查看排序依据　${g.score} / 100 · 已知权重 ${g.coverage}%</summary>
    ${g.factors.map(f=>`<div><span>${h(f.name)} · 权重 ${f.weight}%</span><b>${f.value} 分</b><small class="muted">${h(f.note)}</small></div>`).join('')}
    <p class="small muted">各项分数乘以权重，再除以已知权重之和。缺项不计分。</p></details>`
}

function show(j,info=false,previous=null){
  const g=j.guide,check=j.recheck||{}
  const link=safeLink(check.url||j.url,check.url?'查看复核来源':'打开原链接')
  const facts=[['导师',check.advisor||j.advisor],['资助',check.funding||j.funding],['语言',check.language||j.language],
    ['国际生条件',check.international],['资格',check.eligibility||j.eligibility],['材料',check.materials],['申请方式',check.route]]
    .map(([key,val])=>[key,sourceText(val)]).filter(([,val])=>val)
  const restore=g.done||g.resume_on
  const pin=g.pinned?'unpin':'pin'
  const pinControl=g.active||g.pinned?btn('guide-'+pin,g.pinned?'取消置顶':'置顶','bookmark','ghost',byId(j)):''
  const school=institution(j)
  modal((info?'行动建议':'处理申请')+' · #'+j.id,`<div class="stack task-dialog">
    ${previous?`<div class="spread small inset"><span>已记录 #${previous}，继续下一项</span>${btn('guide-back','撤销上一步','arrow-back-up','ghost',`data-id="${previous}"`)}</div>`:''}
    <div><div class="row">${flag(g)}<b>${reason(j)}</b></div><h2>${h(school.name||name(j))}${school.alias?` <small>${h(school.alias)}</small>`:''}</h2>${j.school?`<p>${h(j.title)}</p>`:''}
      <div class="row">${actionDate(j)}${link}</div></div>
    <div class="focus-step"><b>下一步</b><span>${h(g.step)}</span></div>
    ${j.plan?`<div><h3>我的计划</h3><p>${h(j.plan)}</p></div>`:''}
    ${info?breakdown(g).replace('<details ','<details open '):''}
    <div class="row task-tools">${btn('dec-plan','编辑申请计划','pencil','',byId(j))}${btn('detail','岗位详情','file-text','',byId(j))}
      ${btn('recheck-open','复核来源','shield-check','',byId(j))}</div>
    ${workLinks(j)}
    ${!j.materials_summary?.total&&g.active&&isCandidate(j)&&j.effective_track==='open'?`<div class="row ready-toggle"><b>申请材料</b>
      ${[['ready',1,'已备齐'],['missing',0,'有缺项']].map(([a,v,t])=>btn('guide-'+a,t,'','',byId(j)+` aria-pressed="${g.ready===v}"`)).join('')}
      ${g.ready!=null?btn('guide-clear','清空','','ghost',byId(j)):''}</div>`:''}
    ${info?'':breakdown(g)}
    ${facts.length?`<details ${!info&&g.active?'open':''}><summary>申请要求与来源</summary><dl>${facts.map(([k,v])=>`<dt>${k}</dt><dd>${h(v)}</dd>`).join('')}</dl></details>`:''}
    <div class="dialog-actions spread">
     ${g.active?btn('guide-defer','改天处理','calendar-event','',byId(j)):'<span>'+h(status(g))+'</span>'}
     ${restore?btn('guide-restore','恢复到队列','restore','primary',byId(j)):!g.active?btn('close','关闭'):info?action(j,'开始处理','primary'):btn('guide-done','今日已处理，下一项','check','primary',byId(j))}
    </div></div>`,'drawer',pinControl)
}

function deferDialog(j){
  const tomorrow=new Date(Date.parse(S.today)+86400000).toISOString().slice(0,10)
  modal('改天处理 · #'+j.id,`<div class="stack"><h3>${h(name(j))}</h3>
    <div class="row">${actionDate(j)}</div>
    <label>恢复到今日队列的日期<input type="date" id="guide-day" required min="${tomorrow}" value="${tomorrow}"></label>
    <p class="muted">仅调整提醒日期。截止时间和申请状态保持不变，近期节点仍会提示。</p>
    <div class="spread">${btn('close','取消')}${btn('guide-postpone','保存并看下一项','arrow-right','primary',byId(j))}</div></div>`)
}

async function save(id,action,day){
  const data=await post('/api/today',{id,action,resume_on:day})
  if(action==='start')S.workJob=id
  Object.assign(S,data,{guidanceDirty:false,profile:null})
  await render()
  return findJob(id)
}

export async function resumeTask(id){
  await refresh()
  const j=findJob(id)
  if(j?.guide?.started)return show(j)
  const next=ordered().find(j=>j.guide.active)
  if(next)return show(await save(next.id,'start'))
  closeModal()
  toast('已保存岗位信息，今天的队列已处理完')
}

export async function guideAction(command,el){
  const op=command.slice(6),id=Number(el.dataset.id),j=findJob(id)
  if(op==='help')return guideHelp()
  if(op==='week')return selectWeekDay(el.dataset.day)
  if(op==='ack'){
    const r=j?.reminders?.find(r=>r.id===Number(el.dataset.reminder))
    if(!r)return refresh()
    await post('/api/calendar/reminders/'+r.id,{job_id:j.id,version:r.version,action:'done'})
    await refresh()
    return toast('已完成提醒，可在申请日历恢复')
  }
  if(op==='today')return modal('今天截止',`<div class="stack">
    <p class="muted small">有明确时刻和时区的节点按北京时间显示，其余按原文日历日提醒。</p>
    ${todayDue().map(job=>`<div class="stack inset"><b>${h(name(job))} · #${job.id}</b>
      <div>${h(job.title)}</div><div class="spread">${deadline(job)}
      ${job.guide?action(job,job.guide.active?'处理':category(job.guide)):btn('detail','查看详情','file-text','',byId(job))}</div></div>`).join('')}</div>`)
  if(op==='tab'||op==='more'){
    if(op==='tab'){tab=el.dataset.group;expanded=false}
    else expanded=!expanded
    await render()
    const queue=$('#tasks')
    if(queue){
      queue.open=true
      if(el.closest('.today-counts')||!expanded&&op==='more')queue.scrollIntoView({block:'start'})
    }
    return
  }
  if(!j?.guide){closeModal();toast('岗位已离开队列，请重新选择');return}
  if(op==='info')return show(j,true)
  if(op==='defer')return deferDialog(j)
  if(op==='postpone'&&!$('#guide-day').reportValidity())return
  const changed=await save(id,op==='postpone'?'defer':op==='back'?'start':op,$('#guide-day')?.value)
  if(op==='restore'){closeModal();toast('已恢复到申请队列');return}
  if(op==='postpone'||op==='done'){
    const next=ordered().find(j=>j.guide.active)
    if(next)return show(await save(next.id,'start'),false,id)
    modal('今天的队列已处理完',`<div class="stack"><p>今天的操作已保存。申请状态保持不变。</p>
     <div class="row">${btn('guide-back','撤销上一步','arrow-back-up','',byId(j))}${btn('close','完成','check','primary')}</div></div>`)
    return
  }
  show(changed,!changed.guide.started)
}
