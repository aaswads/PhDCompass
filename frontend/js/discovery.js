import {S,$,h,icon,btn,select,heading,empty,goBtn,byId,jobSummary,uniq,deadlineOrder,profile,configure,act,render,toast,modal,closeModal,labels} from './core.js'

const orders=[['match','AI 匹配度'],['date','截止日期'],['random','随机浏览'],['topic','研究方向'],['batch','检索批次'],['learned','个人偏好'],['source','原表顺序']]
export const reasons=['研究方向不感兴趣','研究内容缺乏工程属性','研究方法不符合偏好','职业发展方向不匹配','学校排名不符合要求','资助条件不满足','国家或地区不合适','申请条件不满足','已截止','其他原因']
const keys=[['←','不感兴趣'],['→','加入待选'],['H','心动'],['Space','跳过'],['Z','撤销'],['Enter','完整详情']]
let pendingReject=null,shown=null, resume=true
const filterKey='discoveryFilters'
let scope=JSON.parse(localStorage.getItem(filterKey)||'{}')
const topic=j=>j.tags.find(t=>t.dimension==='研究方向')?.name||j.direction||'￿'
const batch=j=>j.search_batch||String(j.batch_id)
const seed=(id,round)=>Math.sin(id*75+round*2323)
function rankingNotes(row){
  if (!row) return ''
  const terms = [['明确兴趣',row.matched],['降低优先级',row.avoided]]
    .filter(([,values])=>values.length).map(([label,values])=>`<p>${label} · ${h(values.join('、'))}</p>`).join('')
  const factors = row.factors.map(f=>
    `<div class="spread"><span>${h(f.name)} <small>${f.samples} 个样本</small></span>
      <b class="${f.contribution<0?'red':''}">${f.contribution>0?'+':''}${f.contribution.toFixed(2)}</b></div>`).join('')
  return `<details class="ranking-notes"><summary>这个岗位为何排在这里</summary>
    ${terms}${factors||'<p>没有足够的同标签样本，按中性处理。</p>'}
    ${factors?'<p class="muted small">数字表示每个标签对排序的影响。先匹配明确偏好，再综合各维度，小样本影响较小。</p>':''}
    </details>`
}
export async function discovery(){
  const config=S.settings, rid=config.round_id, order=config.order
  const analysis=order==='learned'?await profile():null
  const rank=j=>analysis?.ranking?.[j?.id]
  const unfiltered=S.jobs.filter(j=>!j.duplicate_of&&j.state==='pending')
  if(scope.tag&&!S.tags.some(t=>t.id===+scope.tag))delete scope.tag
  if(scope.sheet&&!S.jobs.some(j=>j.sheet===scope.sheet))delete scope.sheet
  if(scope.batch&&!S.jobs.some(j=>batch(j)===scope.batch))delete scope.batch
  const skipped=new Set(S.progress.skipped.filter(id=>unfiltered.some(j=>j.id===id)))
  const queue=unfiltered.filter(j=>!skipped.has(j.id)&&(!scope.sheet||scope.sheet===j.sheet)&&(!scope.tag||j.tags.some(t=>t.id===+scope.tag))&&
      (!scope.batch||scope.batch===batch(j))&&(!scope.active||j.days==null||j.days>=0))
  const byMatch=(a,b)=>(b.score??-1)-(a.score??-1)
  const sort={match:byMatch,date:deadlineOrder,random:(a,b)=>seed(a.id,rid)-seed(b.id,rid),
    topic:(a,b)=>topic(a).localeCompare(topic(b),'zh'),batch:(a,b)=>batch(b).localeCompare(batch(a),'zh',{numeric:true}),
    learned:(a,b)=>(rank(b)?.explicit??0)-(rank(a)?.explicit??0)||
      (rank(b)?.score??0)-(rank(a)?.score??0)||a.id-b.id,source:(a,b)=>a.id-b.id}
  queue.sort(sort[order])
  const j=queue.find(x=>x.id===(S.focus||(resume&&S.progress.current)))||queue[0]
  S.showCard=j?.id
  S.focus=null; resume=true
  const done=S.progress.decided,total=done+unfiltered.length-skipped.size
  const undo=btn('undo','撤销','arrow-back-up','',S.progress.undo?`title="撤销上一次${labels[S.progress.undo]}"`:'disabled')
  const control=(name,label,options,value)=>`<label>${label}${select('ds-'+name,options,value,`data-scope="${name}"`)}</label>`
  const aside=`<div class="stack discovery-side"><section class="panel pad stack">
    <div class="spread"><h2>筛选设置</h2>${btn('scope-clear','重置','','ghost')}</div>
    ${control('order','浏览顺序',orders,order)}
    ${order==='learned'&&j?rankingNotes(rank(j)):''}
    ${control('sheet','来源表',[['','全部明细表'],...uniq(S.jobs.map(j=>j.sheet))],scope.sheet)}
    ${control('tag','研究与属性标签',[['','所有标签'],...S.tags.map(t=>[t.id,t.name])],scope.tag)}
    ${control('batch','检索批次',[['','全部批次'],...uniq(S.jobs.map(batch)).map(k=>[k,/^\d+$/.test(k)?'批次 '+k:k])],scope.batch)}
    <label class="spread">隐藏已过期岗位<input type="checkbox" data-scope="active" role="switch" ${scope.active?'checked':''}></label>
    <label class="spread">盲选模式<input type="checkbox" data-scope="blind" role="switch" ${config.blind?'checked':''}></label>
    </section>${j?`<div class="shortcuts">${keys.map(([key,name])=>`<span><kbd>${key}</kbd> ${name}</span>`).join('')}</div>`:''}</div>`
  const header=heading('岗位筛选',progressText(queue.length),undo+btn('round','新一轮','rotate-clockwise'))
  const card=!j?empty(unfiltered.length?'当前范围已看完':'全部岗位已筛完',skipped.size?`本轮跳过 ${skipped.size} 个。开启新一轮可重新查看。`:unfiltered.length?'可以放宽筛选条件，或回顾待选岗位。':'回到今日申请安排下一步，或到岗位库查看已选岗位。',goBtn('home','查看今日申请','compass','primary')+goBtn('shortlist','查看待选','bookmark')+(skipped.size?btn('round','开始新一轮','rotate-clockwise'):'')):
    `<div class="deck"><article id="swipe" class="panel">
      <div class="swipe-label"></div>
      ${jobSummary(j)}
      <div class="source-line small muted">${h(j.sheet)}　${h(j.source||'')}　${h(j.search_batch||'导入批次 '+j.batch_id)}</div>
      </article>
      <div class="votes">
        ${btn('reject','不感兴趣','x','no',byId(j))}
        ${btn('skip','跳过','player-skip-forward','',byId(j))}
        ${btn('heart','心动','heart','love',byId(j))}
        ${btn('keep','感兴趣','check','primary',byId(j))}
      </div></div>`
  return header+`<div class="discovery-grid" data-remaining="${queue.length}"><div class="review">
    <div class="spread small muted"><span>本轮已处理 ${done} / ${total}</span><span>已跳过 ${skipped.size} · 未筛选 ${unfiltered.length}</span></div>
    <progress class="full" value="${done}" max="${total||1}"></progress>${card}</div>${aside}</div>`
}
function progressText(remaining){
  return `第 ${S.settings.round_id} 轮 · 当前范围剩余 ${remaining} 个 · 累计看过 ${S.progress.viewed} 个岗位`
}
export function showBatch(name){
  scope={batch:name}
  S.focus=null
  resume=false
  localStorage.setItem(filterKey,JSON.stringify(scope))
  location.hash='discovery'
}
export async function setScope(el){
  const key=el?.dataset.scope, value=el?.type==='checkbox'?el.checked:el?.value
  if(!el)scope={}
  else if(key==='order'||key==='blind')await configure({[key]:value})
  else scope[key]=value
  if(key!=='blind')resume=false
  localStorage.setItem(filterKey,JSON.stringify(scope))
  await render()
}
export function askReject(ids){
  if(!ids.length)return
  pendingReject=ids
  modal(ids.length===1?'归档原因':`将 ${ids.length} 个岗位归档`,`<div class="stack">
    <div class="muted">可多选。只选经费、排名、日期等条件时，不会降低研究兴趣分。直接归档会记为研究兴趣负反馈。</div>
    <div class="reasons">${reasons.map((r,i)=>`${[0,4].includes(i)?`<b>${i===0?'研究及职业偏好':'申请条件及其他'}</b>`:''}<label><input name="reason" type="checkbox" value="${r}">${r}</label>`).join('')}</div>
    <input id="other" maxlength="1000" placeholder="自定义原因（选填）">
    <div class="spread">${btn('close','取消','','ghost')}<div class="row">${btn('reject-no-reason','直接归档')}${btn('reject-done','确认归档','archive','primary')}</div></div>
    </div>`)
}
export async function decide(action,ids){
  let kind=action, extra={}
  if(action==='reject')return askReject(ids)
  if(action.startsWith('reject-')){
    ids=pendingReject;kind='reject'
    if(action==='reject-done')extra.reasons=[...document.querySelectorAll('[name=reason]:checked')].map(e=>e.value).concat($('#other').value.trim()).filter(Boolean)
  }
  const leaving=S.page==='discovery'&&ids.includes(S.showCard)&&kind!=='undo'
  const card=leaving&&$('#swipe')
  if(card)card.classList.add('exit',kind==='reject'?'left':kind==='skip'?'up':'right')
  try{
    const [result]=await Promise.all([act(kind,ids,extra),card?new Promise(r=>setTimeout(r,160)):null])
    closeModal()
    if(kind==='undo')S.focus=result.ids[0]
    else if(leaving)resume=false
    toast(kind==='undo'?'已撤销「'+labels[result.undone_kind]+'」':`已${labels[kind]}${ids.length>1?' '+ids.length+' 个岗位':''}`)
    await render()
  }catch(err){if(card)card.className='panel';throw err}
}
export async function bindCard(run){
  const card=$('#swipe'),id=S.showCard
  if(!card)return
  if(shown!==id){
    await act('expose',[id])
    if(!card.isConnected)return
    $('#view .heading p').textContent=progressText($('.discovery-grid').dataset.remaining)
    shown=id
  }
  let start=null
  card.onpointerdown=e=>{
    if(!e.isPrimary||e.button!==0||e.target.closest('button,a,input'))return
    start={x:e.clientX,y:e.clientY}
    card.setPointerCapture(e.pointerId)
    card.classList.add('drag')
  }
  card.onpointermove=e=>{
    if(!start||!e.isPrimary)return
    const dx=e.clientX-start.x
    card.style.transform=`translateX(${dx}px) rotate(${dx/36}deg)`
    const label=card.querySelector('.swipe-label')
    label.textContent=Math.abs(dx)<24?'':dx>0?'感兴趣':'不感兴趣'
    label.classList.toggle('left',dx<0)
  }
  function reset(e){
    if(!start||!e.isPrimary)return
    const dx=e.clientX-start.x,dy=e.clientY-start.y
    card.style.transform='';card.classList.remove('drag');start=null
    card.querySelector('.swipe-label').textContent=''
    if(e.type==='pointerup'&&Math.abs(dx)>Math.min(86,card.clientWidth*.21)&&Math.abs(dx)>Math.abs(dy))
      run(dx>0?'keep':'reject',{dataset:{id}})
  }
  card.onpointerup=card.onpointercancel=reset
}
export function forgetCard(){shown=null}
