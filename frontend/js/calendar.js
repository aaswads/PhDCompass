// Missing years remain review notes and never enter the iCalendar file.
import {S,$,h,btn,byId,icon,heading,select,joined,modal,closeModal,post,render,refresh,toast,findJob,guideOrder,onCalendar} from './core.js'
import {institution} from './institution.js'

const endpoint='/api/calendar/reminders'
const filters={all:'全部类型',deadline:'截止节点',reminder:'个人提醒',contact:'导师跟进',resume:'恢复任务'}
const modes={month:'月历',list:'日程',review:'核对月日',completed:'已完成'}
const weekday=['一','二','三','四','五','六','日']
let scope=0, day='', mode='month', type='all'
const jobLabel=j=>['#'+j.id,j.school,j.title].filter(Boolean).join(' · ')
const dateOf=value=>new Date(value+'T00:00:00Z')
const iso=d=>d.toISOString().slice(0,10)
const digits=n=>String(n).padStart(2,'0')
const canExport=e=>e.day.length===10&&!e.done&&!past(e)
function past(e){
  if(e.day!==S.today)return e.day<S.today
  return !!e.time&&Date.parse(`${e.day}T${e.time}:00+08:00`)<=Date.now()
}
function monthStart(offset){
  const date=dateOf(day)
  date.setUTCDate(1)
  date.setUTCMonth(date.getUTCMonth()+offset)
  return date
}
function selectedJobs(){
  return S.jobs.filter(onCalendar).sort(guideOrder)
}

export function calendarItems(jobs){
  const all=[]
  for(const job of jobs.filter(onCalendar)){
    const add=(source,id,title,fields)=>all.push({...fields,job,source,title,uid:`${source}-${job.id}-${id}`})
    for(const [i,node] of (job.calendar_nodes||[]).entries()){
      add('deadline',i,node.kind+'截止',node)
    }
    for(const item of job.reminders||[])add('reminder',item.id,item.title,item)
    if(job.contact_summary?.next_on)add('contact',1,'导师跟进',{day:job.contact_summary.next_on})
    if(job.guide?.resume_on)add('resume',1,'恢复申请任务',{day:job.guide.resume_on})
  }
  return all.sort((a,b)=>a.day.localeCompare(b.day)||(a.time||'99').localeCompare(b.time||'99')||guideOrder(a.job,b.job))
}

function events(){
  return calendarItems(scope?S.jobs.filter(j=>j.id===scope):S.jobs)
}
function filtered(items){
  return type==='all'?items:items.filter(e=>e.source===type)
}
const label=e=>e.source==='deadline'?e.title:filters[e.source]
const brief=e=>`${e.time?e.time+' ':''}#${e.job.id} ${e.job.school||''} · ${e.title}`

function dayHighlights(list){
  const groups=new Map()
  for(const e of list){
    const key=e.source+'-'+e.title
    if(!groups.has(key))groups.set(key,{source:e.source,title:e.source==='deadline'?e.kind:e.title,count:0})
    groups.get(key).count++
  }
  const shown=[...groups.values()].slice(0,2)
  const more=list.length-shown.reduce((n,g)=>n+g.count,0)
  return shown.map(g=>`<span class="cal-tiny cal-${g.source}"><span class="ellipsis">${h(g.title)}</span>${g.count>1?' ×'+g.count:''}</span>`).join('')+
    (more?`<small>+${more}</small>`:'')
}

function eventRow(e){
  const job=e.job, reminder=e.source==='reminder', unclear=e.day.length===5
  const late=!unclear&&past(e)
  const status=e.done?'已完成':!late?'':e.source==='deadline'?'节点已过':'已逾期'
  const time=e.time?'北京 '+e.time:''
  const attr=`data-reminder="${e.id}"`
  const links=reminder?
    btn('cal-toggle',e.done?'恢复':'完成',e.done?'restore':'check','',attr)+btn('cal-edit','编辑','pencil','ghost',attr):
    e.source==='contact'?btn('contact-open','联系记录','users','',byId(job)):
    e.source==='resume'?btn('guide-info','查看任务','list','',byId(job)):
    btn('dec-plan','编辑节点','pencil','',byId(job))+(unclear?'':btn('mat-open','材料','file-text','ghost',byId(job)))
  const {name,alias}=institution(job)
  const clock=joined(mode==='month'?'':e.day,time)
  return `<article class="cal-row cal-${e.source}">
    <div class="row cal-meta small"><span class="cal-label">${h(label(e))}</span>
      ${clock?`<span>${clock}</span>`:''}${status?`<span class="${e.done||e.source==='deadline'?'muted':'amber'}">${status}</span>`:''}</div>
    <div>${reminder?`<h3>${h(e.title)}</h3>`:''}
      <button class="cal-job" data-act="detail" ${byId(job)} title="${h(jobLabel(job))}">
        <strong>${h(name||'#'+job.id)}</strong><small>${joined(name?'#'+job.id:'',alias,job.title)}</small>
      </button>
      ${e.local?`<div class="small muted">当地 ${joined(e.local,e.timezone)}</div>`:''}
    </div>
    <div class="row">${links}</div></article>`
}

function monthGrid(items){
  const first=monthStart(0), last=monthStart(1)
  last.setUTCDate(0)
  const prefix=day.slice(0,8), pad=(first.getUTCDay()+6)%7
  const length=last.getUTCDate(), size=Math.ceil((pad+length)/7)*7
  const cells=Array.from({length:size},(_,i)=>{
    const n=i+1-pad
    if(n<1||n>length)return '<span class="cal-blank"></span>'
    const date=prefix+digits(n), list=items.filter(e=>e.day===date)
    const caption=list.map(brief).join('\n')
    return `<button type="button" class="cal-day" data-act="cal-day" data-day="${date}" aria-controls="cal-selection" title="${h(caption)}"
      aria-label="${date}，${list.length} 项" aria-pressed="${date===day}" ${date===S.today?'aria-current="date"':''}>
      <span class="cal-number">${n}</span>
      ${dayHighlights(list)}
      ${list.length?`<span class="cal-dots">${list.slice(0,3).map(e=>`<i class="cal-${e.source}"></i>`).join('')}</span>`:''}
    </button>`
  }).join('')
  const y=first.getUTCFullYear(), m=first.getUTCMonth()+1
  const selected=items.filter(e=>e.day===day)
  const next=items.filter(e=>e.day>day&&!past(e)).slice(0,3)
  return `<div class="cal-layout">
    <section class="cal-month">
      <div class="spread cal-header"><h2>${y} 年 ${m} 月</h2>
        <div class="row">${btn('cal-prev','','arrow-left','ghost square','aria-label="上月" '+(y===1&&m===1?'disabled':''))}
        ${btn('cal-now','今天')}${btn('cal-next','','arrow-right','ghost square','aria-label="下月" '+(y===9999&&m===12?'disabled':''))}</div></div>
      <div class="cal-grid">${weekday.map(w=>`<span class="cal-week">${w}</span>`).join('')}${cells}</div>
      <div class="row cal-key small">${Object.entries(filters).slice(1).map(([k,v])=>`<span class="cal-${k} cal-label">${v}</span>`).join('')}</div>
    </section>
    <section class="cal-side" id="cal-selection">
      <div class="spread cal-header"><h2>${m} 月 ${dateOf(day).getUTCDate()} 日 <small>周${weekday[(dateOf(day).getUTCDay()+6)%7]}</small></h2>
      ${btn('cal-new','','plus','ghost square',`aria-label="为 ${day} 添加提醒" title="添加提醒" data-day="${day}" ${selectedJobs().length?'':'disabled'}`)}</div>
      ${selected.map(eventRow).join('')||'<p class="cal-nothing muted">这天没有日程</p>'}
      ${next.length?`<div class="cal-soon"><h3>接下来</h3>
        ${next.map(e=>`<button data-act="cal-day" data-day="${e.day}">
        <time class="small" datetime="${e.day}">${h(e.day.slice(0,4)===day.slice(0,4)?e.day.slice(5):e.day)}</time>
        <span class="cal-summary cal-${e.source}" title="${h(brief(e))}">
          <strong class="ellipsis">${joined(e.time,e.title)}</strong><small class="ellipsis">${h(institution(e.job).name||'#'+e.job.id)}</small>
        </span>${icon('chevron-right',15)}</button>`).join('')}</div>`:''}
    </section>
  </div>`
}

function agenda(title,items,whenEmpty){
  return `<section class="cal-agenda"><h2 class="cal-header">${h(title)} <span class="muted small">${items.length}</span></h2>
    ${items.map(eventRow).join('')||`<p class="cal-nothing muted">${h(whenEmpty)}</p>`}</section>`
}

function handleFilter(event){
  if(event.target.id==='cal-job'){
    scope=Number(event.target.value)
    if(scope)S.workJob=scope
    mode=scope?'list':'month'
    type='all'
    day=S.today
  }else if(event.target.id==='cal-type')type=event.target.value
  else return
  render()
}

export function calendarForWorkJob(){
  if(!scope&&S.workJob&&selectedJobs().some(j=>j.id===S.workJob)){
    scope=S.workJob
    mode='list'
  }
}

export async function calendarPage(){
  if(typeof document!=='undefined')document.addEventListener('change',handleFilter)
  const jobs=selectedJobs()
  if(scope&&!jobs.some(j=>j.id===scope))scope=0
  if(!day)day=S.today
  const all=events()
  const hints=all.filter(e=>e.day.length===5)
  const complete=all.filter(e=>e.done).reverse()
  const items=filtered(all).filter(e=>!e.done&&e.day.length===10)
  const overdue=items.filter(e=>e.source!=='deadline'&&past(e))
  const dated=mode==='month'||mode==='list'
  const due=items.filter(canExport)
  const buttons=(dated?btn('cal-export','导出日历','download','',due.length?'':'disabled'):'')+
    btn('cal-new','新增提醒','plus','primary',jobs.length?'':'disabled')
  let body
  if(mode==='review'){
    body=agenda('仅有月日，核对年份后再安排',hints,'当前范围没有仅含月日的节点')
  }else if(mode==='completed'){
    body=agenda('已完成的个人提醒',complete,'完成个人提醒后可在这里恢复')
  }else if(mode==='month'){
    body=monthGrid(items)
  }else{
    const history=items.filter(e=>e.source==='deadline'&&past(e)).reverse()
    body=(overdue.length?agenda('逾期提醒',overdue):'')+agenda('今天及以后',due,'当前范围没有后续日程')+
      (history.length?`<details class="cal-history"><summary>查看已过节点 · ${history.length}</summary>${agenda('已过节点',history)}</details>`:'')
  }
  const tabs=Object.entries(modes).map(([k,v])=>{
    const count=k==='review'?hints.length:k==='completed'?complete.length:0
    return btn('cal-mode',v+(count?' '+count:''),'','',`data-mode="${k}" aria-pressed="${k===mode}"`)
  }).join('')
  return heading('申请日历','时刻按北京时间显示',buttons)+
    `<div class="stack cal-page"><div class="spread cal-tools"><div class="cal-tabs">${tabs}</div>
     <div class="row cal-controls">${scope?btn('cal-all','全部岗位','list','ghost'):''}${select('cal-job',[[0,'全部岗位'],...jobs.map(j=>[j.id,jobLabel(j)])],scope,'aria-label="选择日历岗位"')}
     ${dated?select('cal-type',Object.entries(filters),type,'aria-label="筛选日程类型"'):''}</div></div>
     ${mode==='month'&&overdue.length?btn('cal-mode','查看逾期提醒 · '+overdue.length,'calendar-event','cal-late','data-mode="list"'):''}
     ${body}<p class="muted small">仅有日期时保留原文，缺少年份的节点请在「核对月日」查看。完成个人提醒不会改变申请状态。</p></div>`
}

export function leaveCalendar(){
  document.removeEventListener('change',handleFilter)
  day=''
  scope=0
  mode='month'
  type='all'
}

function editor(item,selectedDay){
  const jobs=selectedJobs()
  modal(item?'编辑个人提醒':'新增个人提醒',`<form class="stack" id="cal-form">
    <label>关联岗位${select('cal-for',[[0,'请选择岗位'],...jobs.map(j=>[j.id,jobLabel(j)])],item?.job_id||scope,item?'disabled':'')}</label>
    <label>提醒日期<input id="cal-date" type="date" required min="0001-01-01" max="9999-12-31" value="${h(selectedDay||item?.day||S.today)}"></label>
    <label>提醒内容<input id="cal-title" required maxlength="140" placeholder="例如，核对推荐信进度" value="${h(item?.title)}"></label>
    <div class="spread">${item?btn('cal-delete','删除','trash','danger',`data-reminder="${item.id}"`):'<span></span>'}
      <div class="row">${btn('close','取消')}${btn('cal-save','保存提醒','check','primary',item?`data-reminder="${item.id}"`:'')}</div>
    </div></form>`)
  const form=$('#cal-form')
  form.oninput=form.onchange=()=>{form.dataset.workDirty='yes'}
  form.onsubmit=e=>{e.preventDefault();form.querySelector('[data-act=cal-save]').click()}
  $(scope||item?'#cal-title':'#cal-for').focus()
}

async function changeReminder(action,el){
  const id=Number(el.dataset.reminder)
  const item=id&&events().find(e=>e.source==='reminder'&&e.id===id)
  if(id&&!item)throw new Error('提醒已变化，请刷新后重新选择')
  if(action==='cal-edit')return editor(item)
  let message,body=item?{job_id:item.job_id,version:item.version}:{}
  if(action==='cal-toggle'){
    body.action=item.done?'reopen':'done'
    message=item.done?'已恢复提醒':'已完成提醒，可在已完成中恢复'
  }else if(action==='cal-delete'){
    if(!confirm('确定删除这条个人提醒？'))return
    body.action='delete'
    message='已删除个人提醒'
  }else{
    if(!$('#cal-form').reportValidity())return
    if(!Number($('#cal-for').value))throw new Error('请选择关联岗位')
    const title=$('#cal-title').value.trim()
    if(!title)throw new Error('请填写提醒内容')
    body={...body,title,day:$('#cal-date').value,job_id:Number($('#cal-for').value)}
    if(item)body.action='edit'
    message='已保存提醒'
  }
  await post(id?endpoint+'/'+id:endpoint,body)
  if(S.page!=='calendar')return
  if($('#cal-form')){
    delete $('#cal-form').dataset.workDirty
    closeModal()
  }
  if(action==='cal-save'||body.action==='reopen'){
    day=body.day||item.day
    if(body.job_id)S.workJob=body.job_id
    if(scope)scope=body.job_id
    mode=item?.done&&action==='cal-save'?'completed':'month'
    type='all'
  }
  await refresh()
  toast(message)
}

// RFC 5545 uses CRLF and 75-octet lines, including continuation spaces.
function fold(line){
  const encoder=new TextEncoder()
  let length=0, result=''
  for(const char of line){
    const bytes=encoder.encode(char).length
    if(length+bytes>75){result+='\r\n ';length=1}
    result+=char
    length+=bytes
  }
  return result
}
const utc=date=>date.toISOString().replace(/[-:]/g,'').replace(/\.\d+Z$/,'Z')
const escaped=s=>s.replace(/([\\;,])/g,'\\$1').replace(/\r\n?|\n/g,'\\n')
export function ics(items){
  const stamp=utc(new Date())
  const lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//PhD Compass//Calendar//ZH']
  for(const e of items.filter(canExport)){
    const start=e.time?'DTSTART:'+utc(new Date(`${e.day}T${e.time}:00+08:00`)):'DTSTART;VALUE=DATE:'+e.day.replaceAll('-','')
    lines.push('BEGIN:VEVENT','UID:'+e.uid+'@phd-compass.local','DTSTAMP:'+stamp,start,
      'SUMMARY:'+escaped(e.title+' · '+jobLabel(e.job)),'TRANSP:TRANSPARENT','END:VEVENT')
  }
  lines.push('END:VCALENDAR')
  return lines.map(fold).join('\r\n')+'\r\n'
}
function exportDialog(){
  const items=filtered(events()).filter(canExport)
  if(!items.length){toast('没有可导出的日程');return}
  modal('导出日历',`<div class="stack"><p>${joined(scope?jobLabel(findJob(scope)):'全部岗位',filters[type])}</p>
    <p>导出当前筛选范围内从今天起的 ${items.length} 项日程，包含后续月份。仅有月日、已过时刻和已完成的提醒会跳过。</p>
    <p class="muted small">.ics 文件包含岗位名称和日程标题。仅有日期的节点会显示为全天。文件保存在本机，后续变化需要重新导出。</p>
    <div class="spread">${btn('close','取消')}${btn('cal-download','下载 .ics','download','primary')}</div></div>`)
}
export async function calendarAction(action,el){
  const data=el.dataset
  if(action==='cal-open'){
    scope=Number(data.id)||0
    if(scope)S.workJob=scope
    day=data.day||S.today
    mode=scope&&!data.day?'list':'month'
    type='all'
    if(S.page!=='calendar'){location.hash='calendar';return}
    closeModal()
  }else if(action==='cal-all'){
    scope=0;day=S.today;mode='month';type='all'
  }else if(action==='cal-mode'){
    mode=data.mode
  }else if(action==='cal-next'||action==='cal-prev'){
    day=iso(monthStart(action==='cal-next'?1:-1))
  }else if(action==='cal-now')day=S.today
  else if(action==='cal-day')day=data.day
  else if(action==='cal-new')return editor(null,data.day||day)
  else if(action==='cal-export')return exportDialog()
  else if(action==='cal-download'){
    const url=URL.createObjectURL(new Blob([ics(filtered(events()))],{type:'text/calendar;charset=utf-8'}))
    const link=document.createElement('a')
    link.href=url;link.download='PhD-Compass-'+S.today+'.ics'
    link.click()
    setTimeout(()=>URL.revokeObjectURL(url),3000)
    closeModal()
    return
  }else return changeReminder(action,el)
  await render()
  if(S.page!=='calendar')return
  // Rendering replaces the buttons. Keep keyboard navigation within the calendar.
  if(action==='cal-day'||action==='cal-now'||action==='cal-all'){
    $('.cal-day[aria-pressed="true"]')?.focus({preventScroll:true})
  }else if(action==='cal-mode'){
    $('.cal-tabs [aria-pressed="true"]')?.focus({preventScroll:true})
  }else if(action==='cal-prev'||action==='cal-next'){
    $(`.cal-month [data-act="${action}"]`)?.focus({preventScroll:true})
  }
}
