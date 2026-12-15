// Common view helpers. All imported values enter the DOM through h() or textContent.
import {sourceView} from './fields.js'
import {institution} from './institution.js'
export const S = {page:'home', jobs:[], tags:[], pair:[], onlyFav:false, focus:null, showCard:null}
export const $ = s => document.querySelector(s)
export const h = v => String(v ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
export const icon = (name,size=18) => `<svg aria-hidden="true" class="ico" width="${size}" height="${size}"><use href="/assets/sprite.svg#${h(name)}"/></svg>`
export const btn = (action,label,ic='',cls='',attrs='') =>
  `<button type="button" class="${cls}" data-act="${h(action)}" ${attrs}>${ic?icon(ic):''}${h(label)}</button>`
export const select = (id,options,value='',attrs='') =>
  `<select id="${h(id)}" ${attrs}>${options.map(opt=>{
    const [k,v]=Array.isArray(opt)?opt:[opt,opt]
    return `<option value="${h(k)}" ${String(k)===String(value)?'selected':''}>${h(v)}</option>`
  }).join('')}</select>`
export const heading=(title,subtitle,actions='')=>`<div class="heading spread"><div><h1>${h(title)}</h1>${subtitle?`<p>${h(subtitle)}</p>`:''}</div><div class="row">${actions}</div></div>`
export const empty=(title,desc='',actions='')=>`<section class="empty panel">${icon('inbox',36)}<h2>${h(title)}</h2><p class="muted">${h(desc)}</p><div class="row">${actions}</div></section>`
export const goBtn=(page,label,ic='',cls='')=>btn('go',label,ic,cls,`data-page="${page}"`)
export const findJob=id=>S.jobs.find(j=>j.id===Number(id))
export const byId=j=>`data-id="${j.id}"`
export const onCalendar=j=>!j.duplicate_of&&j.state!=='archived'&&!['已录取','已收到拒信','放弃申请'].includes(j.application)
export function workLinks(j){
  const m=j.materials_summary,c=j.contact_summary
  const progress=m?.total?' '+m.done+'/'+m.total:''
  const next=c?.next_on&&onCalendar(j)?' · '+c.next_on:''
  return `<div class="row work-links">
    ${btn('mat-open','材料清单'+progress,'folder-open','',byId(j))}
    ${btn('contact-open','导师联系'+next,'users','',byId(j))}
    ${onCalendar(j)?btn('cal-open','申请日历','calendar-event','',byId(j)):''}
  </div>`
}
export const labels={pending:'未筛选',shortlist:'待选',archived:'已归档',expose:'查看卡片',keep:'加入待选',reject:'归档',skip:'跳过',favorite:'标记心动',unfavorite:'取消心动',undo:'撤销',restore:'恢复岗位',tags:'修改标签',edit:'编辑',application:'更新申请状态',compare:'比较',reorder:'手动排序'}
export const isApplied=j=>!j.duplicate_of&&j.state!=='archived'&&['已申请','等待回复','面试中','已录取','已收到拒信'].includes(j.application)
export const isCandidate=j=>!j.duplicate_of&&j.state==='shortlist'&&['未申请','准备申请'].includes(j.application)
export const isActionable=j=>isCandidate(j)&&(j.effective_track||'open')==='open'&&j.eligible!==0&&!(j.days<0)&&j.recheck?.status!=='closed'
export const guideOrder=(a,b)=>(a.guide?.rank??Infinity)-(b.guide?.rank??Infinity)||a.id-b.id
export const reviewFirst=j=>j.review_days!=null&&(j.days==null||j.review_days<j.days)
export const nextDays=j=>reviewFirst(j)?j.review_days:j.days
export const dueSoon=j=>!j.duplicate_of&&j.recheck?.status!=='closed'&&j.state!=='archived'&&!isApplied(j)&&j.application!=='放弃申请'&&j.effective_track!=='paused'&&
  j.eligible!==0&&nextDays(j)!=null&&nextDays(j)>=0&&nextDays(j)<=14
const dateRank=j=>nextDays(j)==null?1e6:nextDays(j)<0?1e5-nextDays(j):nextDays(j)
export const deadlineOrder=(a,b)=>dateRank(a)-dateRank(b)||Number(reviewFirst(a))-Number(reviewFirst(b))||
  (a.deadline_clock?.beijing||'9999').localeCompare(b.deadline_clock?.beijing||'9999')
export const uniq=list=>[...new Set(list.filter(Boolean))]
export const dateLabel=j=>reviewFirst(j)?j.review_md:j.due
export const dateKind=j=>reviewFirst(j)?j.review_kind:j.due_kind
export const timing=j=>reviewFirst(j)||j.days==null?'':j.days<0?'节点已过':j.days===0?'今天截止':j.days===1?'明天截止':`剩 ${j.days} 天`
export const dateColor=j=>reviewFirst(j)?'amber':j.days!=null&&j.days<=3?'red':''
export const joined=(...parts)=>h(parts.filter(v=>v!=null&&v!=='').join(' · '))
export function clockText(j){
  const c=j.deadline_clock
  if(!c||reviewFirst(j))return ''
  const hours=c.expired?'节点已过':c.remaining_hours<1?'不足 1 小时':'约剩 '+Math.floor(c.remaining_hours)+' 小时'
  return [c.local.slice(11)+' '+c.timezone,'北京 '+c.beijing,hours].filter(Boolean).join(' · ')
}
export function deadline(j){
  const day=dateLabel(j)
  const when=reviewFirst(j)?'仅月日':clockText(j)||timing(j)
  const date=day?`<span class="due ${dateColor(j)}" title="${h(j.deadline_text)}">${icon('calendar-event',16)}${h([dateKind(j),day,when].filter(Boolean).join(' '))}${j.multiple_dates?' · 多节点':''}</span>`:''
  return date+(j.eligible===0?'<span class="badge red">条件不满足</span>':'')
}
export const score=v=>Number.isFinite(v)?Number(v.toFixed(3)):''
export function safeLink(url,label='官方岗位'){
  if(!/^https?:\/\/[^\s]+$/i.test(url||'')) return ''
  return `<a class="textlink" href="${h(url)}" target="_blank" rel="noopener noreferrer">${h(label)} ${icon('external-link',15)}</a>`
}
export function chips(j,n=6){
  return `<div class="chips">${j.tags.slice(0,n).map(t=>`<span class="chip ${t.origin==='manual'?'manual':''}" title="${h(t.dimension)} · ${t.origin==='manual'?'人工确认':'自动识别'}">${t.origin==='manual'?icon('check',13):''}${h(t.name)}</span>`).join('')}${j.tags.length>n?`<span class="chip">+${j.tags.length-n}</span>`:''}</div>`
}
export const ai=j=> S.settings.blind||!Number.isFinite(j.score)?'':`<span class="ai" title="AI 初始匹配度，满分 10">${icon('sparkles',16)} AI ${score(j.score)}</span>`
export function jobSummary(j){
  const {name,alias}=institution(j)
  const place=joined(alias,j.region||j.country,j.qs?['QS',j.qs_year,j.qs].filter(Boolean).join(' '):'')
  const summary=j.description||j.topics||j.direction
  const date=deadline(j)
  return `<div class="summary">
    <div class="spread">${name?`<div class="school">${h(name)}</div>`:''}${ai(j)}</div>
    ${place?`<div class="row muted small">${place}</div>`:''}
    ${j.title?`<h2>${h(j.title)}</h2>`:''}${chips(j)}
    ${summary?`<p>${h(summary)}</p>`:''}
    ${j.advisor?`<div class="itemline">${icon('users')}${h(j.advisor)}</div>`:''}
    ${j.funding?`<div class="itemline">${icon('wallet')}${h(j.funding)}</div>`:''}
    ${date?`<div class="row">${date}</div>`:''}
    ${!S.settings.blind&&j.reason?`<p class="inset">推荐理由　${h(j.reason)}</p>`:''}
    <div class="spread">${safeLink(j.url)}${btn('detail','完整详情','arrows-maximize','ghost',byId(j))}</div></div>`
}

let timer
export function toast(msg){
  const el=$('#toast')
  clearTimeout(timer)
  el.textContent=msg
  el.classList.add('show')
  timer=setTimeout(()=>el.classList.remove('show'),3300)
}
export function modal(title,html,layout=false,controls=''){
  const el=$('#dialog')
  el.className=layout==='drawer'?'drawer':layout?'wide':''
  el.innerHTML=`<div class="dialog-head spread"><h2 id="modal-title">${h(title)}</h2><div class="row dialog-tools">${controls}${btn('close','','x','ghost square','aria-label="关闭"')}</div></div><div class="dialog-body">${html}</div>`
  if(!el.open)el.showModal()
  if(layout==='drawer')el.querySelector('[data-act=close]').focus({preventScroll:true})
  el.scrollTop=0
}
export function closeModal(){ $('#dialog').close() }
export async function api(path,options={}){
  const resp=await fetch(path,{...options,headers:{'X-Compass':'local',...options.headers}})
  if(!resp.ok){
    const msg=await resp.json().catch(()=>null)
    throw new Error(typeof msg?.detail==='string'?msg.detail:'操作失败，请检查输入和本地服务')
  }
  const data=await resp.json()
  // State refreshes and incremental actions return the same job shape.
  if (Array.isArray(data.jobs)) data.jobs=data.jobs.map(sourceView)
  return path.startsWith('/api/jobs/')?sourceView(data):data
}
export const post=(path,body)=>api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
export async function act(kind,ids=[],extra={}){
  const {result,jobs,progress}=await post('/api/actions',{kind,ids,...extra})
  const changed=new Map(jobs.map(j=>[j.id,j]))
  S.jobs=S.jobs.map(j=>changed.get(j.id)||j)
  S.progress=progress
  S.profile=null
  if(kind!=='expose')S.guidanceDirty=true
  return result
}
export async function refresh(){
  Object.assign(S,await api('/api/state'))
  S.profile=null
  S.guidanceDirty=false
  await render()
}
export const render=()=>S.draw()
export async function configure(changes){
  S.settings=await post('/api/settings',changes)
  S.profile=null
  if(Object.keys(changes).some(k=>k!=='theme'))S.guidanceDirty=true
}
export async function profile(){
  return S.profile ||= await api('/api/insights')
}
