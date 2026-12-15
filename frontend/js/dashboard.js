import {S,h,btn,icon,goBtn,byId,heading,dueSoon,isApplied,isCandidate,score,timing,dateLabel,dateKind,dateColor,clockText,deadlineOrder,empty,uniq,joined} from './core.js'

import {todayPanel} from './guidance.js'
import {pages,navigation} from './navigation.js'
export {pages}

export function stats(){
  const js=S.jobs.filter(j=>!j.duplicate_of)
  return {all:S.jobs.length,unique:js.length,discovery:js.filter(j=>j.state==='pending').length,shortlist:js.filter(j=>j.state==='shortlist').length,
    favorites:js.filter(j=>j.favorite).length,archive:js.filter(j=>j.state==='archived').length,applied:js.filter(isApplied).length,
    decision:js.filter(isCandidate).length,due:js.filter(dueSoon).length}
}
export function chrome(){
  const {sidebar,toolbar,tabs}=navigation(S.page,stats(),S.settings.theme==='dark')
  document.title=pages[S.page][0]+' · PhD Compass'
  document.documentElement.dataset.theme=S.settings.theme
  document.querySelector('#sidebar').innerHTML=sidebar
  document.querySelector('#toolbar').innerHTML=toolbar
  return tabs
}
function metric(page,label,value,info,ic){
  return `<a class="panel metric" href="#${page}"><div class="spread"><b>${label}</b><i class="symbol">${icon(ic,21)}</i></div>
    <strong>${value}</strong><div class="metric-sub">${info}</div></a>`
}
export function monogram(j){
  const name=j.school||j.title
  if(!name)return ''
  const caps=name.match(/\b[A-Z]{2,4}\b/)?.[0]
  const str=caps||name.replace(/\b(of|at|the|and|in|for)\b/gi,'').match(/\b[A-Z]/g)?.join('').slice(0,3)||name.slice(0,2)
  return `<span class="mono" aria-hidden="true">${h(str)}</span>`
}
function deadlineTable(c){
  const list=S.jobs.filter(dueSoon).sort(deadlineOrder).slice(0,7)
  const blind=S.settings.blind
  return `<section class="panel schedule">
   <div class="panel-head spread"><h2>近期截止 <span class="num">${c.due}</span></h2><a href="#due" class="textlink">查看全部 ${icon('arrow-right',16)}</a></div>
   ${list.length?`<table class="due-table ${blind?'blind':''}"><thead><tr><th>学校与岗位</th>${blind?'':'<th>AI 匹配</th>'}<th>近期节点</th><th aria-label="详情"></th></tr></thead>
   <tbody>${list.map(j=>`<tr data-act="detail" ${byId(j)}>
    <td><div class="job-line">${monogram(j)}<div><button class="link-title" data-act="detail" ${byId(j)}>${h(j.school||j.title||'#'+j.id)}</button><div class="ellipsis muted small" title="${h(j.title)}">${j.school?h(j.title):''}</div></div></div></td>
    ${blind?'':`<td>${j.score==null?'':`<span class="match">${score(j.score)}</span>`}</td>`}
    <td><div class="date-text">${h(dateLabel(j))}</div><span class="remaining ${dateColor(j)}">${joined(dateKind(j),clockText(j)||timing(j))}</span></td>
    <td>${icon('chevron-right',16)}</td></tr>`).join('')}</tbody></table>`:empty('近期没有明确截止日期','未来 14 天没有截止提醒。')}
    <div class="footnote">${icon('info-circle',15)}未来 14 天的节点。缺年份的月日仅供核对，提交前请确认原文与当地时区。</div></section>`
}
function ring(c){
  const groups=[['shortlist','待选岗位','var(--accent)'],['archive','已归档','var(--slate)'],['discovery','未筛选','var(--track)']]
  const pc=c.unique?Math.round(1000*(c.unique-c.discovery)/c.unique)/10:0
  let k=0
  const slices=groups.map(([p,,color])=>{
    const x=c[p]/(c.unique||1)*100, start=k
    k+=x
    return x?`<circle cx="60" cy="60" r="52" fill="none" stroke="${color}" pathLength="100" stroke-width="12" stroke-dasharray="${Math.max(.1,x-.5)} 100" stroke-dashoffset="-${start}"/>`:''
  }).join('')
  return `<section class="panel pad ring-panel"><div class="spread"><h2>筛选进度</h2><span class="muted small">第 ${S.settings.round_id} 轮</span></div>
    <div class="donut"><svg viewBox="0 0 120 120" aria-hidden="true">${slices}</svg><div><strong>${pc}<small>%</small></strong>已分类</div></div>
    ${groups.map(([p,n,color])=>`<a class="legend" href="#${p}"><i style="background:${color}"></i>${n}<b>${c[p]}</b></a>`).join('')}
    ${btn('round','开始新一轮','rotate-clockwise','full')}</section>`
}
function regions(){
  const countries=uniq(S.jobs.map(j=>j.country))
  const top=countries.map(c=>[c,S.jobs.filter(j=>j.country===c).length]).sort((a,b)=>b[1]-a[1]).slice(0,5)
  if(!top.length)return ''
  return `<section class="panel pad"><div class="spread"><h2>国家及地区</h2><span class="muted small">共 ${countries.length} 个</span></div>
   <div class="bars">${top.map(([name,n])=>`<button data-act="region" data-country="${h(name)}"><span>${h(name)}</span><i><i style="width:${n/top[0][1]*100}%"></i></i><b>${n}</b></button>`).join('')}</div></section>`
}
export function dashboard(){
  const c=stats(), last=S.batches[0]
  const day=new Date(S.today+'T00:00:00Z')
  const intro=`${day.getUTCFullYear()} 年 ${day.getUTCMonth()+1} 月 ${day.getUTCDate()} 日 · 星期${'日一二三四五六'[day.getUTCDay()]}`
  const mainAction=c.all?`<a class="textlink" href="#calendar">${icon('calendar-event',16)}申请日历</a>`:goBtn('data','导入工作簿','upload','primary')
  const title=heading('今日申请',intro,mainAction)
  if(!c.all)return title+empty('岗位库为空','在数据中心选择 .xlsx 文件，预览并确认导入。')
  return title+todayPanel(c)+
   `<details class="home-stats"><summary>岗位概览 <span class="muted small">${c.all} 个岗位 · ${c.discovery} 个未筛选</span></summary>
    <div class="metrics">
    ${metric('all','全部岗位',c.all,`最近导入 <em>+${last?.report.new||0}</em>`,'briefcase')}
    ${metric('discovery','未筛选',c.discovery,`本轮初筛 ${S.progress.decided} 个 · 比较 ${S.progress.pairs.length} 对`,'stack-2')}
    ${metric('shortlist','待选岗位',c.shortlist,`已申请 ${c.applied} 个`,'bookmark')}
    ${metric('favorites','心动岗位',c.favorites,'已标记心动的待选岗位','heart')}
   </div><div class="home-grid"><div class="stack">${deadlineTable(c)}
   <section class="panel pad spread"><h2>申请与偏好</h2><div class="row">${goBtn('applied','已申请 ('+c.applied+')','send')}${goBtn('insights','查看偏好','chart-histogram')}</div></section></div>
   <div class="stack">${ring(c)}${regions()}</div></div></details>`
}
