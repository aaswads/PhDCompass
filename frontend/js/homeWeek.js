// The server's Shanghai calendar day is a date, regardless of the browser's zone.
import {S,$,h,icon,btn,byId,uniq} from './core.js'
import {calendarItems} from './calendar.js'
import {institution} from './institution.js'

const weekdays='一二三四五六日'
export function weekDates(day){
  const date=new Date(day+'T00:00:00Z')
  date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7)
  return Array.from(weekdays,()=>{
    const current=date.toISOString().slice(0,10)
    date.setUTCDate(date.getUTCDate()+1)
    return current
  })
}
const dayNum=day=>Number(day.slice(-2))
const monthDay=day=>Number(day.slice(5,7))+' 月 '+dayNum(day)
const school=j=>institution(j).name||j.title||'#'+j.id

function agendaRow(attrs,when,what,where,today){
  return `<button type="button" class="week-row ${today?'is-today':''}" ${attrs}>
    <span>${h(when)}</span><span class="week-note"><strong>${h(what)}</strong><small title="${h(where)}">${h(where)}</small></span>
    ${icon('chevron-right',15)}</button>`
}

function summary({date,events,label}){
  const titles=uniq(events.map(e=>e.title))
  const subject=titles.length===1?titles[0]:'日程'
  const headline=(events.length>1?events.length+' 项':'')+subject
  const names=uniq(events.map(e=>school(e.job))).join('、')
  return agendaRow(`data-act="guide-week" data-day="${date}"`,label,headline,names,date===S.today)
}

function dayEvents({date,events}){
  const rows=events.map(e=>{
    const attrs=`data-act="cal-open" data-day="${date}" ${byId(e.job)}`
    const info=[school(e.job),e.job.title].filter(Boolean)
    return agendaRow(attrs,e.time||'',e.title,uniq(info).join(' · '),date===S.today)
  })
  return `<div class="spread week-subhead"><b>${monthDay(date)} 日${events.some(e=>e.time)?' · 北京时间':''}</b>
    ${btn('guide-week','返回本周','','ghost')}</div>
    ${rows.join('')||'<p class="muted">这天没有日程</p>'}
    ${btn('cal-open','在申请日历中查看','calendar-event','ghost',`data-day="${date}"`)}`
}

// Keep the selected day on a home refresh, reset when returning from another page.
function currentDay(){
  if(typeof document==='undefined'||$('.week-strip [aria-current="date"]')?.dataset?.day!==S.today)return ''
  return $('.week-strip [aria-pressed="true"]')?.dataset?.day||''
}

export function weekPanel(selected=currentDay()){
  const dates=weekDates(S.today), today=dates.indexOf(S.today)
  const range=monthDay(dates[0])+' 至 '+(dates[0].slice(0,7)===dates[6].slice(0,7)?dayNum(dates[6]):monthDay(dates[6]))+' 日'
  // Month/day hints deliberately cannot match a fully dated week cell.
  const items=calendarItems(S.jobs).filter(e=>!e.done)
  const days=dates.map((date,i)=>({
    date,events:items.filter(e=>e.day===date),label:i===today?'今天':i===today+1?'明天':'周'+weekdays[i]
  }))
  const chosen=days.find(day=>day.date===selected)
  const strip=days.map(({date,events},i)=>`<button type="button" data-act="guide-week" data-day="${date}"
    aria-label="${date} 星期${weekdays[i]}，${events.length} 项" aria-pressed="${date===selected}"
    ${date===S.today?'aria-current="date"':''} class="${date===(chosen?.date||S.today)?'chosen':''} ${events.length?'has':''}">
    <small>${weekdays[i]}</small><b>${dayNum(date)}</b><i></i></button>`).join('')
  const rows=chosen?dayEvents(chosen):days.slice(today).filter(day=>day.events.length).map(summary).join('')
  return `<div class="spread next-header"><h2>本周日程</h2><small>${range}</small></div>
    <div class="week-strip">${strip}</div><div aria-live="polite">${rows||'<p class="muted">本周接下来没有日程</p>'}</div>`
}

export function selectWeekDay(day){
  const region=$('.week-schedule')
  region.innerHTML=weekPanel(day||'')
  region.querySelector('.week-strip .chosen')?.focus({preventScroll:true})
}
