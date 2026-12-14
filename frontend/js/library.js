import {S,$,h,icon,btn,select,heading,empty,byId,ai,chips,score,labels,findJob,api,act,render,toast,modal,closeModal,safeLink,deadline,uniq,dueSoon,isApplied,deadlineOrder,goBtn} from './core.js'
import {pages,monogram} from './dashboard.js'
import {stages,planFields,watchNodes,readPlan} from './planning.js'

const predicates={shortlist:j=>j.state==='shortlist',favorites:j=>j.favorite,archive:j=>j.state==='archived',applied:isApplied,due:dueSoon,all:()=>true}
const views={table:'表格',card:'卡片'}
const sorters={default:'心动优先',date:'截止日期',priority:'申请优先级',interest:'个人兴趣',interest_estimate:'比较倾向',score:'AI 匹配度',elo:'Elo 评分',manual:'手动拖动',latest:'最近更新'}
const batch=j=>j.search_batch||'导入批次 '+j.batch_id
const topic=j=>j.tags.find(t=>t.dimension==='研究方向')?.name||j.direction||'方向未标注'
const compareText=(a,b)=>String(a).localeCompare(String(b),'zh-CN')
let filters={}, selected=new Set(), visible=[], dragId
export function resetFilters(seed={}){
  filters={query:'',sort:S.page==='due'?'date':'default',group:'',view:localStorage.getItem('listView')||(matchMedia('(max-width:680px)').matches?'card':'table'),...seed}
  selected.clear()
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
  return `<span class="badge ${j.state}">${labels[j.state]}</span>`
}
function favorite(j){
  const label=j.favorite?'取消心动':'标记心动'
  return btn('heart','','heart','ghost square '+(j.favorite?'hearted':''),`${byId(j)} title="${label}" aria-label="${label}"`)
}
function check(j){
  return `<input type="checkbox" aria-label="选择岗位 ${j.id}" data-check="${j.id}" ${selected.has(j.id)?'checked':''}>`
}
function groupKey(j){return filters.group==='topic'?topic(j):j[filters.group]||'未填写'}
function sortView(){
  const sort=filters.sort, f=filters
  visible=S.jobs.filter(j=>predicates[S.page](j)&&matches(j,f.query)&&(!f.tag||j.tags.some(t=>t.id===+f.tag))
    &&(!f.country||f.country===j.country)&&(!f.stage||j.application===f.stage)&&(!f.sheet||j.sheet===f.sheet)
    &&(!f.state||j.state===f.state)&&(!f.date||(f.date==='late'?j.days!=null&&j.days<0:f.date==='unknown'?j.review_date:j.days!=null&&j.days>=0)))
  const order=(a,b)=>{
    if(f.group){const diff=compareText(groupKey(a),groupKey(b)); if(diff)return diff}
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
  const blind=S.settings.blind
  return `<div class="panel table-wrap"><table class="library"><thead><tr><th></th><th>岗位与学校</th><th>状态</th><th>日期节点</th>${blind?'':'<th>AI 匹配</th>'}<th>兴趣</th><th>优先级</th><th>${filters.sort==='interest_estimate'?'比较倾向':'Elo'}</th><th></th></tr></thead>
   <tbody>${jobs.map(j=>`<tr data-act="detail" ${byId(j)} draggable="${manual}">
      <td><div class="row">${manual?icon('grip-vertical'):''}${check(j)}</div></td>
      <td><button data-act="detail" ${byId(j)} class="link-title" title="${h(j.title)}">${h(j.title||j.school)}</button>
      <div class="small muted ellipsis">${h(j.school)} · ${h(j.region||j.country||'地区未知')}</div></td>
      <td>${flag(j)}<div class="small muted">${h(j.application)}</div></td>
      <td>${deadline(j)}</td>${blind?'':`<td>${score(j.score)}</td>`}<td>${score(j.interest)}</td><td>${score(j.priority)}</td><td>${filters.sort==='interest_estimate'?score(j.interest_estimate):j.comparisons?Math.round(j.elo):'未比较'}</td>
      <td>${j.state==='archived'?btn('restore','恢复','','',byId(j)):favorite(j)}</td></tr>`).join('')}</tbody></table></div>`
}
function cards(jobs,manual){
  return `<div class="job-cards">${jobs.map(j=>`<article class="panel pad job-small" ${byId(j)} draggable="${manual}">
    <div class="spread"><div class="row">${manual?icon('grip-vertical'):''}${check(j)} ${flag(j)} ${ai(j)}</div>${favorite(j)}</div>
    <div class="job-line">${monogram(j)}<b>${h(j.school)}</b></div>
    <button class="job-link" data-act="detail" ${byId(j)}>${h(j.title)}</button>
    <div class="muted small">${h(j.advisor||j.region||'导师未知')}</div>${chips(j,4)}
    <div class="small">兴趣 ${score(j.interest)}　优先级 ${score(j.priority)}　${h(j.application)}${filters.sort==='interest_estimate'?'　比较倾向 '+score(j.interest_estimate):''}</div>
    <div class="spread">${deadline(j)}${j.state==='archived'?btn('restore','恢复','','',byId(j)):btn('detail','详情','chevron-right','ghost',byId(j))}</div>
    </article>`).join('')}</div>`
}
function listBody(){
  sortView()
  if(!visible.length)return empty('没有符合条件的岗位','可以调整筛选条件，或继续浏览未筛选岗位。',goBtn('discovery','去筛选','stack-2'))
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
  return `<div class="spread bulk"><label class="row"><input type="checkbox" id="select-all" ${all?'checked':''}>全选 · ${visible.length} 个岗位</label>
    <div class="row">${n?`已选 ${n} ${btn('bulk-tag','添加标签','tags')}
     ${n===2&&ids.every(j=>j.state==='shortlist')?btn('pair','比较','scale'):''}
     ${ids.every(j=>j.state==='archived')?btn('restore-many','恢复','restore'):btn('archive','归档','archive','danger')}`:''}
    ${filters.sort==='manual'?'拖动行或卡片调整顺序':''}</div></div>`
}
export function library(){
  const pool=S.jobs.filter(predicates[S.page])
  const fav=S.page==='favorites',ranked=fav||S.page==='shortlist'
  const ops=Object.entries(sorters).filter(([k])=>(k!=='manual'||ranked)&&(k!=='score'||!S.settings.blind))
  if(!ops.some(([k])=>k===filters.sort))filters.sort=ops[0][0]
  const html=listBody()
  return heading(pages[S.page][0],S.page==='due'?'包含未筛选岗位。未来 14 天的月日提醒需核实年份，请以原文和当地时区为准。':`共 ${pool.length} 个岗位 · 点击岗位查看详情并编辑`,
    (ranked?btn('compare-pool',fav?'比较心动岗位':'成对比较','scale'):'')+
    `<div class="segments">${Object.entries(views).map(([k,v])=>btn('view',v,k==='table'?'list':'layout-grid',filters.view===k?'on':'',`data-view="${k}"`)).join('')}</div>`)+
    `<section class="filters panel"><div class="row">
    <input type="search" id="list-query" aria-label="搜索当前列表" value="${h(filters.query)}" placeholder="搜索学校、岗位、导师">
    ${listSelect('country','国家及地区',uniq(pool.map(j=>j.country)).sort(compareText))}
    ${listSelect('tag','所有标签',S.tags.map(t=>[t.id,t.name]))}
    ${listSelect('stage','申请进度',stages)}
    ${listSelect('sheet','来源表',uniq(pool.map(j=>j.sheet)))}
    ${listSelect('state','筛选状态',[['pending','未筛选'],['shortlist','待选'],['archived','已归档']])}
    ${listSelect('date','截止情况',[['open','未过期'],['late','已过期'],['unknown','日期待核']])}
    ${listSelect('group','不分组',[['school','按学校'],['country','按国家'],['topic','按方向']])}
    ${listSelect('sort','排序',ops,false)}${btn('reset','重置','rotate-clockwise','ghost')}</div></section>
    <div id="bulk">${bulk()}</div><div id="results">${html}</div>`
}
export function searchDialog(){
  modal('搜索全部岗位','<input class="full" id="search-all" type="search" placeholder="输入岗位、学校、导师或 #编号"><div id="matches"></div>')
  const el=$('#search-all')
  el.oninput=()=>{
    const jobs=S.jobs.filter(j=>matches(j,el.value))
    $('#matches').innerHTML=`<p class="muted small">${jobs.length} 个结果，最多显示前 30 个</p>`+jobs.slice(0,30).map(j=>`<button class="hit" data-act="detail" ${byId(j)}>${monogram(j)}<span><b>${h(j.school)}</b><small>${h(j.title)}</small></span>${flag(j)}</button>`).join('')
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
export async function detail(id,compact=false){
  const j=await api('/api/jobs/'+Number(id))
  const raw=Object.entries(j.raw||{}).filter(([key,v])=>v!=null&&v!=='').map(([k,v])=>`<dt>${h(k)}</dt><dd>${safeLink(j.links[k],v)||h(v)}</dd>`).join('')
  const items={'截止原文':j.deadline_text,'语言要求':j.language,'申请费用':j.fee,'薪资':j.salary,'研究方向':j.direction,'方法':j.methods,'近期议题':j.topics,'研究背景':j.background,'学科排名':j.subject_rank,'原表状态':j.source_status,'原表备注':j.source_note,'AI 推荐理由':j.reason,'归档原因':j.reasons.join('、')}
  const blind=S.settings.blind
  const form=`<form id="job-edit" class="stack" data-job="${j.id}">
    ${planFields(j,compact)}`
  if(compact)modal('编辑申请计划 · #'+j.id,`<div class="stack">
    <div><div class="spread"><b>${h(j.school)}</b>${safeLink(j.url,'查看原链接')}</div>
    <p>${h(j.title)}</p><div class="row">${deadline(j)}${ai(j)}</div></div>
    ${form}
    <div class="dialog-actions spread">${btn('close','取消')}${btn('save-job','保存计划','check','primary',byId(j))}</div>
    </form></div>`,true)
  else modal('岗位详情 · #'+j.id,`<div class="stack">
    <div class="spread"><div class="row">${flag(j)} ${ai(j)} ${deadline(j)}</div>${favorite(j)}</div>
    <div><h2>${h(j.title)}</h2><p>${h(j.school)} ${j.qs?' · QS '+h(j.qs):''} · ${h(j.region||j.country)}</p>
    <p>${h(j.description)}</p><p class="muted">${h(j.advisor)}</p><p class="inset">${h(j.funding||'资助未知')}</p>
    <div class="row">${safeLink(j.url)}${Object.entries(j.links||{}).filter(([,v])=>v!==j.url).map(([k,v])=>safeLink(v,k)).join('')}</div></div>
    <dl>${Object.entries(items).filter(([k,v])=>v&&(!blind||!['原表状态','原表备注','AI 推荐理由'].includes(k))).map(([k,v])=>`<dt>${h(k)}</dt><dd>${h(v)}</dd>`).join('')}</dl>
    ${form}
    <label>个人备注<textarea maxlength="20000" rows="3" id="note">${h(j.note)}</textarea></label>
    <details><summary>编辑并确认标签（${j.tags.length}）</summary>${tagPicker(j)}<label class="row"><input type="checkbox" id="confirm-tags">将勾选项确认为人工标签</label></details>
    ${chips(j,200)}
    <details><summary>来源和操作记录</summary>
    <p class="muted small">#${j.id}　${h(batch(j))}　${h(j.sheet)} 第 ${j.row} 行　${h(j.source)}</p>
    ${blind?'盲选期间隐藏原始字段。':`<dl>${raw}</dl>`}
    ${j.history.map(e=>`<div class="small">${h(e.created_at.slice(0,19).replace('T',' '))}　第 ${e.round_id} 轮　${h(labels[e.kind]||e.kind)} ${e.undone?' (已撤销)':''}</div>`).join('')}</details>
    <div class="dialog-actions spread"><div class="row">${j.state==='pending'?btn('keep','加入待选','bookmark','',byId(j)):''}
    ${j.state==='archived'?btn('restore','恢复','restore','',byId(j)):btn('reject','归档','archive','danger',byId(j))}</div>
    ${btn('save-job','保存修改','check','primary',byId(j))}</div></form></div>`,true)
  watchNodes(j)
  $('#job-edit').oninput=e=>{e.currentTarget.dataset.dirty='yes'}
  $('#job-edit').onchange=e=>{
    e.currentTarget.dataset.dirty='yes'
    if(e.target.name==='tag')$('#confirm-tags').checked=true
  }
  $('#job-edit').onsubmit=e=>{e.preventDefault();$('#job-edit [data-act=save-job]').click()}
}
export function dirty(){
  return Boolean($('#dialog[open] #job-edit[data-dirty]'))
}
export async function saveEdit(){
  const form=$('#job-edit')
  if(!form.reportValidity())return false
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
  }else if(action==='reset')resetFilters()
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
