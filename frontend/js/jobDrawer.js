import {S,$,h,btn,byId,joined,deadline,score,labels,modal,api,safeLink,chips,onCalendar} from './core.js'
import {institution} from './institution.js'
import {sourceText} from './fields.js'
import {planFields,watchNodes} from './planning.js'

const sections={overview:'概览',plan:'申请计划',materials:'材料',contacts:'导师联系'}
const kinds={sent:'发出邮件',received:'收到回复',meeting:'会面交流',note:'个人笔记',completed:'完成跟进'}
const block=(title,body)=>body?`<section class="drawer-block"><h3>${title}</h3>${body}</section>`:''
const facts=entries=>Object.entries(entries).filter(([,v])=>v!=null&&v!=='')
  .map(([k,v])=>`<dt>${h(k)}</dt><dd>${h(v)}</dd>`).join('')

function switcher(id,ids){
  const i=ids.indexOf(id)
  if(i<0||ids.length<2)return ''
  const move=(next,ic,label)=>btn('detail','',ic,'ghost square',`title="${label}" aria-label="${label}" data-adjacent ${next?'data-id="'+next+'"':'disabled'}`)
  return `<div class="drawer-arrows">${move(ids[i-1],'arrow-left','上一个岗位')}
    <small>${i+1} / ${ids.length}</small>${move(ids[i+1],'arrow-right','下一个岗位')}</div>`
}

export function rankDetails(j,guide,blind){
  const scaled=(value,max)=>Number.isFinite(value)?score(value)+' / '+max:''
  const values=facts({
    '推荐分':blind?'':scaled(guide?.score,100),'AI 匹配':blind?'':scaled(j.score,10),
    '个人兴趣':scaled(j.interest,10),'优先级':score(j.priority),'比较倾向':scaled(j.interest_estimate,100),
    'Elo':j.comparisons?Math.round(j.elo):'','今日顺序':guide?.rank
  })
  return values?block('排序依据',`<dl class="drawer-rank">${values}</dl>`):''
}

function history(j,blind){
  const raw=Object.entries(j.raw||{}).map(([k,v])=>[k,sourceText(v)]).filter(([,v])=>v!=='')
    .map(([k,v])=>`<dt>${h(k)}</dt><dd>${safeLink(j.links?.[k],v)||h(v)}</dd>`).join('')
  const batch=j.search_batch||'导入批次 '+j.batch_id
  return `<details><summary>来源和操作记录</summary>
    <p class="muted small">#${j.id}　${h(batch)}　${h(j.sheet)} 第 ${j.row} 行　${h(j.source)}</p>
    ${blind?'盲选期间隐藏原始字段。':`<dl>${raw}</dl>`}
    ${j.history.map(e=>`<div class="small">${h(e.created_at.slice(0,19).replace('T',' '))}　第 ${e.round_id} 轮　${h(labels[e.kind]||e.kind)} ${e.undone?' (已撤销)':''}</div>`).join('')}</details>`
}

function overview(j,g,flag){
  const blind=S.settings.blind,check=j.recheck||{},date=deadline(j)
  const step=j.plan||g?.step
  const source=facts({'语言要求':j.language,'申请费用':j.fee,'资助':j.funding,'薪资':j.salary,'导师':j.advisor,
    '研究方向':j.direction,'方法':j.methods,'近期议题':j.topics,'研究背景':j.background,'学科排名':j.subject_rank,
    '原表状态':blind?'':j.source_status,'原表备注':blind?'':j.source_note,'AI 推荐理由':blind?'':j.reason,'归档原因':j.reasons.join('、')})
  const reviewed=facts(Object.fromEntries(Object.entries({'语言':check.language,'申请材料':check.materials,
    '资助':check.funding,'国际生':check.international,'资格':check.eligibility,'导师':check.advisor,'申请方式':check.route})
    .map(([k,v])=>[k,sourceText(v)])))
  const links=Object.entries(j.links||{}).filter(([,v])=>v!==j.url).map(([k,v])=>safeLink(v,k)).join('')
  return `<div class="stack">
    ${step?`<div class="drawer-next"><b>${j.plan?'我的计划':'下一步'}</b><p>${h(step)}</p></div>`:''}
    ${block('日期节点',date+(j.deadline_text?`<p class="muted small">${h(j.deadline_text)}</p>`:''))}
    <div class="row drawer-links">${flag}${h(sourceText(j.application))}
      ${g?.active?btn('guide-start',g.started?'继续处理':'开始处理','arrow-right','primary',byId(j)):''}
      ${onCalendar(j)?btn('cal-open','申请日历','calendar-event','ghost',byId(j)):''}
    </div>
    ${j.description?block('岗位介绍',`<p>${h(j.description)}</p>`):''}
    ${j.recheck?block('复核记录',`<p class="small muted">${joined({open:'复核时开放',closed:'复核时关闭'}[check.status],check.checked_at)}</p>
      <dl>${reviewed}</dl>${safeLink(check.url,'复核来源')}`):''}
    ${rankDetails(j,g,blind)}
    <dl>${source}</dl>
    ${j.note?block('个人备注',`<p>${h(j.note)}</p>`):''}
    ${chips(j,200)}
    <div class="row">${links}${j.duplicate_of?btn('detail','查看主记录 #'+j.duplicate_of,'git-merge','',`data-id="${j.duplicate_of}"`):
      btn('recheck-open','复核此岗位','shield-check','',byId(j))}</div>
    ${history(j,blind)}
    <div class="row">${j.state==='pending'?btn('keep','加入待选','bookmark','',byId(j)):''}
      ${j.state==='archived'?btn('restore','恢复','restore','',byId(j)):btn('reject','归档','archive','danger',byId(j))}</div>
  </div>`
}

function editor(j,compact,tagPicker){
  return `<form id="job-edit" class="stack" data-job="${j.id}">
    ${planFields(j,compact)}
    <label>个人备注<textarea maxlength="20000" rows="3" id="note">${h(j.note)}</textarea></label>
    <details><summary>编辑并确认标签（${j.tags.length}）</summary>${tagPicker(j)}
      <label class="row"><input type="checkbox" id="confirm-tags">将勾选项确认为人工标签</label></details>
    <div class="dialog-actions spread">${btn('close','取消','', 'ghost')}
      ${btn('save-job',compact?'保存计划':'保存修改','check','primary',byId(j))}</div>
  </form>`
}

function checklist({items},id){
  return `<div class="spread"><b>材料清单 · ${items.filter(m=>m.done).length} / ${items.length}</b>
    ${btn('mat-open','管理材料','folder-open','',`data-id="${id}"`)}</div>`+
    (items.length?items.map(m=>`<div class="drawer-record">
      <div class="spread"><b>${h(m.name)}</b><small class="muted">${m.done?'已完成':'未完成'}</small></div>
      ${m.note?`<p>${h(m.note)}</p>`:''}
      ${m.files.map(file=>`<a class="textlink" download href="/api/materials/${id}/${m.id}/files/${file.id}">${h(file.filename)}</a>`).join('')}
    </div>`).join(''):'<p class="muted">还没有添加材料。</p>')
}

function correspondence({profile,logs},id){
  const entries=logs.filter(log=>!log.undone)
  const detail=facts({'导师':profile.name,'邮箱':profile.email,'联系要求':profile.notes,'下次跟进':profile.next_on,'草稿主题':profile.subject})
  return `<div class="spread"><b>沟通记录 · ${entries.length}</b>
    ${btn('contact-open','管理联系','users','',`data-id="${id}"`)}</div>
    <dl>${detail}</dl>${safeLink(profile.url,'导师主页')}`+
    (entries.length?entries.map(log=>`<div class="drawer-record">
      <small class="muted">${joined(log.happened_on,kinds[log.kind],log.person)}</small>
      ${log.notes?`<p>${h(log.notes)}</p>`:''}
    </div>`).join(''):'<p class="muted">还没有沟通记录。</p>')
}

// Private notes are only requested for the current job when their tab opens.
export async function showSection(key){
  if(!Object.hasOwn(sections,key))return
  const root=$('#dialog .job-drawer')
  if(!root)return
  for(const button of root.querySelectorAll('[data-section]'))button.setAttribute('aria-pressed',button.dataset.section===key)
  for(const section of root.querySelectorAll('[data-pane]'))section.hidden=section.dataset.pane!==key
  $('#dialog').scrollTop=0
  if(key!=='materials'&&key!=='contacts')return
  const pane=root.querySelector('[data-pane="'+key+'"]'),id=Number(root.dataset.id)
  pane.textContent='正在读取…'
  try{
    const data=await api('/api/'+key+'/'+id)
    if(pane.isConnected)pane.innerHTML=key==='materials'?checklist(data,id):correspondence(data,id)
  }catch(error){pane.textContent=error.message}
}

export function openDrawer(j,{ids,guide,compact,flag,favorite,tagPicker}){
  const {name,alias}=institution(j)
  const start=compact?'plan':'overview'
  const meta=joined(alias,j.region||j.country,j.qs?['QS',j.qs_year,j.qs].filter(Boolean).join(' '):'')
  const controls=switcher(j.id,ids)+favorite
  modal((compact?'编辑申请计划':'岗位详情')+' · #'+j.id,`<div class="job-drawer" ${byId(j)}>
    <h2>${h(name||'#'+j.id)}</h2>
    ${j.title?`<p>${h(j.title)}</p>`:''}
    <div class="row drawer-meta">${meta?`<small>${meta}</small>`:''}${safeLink(j.url)}</div>
    <nav class="drawer-nav" aria-label="岗位信息">${Object.entries(sections).map(([key,label])=>
      btn('detail-section',label,'','',`data-section="${key}" aria-pressed="${start===key}"`)).join('')}</nav>
    <div data-pane="overview" ${compact?'hidden':''}>${overview(j,guide,flag)}</div>
    <div data-pane="plan" ${compact?'':'hidden'}>${editor(j,compact,tagPicker)}</div>
    <div data-pane="materials" aria-live="polite" hidden></div>
    <div data-pane="contacts" aria-live="polite" hidden></div>
  </div>`,'drawer',controls)
  watchNodes(j)
  const form=$('#job-edit')
  form.oninput=form.onchange=e=>{
    form.dataset.dirty='yes'
    if(e.target.name==='tag')$('#confirm-tags').checked=true
  }
  form.onsubmit=e=>{e.preventDefault();form.querySelector('[data-act=save-job]').click()}
}
