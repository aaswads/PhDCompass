import {S,$,h,icon,btn,select,heading,empty,byId,ai,chips,score,labels,findJob,api,act,render,toast,modal,closeModal,deadline,uniq,dueSoon,isApplied,deadlineOrder,goBtn,joined,guideOrder} from './core.js'
import {pages,monogram} from './dashboard.js'
import {stages,readPlan} from './planning.js'
import {sourceText} from './fields.js'
import {listDate,listIdentity,decisionIds} from './decision.js'
import {openDrawer,showSection} from './jobDrawer.js'

const predicates={shortlist:j=>!j.duplicate_of&&j.state==='shortlist',favorites:j=>!j.duplicate_of&&j.favorite,archive:j=>!j.duplicate_of&&j.state==='archived',applied:isApplied,due:dueSoon,all:()=>true}
const views={table:'表格',card:'卡片'}
const sorters={guide:'今日推荐顺序',default:'心动优先',date:'截止日期',priority:'申请优先级',interest:'个人兴趣',interest_estimate:'比较倾向',score:'AI 匹配度',elo:'Elo 评分',manual:'手动拖动',latest:'最近更新'}
const topic=j=>j.tags.find(t=>t.dimension==='研究方向')?.name||j.direction||''
const compareText=(a,b)=>String(a).localeCompare(String(b),'zh-CN')
let filters={}, selected=new Set(), visible=[], dragId, expanded=false
export const libraryIds=()=>visible.map(j=>j.id)
export function resetFilters(seed={},keepQuery=false){
  filters={query:keepQuery?filters.query||'':'',sort:S.page==='due'?'date':['shortlist','favorites','applied'].includes(S.page)?'guide':'default',group:'',view:localStorage.getItem('listView')||'table',...seed}
  selected.clear()
  expanded=false
}
function matches(j,q){
  if(/^#\d+$/.test(q.trim()))return j.id===Number(q.trim().slice(1))
  const text=[j.title,j.school,j.region,j.country,j.advisor,j.note,j.funding,j.description,j.topics,j.sheet,j.direction,...j.tags.map(t=>t.name)].join(' ').toLowerCase()
  return q.toLowerCase().trim().split(/\s+/).every(k=>text.includes(k))
}
function listSelect(key,label,options,normal=true){
  return select('lib-'+key,normal?[['',label],...options]:options,filters[key],`aria-label="${label}" data-filter="${key}"`)
}
function flag(j){
  if(j.duplicate_of)return `<span class="badge">副本 · 主记录 #${j.duplicate_of}</span>`
  return `<span class="badge ${j.state}">${labels[j.state]}</span>`
}
function favorite(j){
  const label=j.favorite?'取消心动':'标记心动'
  return btn('heart','','heart','ghost square '+(j.favorite?'hearted':''),`${byId(j)} title="${label}" aria-label="${label}"`)
}
function check(j){
  return `<input type="checkbox" aria-label="选择岗位 ${j.id}" data-check="${j.id}" ${selected.has(j.id)?'checked':''}>`
}
function groupKey(j){return filters.group==='topic'?topic(j):j[filters.group]||''}
function sortView(){
  const sort=filters.sort, f=filters
  visible=S.jobs.filter(j=>predicates[S.page](j)&&matches(j,f.query)&&(!f.tag||j.tags.some(t=>t.id===+f.tag))
    &&(!f.country||f.country===j.country)&&(!f.stage||j.application===f.stage)&&(!f.sheet||j.sheet===f.sheet)
    &&(!f.state||j.state===f.state)&&(!f.date||(f.date==='late'?j.days!=null&&j.days<0:f.date==='unknown'?j.review_date:j.days!=null&&j.days>=0)))
  const order=(a,b)=>{
    if(f.group){const diff=compareText(groupKey(a),groupKey(b)); if(diff)return diff}
    if(sort==='guide')return guideOrder(a,b)
    if(sort==='manual')return a.position-b.position||a.id-b.id
    if(sort==='date')return deadlineOrder(a,b)
    if(sort==='latest')return b.updated_at.localeCompare(a.updated_at)
    if(sort==='default')return b.favorite-a.favorite||Number(isApplied(a))-Number(isApplied(b))||(b.priority??-1)-(a.priority??-1)||deadlineOrder(a,b)
    return (b[sort]??-1)-(a[sort]??-1)
  }
  visible.sort(order)
  selected=new Set(visible.filter(j=>selected.has(j.id)).map(j=>j.id))
}
function table(jobs,manual){
  const field=['priority','interest','interest_estimate','elo'].includes(filters.sort)?filters.sort:S.settings.blind?'interest':'score'
  const row=j=>{
    const controls=(manual?icon('grip-vertical',15):'')+check(j)
    const state=j.duplicate_of?'副本 · 主记录 #'+j.duplicate_of:S.page==='all'||S.page==='due'?labels[j.state]:''
    const status=joined(state,j.application==='未申请'?'':sourceText(j.application))
    const value=field==='elo'?(j.comparisons?Math.round(j.elo):''):score(j[field])
    const tail=j.state==='archived'?btn('restore','恢复','','list-action',byId(j)):
      `<button type="button" data-act="detail" ${byId(j)} class="list-action lib-detail">详情${icon('chevron-right',15)}</button>`
    return `<tr data-act="detail" ${byId(j)} draggable="${manual}">
      <td>${listIdentity(j,controls,j.state==='archived'?'':favorite(j),status)}</td>
      <td class="list-date">${listDate(j)}</td>
      <td class="lib-score">${value!==''?`<span>${sorters[field]} </span>${h(value)}`:''}</td>
      <td><div class="list-ops">${tail}</div></td>
    </tr>`
  }
  return `<table class="list-table lib-table" aria-label="${pages[S.page][0]}">
    <thead><tr><th>学校与岗位</th><th>下一节点</th><th>${sorters[field]}</th><th>操作</th></tr></thead>
    <tbody>${jobs.map(row).join('')}</tbody></table>`
}
function cards(jobs,manual){
  return `<div class="job-cards">${jobs.map(j=>`<article class="panel pad job-small" ${byId(j)} draggable="${manual}">
    <div class="spread"><div class="row">${manual?icon('grip-vertical'):''}${check(j)} ${flag(j)} ${ai(j)}</div>${favorite(j)}</div>
    <div class="job-line"><b>${h(j.school)}</b></div>
    <button class="job-link" data-act="detail" ${byId(j)}>${h(j.title||'#'+j.id)}</button>
    <div class="muted small">${h(j.advisor||j.region)}</div>${chips(j,4)}
    <div class="small">${joined(j.interest==null?'':'兴趣 '+score(j.interest),j.priority==null?'':'优先级 '+score(j.priority),
      sourceText(j.application),filters.sort==='interest_estimate'&&j.interest_estimate!=null?'比较倾向 '+score(j.interest_estimate):'')}</div>
    <div class="spread">${deadline(j)}${j.state==='archived'?btn('restore','恢复','','',byId(j)):btn('detail','详情','chevron-right','ghost',byId(j))}</div>
    </article>`).join('')}</div>`
}
function listBody(){
  sortView()
  if(!visible.length)return empty('没有符合条件的岗位','可以调整筛选条件或换个关键词。',btn('reset','重置筛选','rotate-clockwise')+goBtn('discovery','去筛选','stack-2'))
  const groups=new Map()
  for(const job of visible){
    const key=filters.group?groupKey(job):''
    if(!groups.has(key))groups.set(key,[])
    groups.get(key).push(job)
  }
  const manual=filters.sort==='manual'
  return `<div class="stack">${[...groups].map(([name,js])=>`<div>${name?`<h3 class="group-title">${h(name)}　${js.length}</h3>`:''}${(filters.view==='card'?cards:table)(js,manual)}</div>`).join('')}</div>`
}
function bulk(){
  const n=selected.size, all=n&&n===visible.length, ids=[...selected].map(findJob)
  return `<label class="row lib-count"><input type="checkbox" id="select-all" ${all?'checked':''} ${visible.length?'':'disabled'}>全选 · ${visible.length} 个岗位</label>
    ${n?`<div class="row lib-selection">已选 ${n} ${btn('bulk-tag','添加标签','tags')}
     ${ids.every(j=>!j.duplicate_of)?btn('recheck-open','复核所选','shield-check','',`data-ids="${ids.map(j=>j.id).join(',')}"`):''}
     ${n===2&&ids.every(j=>!j.duplicate_of&&j.state==='shortlist')?btn('pair','比较','scale'):''}
     ${ids.every(j=>j.state==='archived')?btn('restore-many','恢复','restore'):btn('archive','归档','archive','danger')}</div>`:''}
    ${filters.sort==='manual'?'拖动行或卡片调整顺序':''}`
}
function listFilters(pool){
  const fields=[
    ['country','国家及地区',uniq(pool.map(j=>j.country)).sort(compareText)],
    ['tag','所有标签',S.tags.map(t=>[t.id,t.name])],
    ['stage','申请进度',stages.map(v=>[v,sourceText(v)||'空白'])],
    ['sheet','来源表',uniq(pool.map(j=>j.sheet))],
    ['state','筛选状态',[['pending','未筛选'],['shortlist','待选'],['archived','已归档']]],
    ['date','截止情况',[['open','未过期'],['late','已过期'],['unknown','日期不完整']]],
    ['group','不分组',[['school','按学校'],['country','按国家'],['topic','按方向']]]
  ]
  const applied=fields.filter(([k])=>filters[k])
  const chips=applied.map(([key,label,options])=>{
    const value=filters[key]
    const match=options.find(option=>Array.isArray(option)&&String(option[0])===value)
    return btn('lib-clear',match?match[1]:value,'x','list-chip',`data-field="${key}" title="移除${label}条件"`)
  })
  return {
    toggle:btn('lib-filters','筛选'+(chips.length?' '+chips.length:''),'adjustments-horizontal','',`aria-expanded="${expanded}" aria-controls="lib-options"`),
    panel:`<div id="lib-options" class="list-options" ${expanded?'':'hidden'}>
      ${fields.map(args=>listSelect(...args)).join('')}
      ${btn('reset','重置','rotate-clockwise','ghost')}
    </div>
    ${chips.length?`<div class="row list-chips">${chips.join('')}${btn('reset','重置','','ghost')}</div>`:''}`
  }
}
export function library(){
  const pool=S.jobs.filter(predicates[S.page])
  const fav=S.page==='favorites',ranked=fav||S.page==='shortlist'
  const ops=Object.entries(sorters).filter(([k])=>(k!=='guide'||ranked||S.page==='applied')&&(k!=='manual'||ranked)&&(k!=='score'||!S.settings.blind))
  if(!ops.some(([k])=>k===filters.sort))filters.sort=ops[0][0]
  const html=listBody()
  const {toggle,panel}=listFilters(pool)
  const title=S.page==='applied'?'已申请':'岗位库'
  const subtitle=S.page==='shortlist'?`${pool.length} 个待选 · ${pool.filter(j=>j.favorite).length} 个心动`:
    S.page==='due'?'未来 14 天 · 仅有月日的节点请核对年份':`共 ${pool.length} 个岗位`
  return heading(title,subtitle,goBtn('home','回到今日','arrow-left','ghost list-back'))+
    `<section class="lib-page">
      <div class="spread list-tools">
        <div class="row lib-controls">
          ${toggle}${listSelect('sort','排序',ops,false)}
          <label class="lib-query">${icon('search',16)}<input type="search" id="list-query" value="${h(filters.query)}" aria-label="搜索当前列表" placeholder="搜索当前列表"></label>
          <div class="segments">${Object.entries(views).map(([k,v])=>btn('view','',k==='table'?'list':'layout-grid',filters.view===k?'on':'',`data-view="${k}" title="${v}视图" aria-label="${v}视图" aria-pressed="${filters.view===k}"`)).join('')}</div>
          ${ranked?btn('compare-pool',fav?'比较心动岗位':'成对比较','scale','ghost'):''}
        </div>
        <div id="bulk" class="row" aria-live="polite">${bulk()}</div>
      </div>
      ${panel}
      <div id="results">${html}</div>
    </section>`
}
export function searchDialog(){
  modal('搜索全部岗位','<input class="full" id="search-all" type="search" aria-label="输入岗位、学校、导师或编号" placeholder="输入岗位、学校、导师或 #编号"><div id="matches"></div>')
  const el=$('#search-all')
  el.oninput=()=>{
    const jobs=S.jobs.filter(j=>matches(j,el.value))
    $('#matches').innerHTML=`<p class="muted small">${jobs.length} 个结果，最多显示前 30 个</p>`+jobs.slice(0,30).map(j=>`<button class="hit" data-act="detail" ${byId(j)}>${monogram(j)}<span><b>${h(j.school)}</b><small>${h(j.title)}</small></span>${flag(j)}</button>`).join('')
  }
  el.onkeydown=e=>{
    if(e.isComposing)return
    if(e.key==='Enter')$('#matches .hit')?.click()
    if(e.key==='ArrowDown'){e.preventDefault();$('#matches .hit')?.focus()}
  }
  el.oninput();el.focus()
}
export function tagPicker(j){
  const groups=uniq(S.tags.map(t=>t.dimension))
  return groups.map(d=>`<div class="tag-choice"><b>${h(d)}</b><div class="chips">${S.tags.filter(t=>t.dimension===d).map(t=>{
    const current=j?.tags.find(x=>x.id===t.id)
    return `<label><input type="checkbox" name="tag" value="${t.id}" ${current?'checked':''}><span>${h(t.name)}${current?.origin==='auto'?' · 自动':''}</span></label>`
  }).join('')}</div></div>`).join('')
}
const checkedTags=()=>Array.from(document.querySelectorAll('#dialog [name=tag]:checked'),e=>+e.value)
// Snapshot the visible order on entry, including global search results. A plan
// edit can change the underlying ranking while the drawer is still open.
let drawerIds=[]
function currentIds(trigger){
  if($('#dialog[open] #matches'))return Array.from(document.querySelectorAll('#matches .hit'),el=>+el.dataset.id)
  if($('#dialog[open] .task-dialog'))return []
  if(Object.hasOwn(predicates,S.page))return libraryIds()
  if(S.page==='decision')return decisionIds()
  const group=trigger?.closest('.task-list,.due-table,.cmp-pair,.cmp-ranks,.dup-grid')
  if(group)return Array.from(group.querySelectorAll('button[data-act=detail]'),el=>+el.dataset.id)
  if(S.page==='home')return S.jobs.filter(j=>j.guide?.active).sort(guideOrder).map(j=>j.id)
  return []
}
export async function detail(id,compact=false,trigger=null){
  const adjacent=trigger?.hasAttribute('data-adjacent')
  const ids=adjacent?drawerIds:currentIds(trigger)
  const pane=adjacent&&$('.drawer-nav [aria-pressed=true]')?.dataset.section
  const view=$('#view').firstElementChild,previous=$('#dialog[open] .dialog-body')
  const j=await api('/api/jobs/'+Number(id))
  if(!view.isConnected||previous&&previous!==$('#dialog[open] .dialog-body'))return
  drawerIds=ids
  openDrawer(j,{ids,guide:findJob(j.id)?.guide,compact,flag:flag(j),favorite:favorite(j),tagPicker})
  if(pane&&pane!=='overview')await showSection(pane)
}
export function dirty(){
  return Boolean($('#dialog[open] #job-edit[data-dirty]'))
}
export async function saveEdit(){
  const form=$('#job-edit')
  if(!form.checkValidity()){
    await showSection('plan')
    form.reportValidity()
    return false
  }
  const fields=readPlan()
  if($('#note'))fields.note=$('#note').value
  const tags=$('#confirm-tags')?.checked?{mode:'replace',tag_ids:checkedTags()}:{}
  await act('edit',[+form.dataset.job],{fields,...tags})
  delete form.dataset.dirty
  return true
}
export async function libraryAction(action,el){
  if(action==='save-job'){
    if(!await saveEdit())return
    closeModal();toast('已保存岗位信息')
  }else if(action==='bulk-tag'){
    modal('批量添加标签',tagPicker()+btn('tag-apply','确认添加','check','primary'))
    return
  }else if(action==='tag-apply'){
    await act('tags',[...selected],{tag_ids:checkedTags(),mode:'add'})
    closeModal();selected.clear();toast('已更新标签')
  }else if(action==='view'){
    filters.view=el.dataset.view
    localStorage.setItem('listView',filters.view)
  }else if(action==='lib-filters'){
    expanded=!expanded
    el.setAttribute('aria-expanded',String(expanded))
    $('#lib-options').hidden=!expanded
    return
  }else if(action==='lib-clear')filters[el.dataset.field]=''
  else if(action==='reset')resetFilters()
  else if(action==='pair'||action==='compare-pool'){
    S.pair=action==='pair'?[...selected]:[]
    S.onlyFav=S.page==='favorites'
    location.hash='compare';return
  }else return
  await render()
}
export const selection=()=>[...selected]
export function libraryEvents(){
  const view=$('#view')
  view.addEventListener('input',e=>{
    if(e.target.id!=='list-query')return
    filters.query=e.target.value
    $('#results').innerHTML=listBody();$('#bulk').innerHTML=bulk()
  })
  view.addEventListener('change',e=>{
    const el=e.target
    if(el.dataset.filter){
      filters[el.dataset.filter]=el.value
      if(el.dataset.filter==='sort'&&el.value==='manual')filters.group=''
      if(el.dataset.filter==='group'&&filters.sort==='manual')filters.sort='default'
      render()
    }else if(el.id==='select-all'){
      selected=new Set(el.checked?visible.map(j=>j.id):[]);render()
    }else if(el.dataset.check){
      if(el.checked)selected.add(+el.dataset.check)
      else selected.delete(+el.dataset.check)
      $('#bulk').innerHTML=bulk()
    }
  })
  view.addEventListener('dragstart',e=>{
    const el=e.target.closest('[draggable=true]')
    if(el){dragId=+el.dataset.id;e.dataTransfer.setData('text/plain',dragId)}
  })
  view.addEventListener('dragover',e=>{if(dragId)e.preventDefault()})
  view.addEventListener('dragend',()=>dragId=null)
  view.addEventListener('drop',async e=>{
    const el=e.target.closest('[draggable=true]')
    if(!el||!dragId)return
    e.preventDefault()
    const ids=visible.map(j=>j.id)
    const to=ids.indexOf(+el.dataset.id),from=ids.indexOf(dragId)
    if(from<0||to<0||from===to)return
    ids.splice(to,0,...ids.splice(from,1))
    dragId=null
    try{await act('reorder',ids);await render();toast('手动排序已保存')}catch(error){toast(error.message)}
  })
}
