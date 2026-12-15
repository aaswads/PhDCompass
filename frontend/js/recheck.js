import {S,$,h,btn,icon,heading,empty,goBtn,findJob,dueSoon,deadlineOrder,deadline,joined,
        safeLink,modal,closeModal,api,post,refresh,render,toast} from './core.js'
import {sourceText} from './fields.js'

const endpoint='/api/recheck'
const active=r=>r&&['queued','running'].includes(r.status)
const scopes={selected:'所选岗位',favorites:'心动',soon:'14 天内',candidates:'所有未提交'}
const labels={status:'受理情况',deadline:'申请截止',time:'当地时间',timezone:'时区',department:'院系与授位',
  funding_type:'资助类型',funding:'资助详情',international:'国际生条件',eligibility:'学历与专业',language:'语言要求',
  advisor:'导师与联系',materials:'申请材料',route:'申请途径',url:'岗位链接',evidence:'公告依据'}
const statuses={open:'正在受理',closed:'已停止受理',uncertain:''}
const funding={salary:'带薪雇佣',studentship:'奖学金',competitive:'竞争性资助',partial:'部分资助',self_funded:'自费',unknown:''}
const when=value=>value?.slice(0,16).replace('T',' ')
const parseIds=value=>[...new Set(String(value||'').split(',').map(Number).filter(n=>Number.isSafeInteger(n)&&n>0))]
let data, timer, epoch=0, selected=[], scope='', sequence=[], batch=0, offset=0, detect=false

function groups(){
  const all=S.jobs.filter(j=>!j.duplicate_of)
  const candidates=all.filter(j=>j.state!=='archived'&&['准备申请','未申请'].includes(j.application))
    .sort((a,b)=>deadlineOrder(a,b)||Number(b.favorite)-Number(a.favorite)||a.id-b.id)
  const explicit=new Set(selected)
  return {selected:all.filter(j=>explicit.has(j.id)),favorites:candidates.filter(j=>j.favorite),
          soon:candidates.filter(dueSoon),candidates}
}

function selectScope(name, lists=groups()){
  scope=name
  sequence=lists[name].map(j=>j.id)
  batch=0
}

function ready(){
  return data.codex.ready&&data.skills.length===3&&data.skills.every(s=>s.ready)
    &&!S.recheckActive&&!data.poolActive
}

function picker(){
  const lists=groups()
  if(!scope)selectScope(lists.favorites.length?'favorites':lists.soon.length?'soon':'candidates',lists)
  // Freeze the order while reviewing batches. A changed deadline must not shift a job
  // to a page that has already been checked.
  const pages=Math.ceil(sequence.length/data.limit)
  const jobs=sequence.slice(batch*data.limit,(batch+1)*data.limit).map(findJob).filter(j=>j&&!j.duplicate_of)
  const tabs=Object.entries(scopes).filter(([key])=>key!=='selected'||selected.length).map(([key,name])=>
    btn('recheck-scope',`${name} ${lists[key].length}`,'','',`data-recheck-scope="${key}" aria-pressed="${key===scope}"`)).join('')
  const row=j=>{
    const valid=j.school&&j.title&&(j.url||j.external_id)
    return `<label class="rc-row"><input type="checkbox" name="rc-job" value="${j.id}" ${valid?'checked':'disabled'}>
      <span><span class="rc-school">${joined(j.school,j.external_id)}</span>
      <span class="rc-title">${h(j.title)}</span><span class="row small muted">${deadline(j)}
      ${j.recheck?joined('复核于 '+j.recheck.checked_at,statuses[j.recheck.status]):''}
      ${valid?'':'缺少学校、标题或公开岗位标识'}</span></span></label>`
  }
  const controls=pages>1?`<div class="spread rc-pages">
    ${btn('recheck-prev','上一批','','ghost',batch?'':'disabled')}
    <span>第 ${batch+1} / ${pages} 批</span>
    ${btn('recheck-next','下一批','','ghost',batch+1<pages?'':'disabled')}</div>`:''
  const missing=data.skills.filter(s=>!s.ready).map(s=>s.name)
  const note=!data.codex.ready?data.codex.message:missing.length?'缺少技能规则　'+missing.join('、'):
    data.poolActive?'候选池正在联网检索，结束后可重新检测。':''
  return `<div class="spread"><h2>复核范围</h2>${btn('recheck-detect','重新检测','rotate-clockwise','ghost')}</div>
    <div class="row rc-tabs">${tabs}</div>
    <p class="small muted">${scope==='selected'?'仅复核你选中的岗位。':'自动分组仅包含未归档、尚未提交申请的岗位。'}
    每批最多 ${data.limit} 个，下一批需单独启动。</p>
    <div>${controls}${jobs.length?jobs.map(row).join(''):`<div class="rc-blank">
      <p>这个范围内没有可复核的岗位</p>${goBtn('all','去岗位库选择','arrow-right')}</div>`}</div>
    <p class="rc-policy muted small">${icon('shield-check',17)}<span>使用 PhD Radar、Euro PhD 和 PhD Compass 规则。
    联网将消耗当前 Codex 账号额度。仅发送所选岗位的学校、标题、官方编号和公开链接。</span></p>
    ${note?`<p class="amber small">${h(note)}</p>`:''}
    <div class="spread rc-footer"><span class="muted small">原始资料和人工修改都会保留</span>
    ${btn('recheck-start','核对本批岗位','search','primary',ready()&&jobs.length?'':'disabled')}</div>`
}

function value(key,v){
  if(key==='status'&&Object.hasOwn(statuses,v))return statuses[v]
  if(key==='funding_type'&&Object.hasOwn(funding,v))return funding[v]
  if(key==='deadline'&&v==='rolling')return '滚动受理'
  return sourceText(v)
}

function finding(item){
  const v=item.result, old=item.original
  const text=joined(sourceText(old.school),sourceText(old.title))
  const links=v?safeLink(v.url,'岗位公告')+(v.authority_url!==v.url?safeLink(v.authority_url,'机构依据'):''):safeLink(old.url,'原始链接')
  const detail=findJob(item.job_id)?btn('detail','查看岗位','','ghost',`data-id="${item.job_id}"`):''
  if(!v)return `<div class="rc-item"><b>${text}</b><p class="muted">${h(item.message)}</p>
    <div class="row">${links}${detail}</div></div>`
  let changed=0
  const fields=Object.entries(labels).map(([key,label])=>{
    const oldText=value(key,item.changes[key]), current=value(key,v[key])
    if(!current)return ''
    if(oldText&&oldText!==current)changed++
    const previous=oldText&&oldText!==current?`<div class="rc-old">此前　${h(oldText)}</div>`:''
    return `<dt>${h(label)}</dt><dd>${previous}${h(current)}</dd>`
  }).join('')
  return `<div class="rc-item"><b>${text}</b><div class="row small">
    <strong class="${v.status==='closed'?'red':'rc-school'}">${h(value('status',v.status))}</strong>
    ${joined(value('deadline',v.deadline),v.time,v.timezone)}
    ${changed?`<span class="amber">${changed} 项变化</span>`:''}</div>
    <details><summary>查看公告依据与申请要求</summary><dl>${fields}</dl></details>
    <div class="row">${links}${detail}</div></div>`
}

function progress(run){
  return `<div class="spread inset"><div role="status"><b>${h(run.message)}</b>
    <p class="small muted">${run.items.length} 个岗位 · ${run.searches} 次网页检索</p></div>
    ${btn('recheck-cancel','取消复核','x','danger',`data-id="${h(run.id)}"`)}</div>`
}

function historyPanel(){
  const runs=data.runs.filter(r=>!active(r))
  const past=r=>{
    const summary=joined(when(r.created_at),r.items.length+' 个岗位',r.searches+' 次网页检索')
    const items=r.status==='completed'?r.items.map(finding).join(''):
      `<p class="muted">${r.items.map(i=>h(sourceText(i.original.title))).join('、')}</p>`
    return `<details class="rc-record" ${r===runs[0]?'open':''}>
      <summary>${summary}</summary><p class="${r.status==='failed'?'red':'muted'}">${h(r.message)}</p>
      ${items}</details>`
  }
  const buttons=!S.recheckActive&&(offset||data.more)?`<div class="row">
    ${btn('recheck-newer','较新','','ghost',offset?'':'disabled')}
    ${btn('recheck-older','更早','','ghost',data.more?'':'disabled')}</div>`:''
  return `<div class="spread"><h2>复核记录</h2>${buttons}</div>
    ${runs.length?runs.map(past).join(''):`<div class="rc-blank">${icon('inbox',30)}
      <h3>尚无复核记录</h3><p>复核后可查看官方依据、申请条件，以及截止时间等信息的变化。</p></div>`}`
}

function watch(run,ticket){
  timer=setTimeout(async()=>{
    try{
      const current=await api(`${endpoint}/${run.id}`)
      if(ticket!==epoch||S.page!=='recheck')return
      if(!active(current)){
        if($('#dialog [data-act="recheck-stop"]'))closeModal()
        toast(current.message)
        return await refresh()
      }
      $('#rc-progress').innerHTML=progress(current)
    }catch(err){
      if(ticket!==epoch||S.page!=='recheck')return
      toast(err.message)
    }
    watch(run,ticket)
  },2500)
}

export function leaveRecheck(){
  epoch++
  clearTimeout(timer)
  scope=''
  sequence=[]
  selected=[]
  offset=0
}

export async function recheckPage(){
  const ticket=++epoch
  clearTimeout(timer)
  const title=heading('岗位复核','仅核对已收录岗位的官方公告，不提交申请或联系导师')
  try{
    const url=`${endpoint}?offset=${offset}&recheck=${detect}`
    detect=false
    const next=await api(url)
    if(ticket!==epoch)return ''
    data=next
    const running=data.runs.find(active)
    if(!offset){
      if(S.recheckActive&&!running){
        const state=await api('/api/state')
        if(ticket!==epoch)return ''
        Object.assign(S,state)
        S.profile=null
      }
      S.recheckActive=!!running
      if(running)watch(running,ticket)
    }
    return title+`<div class="stack rc-page">
      <div id="rc-progress">${running?progress(running):''}</div>
      <div class="rc-layout"><section id="rc-picker" class="stack">${picker()}</section>
        <section class="stack rc-history">${historyPanel()}</section></div></div>`
  }catch(err){
    return title+empty('无法读取复核记录',err.message,btn('recheck-detect','重新加载','rotate-clockwise'))
  }
}

export async function recheckAction(action,el){
  if(action==='recheck-open'){
    selected=parseIds(el.dataset.ids||el.dataset.id)
    selectScope(selected.length?'selected':el.dataset.recheckScope||'favorites')
    offset=0
    if(S.page!=='recheck'){location.hash='recheck';return}
    closeModal()
    return render()
  }
  if(action==='recheck-detect'){detect=true;offset=0;return render()}
  if(action==='recheck-newer'||action==='recheck-older'){
    offset=action==='recheck-newer'?Math.max(0,offset-10):offset+data.runs.length
    return render()
  }
  if(['recheck-scope','recheck-prev','recheck-next'].includes(action)){
    if(action==='recheck-scope')selectScope(el.dataset.recheckScope)
    else batch+=action==='recheck-prev'?-1:1
    $('#rc-picker').innerHTML=picker()
    return
  }
  if(action==='recheck-start'){
    const ids=Array.from(document.querySelectorAll('#rc-picker input:checked')).map(e=>Number(e.value))
    if(!ids.length)return toast('请勾选本批需要复核的岗位')
    if(!ready())return
    const list=ids.map(findJob).map(j=>`<li>${joined(j.school,j.title)}</li>`).join('')
    return modal(`联网复核 ${ids.length} 个岗位`,`<div class="stack">
      <ol class="rc-list">${list}</ol><p>这将启动一次 Codex 联网任务并消耗当前账号额度。仅发送上述岗位的学校、标题、编号与公开链接。
      个人备注、申请记录、偏好和评分都留在本机。</p>
      <div class="row">${btn('close','返回调整')}${btn('recheck-confirm','开始联网复核','search','primary',`data-ids="${ids.join(',')}"`)}</div></div>`)
  }
  if(action==='recheck-cancel'){
    return modal('取消本批复核',`<div class="stack"><p>已发起的请求可能已消耗额度。取消后本批结果将不再采用。</p>
      <div class="row">${btn('close','继续复核')}${btn('recheck-stop','确认取消','x','danger',`data-id="${h(el.dataset.id)}"`)}</div></div>`)
  }
  if(action==='recheck-confirm'||action==='recheck-stop'){
    const start=action==='recheck-confirm'
    const run=start?await post(endpoint+'/start',{ids:parseIds(el.dataset.ids),confirm:true}):
                    await post(`${endpoint}/${el.dataset.id}/cancel`,{})
    S.recheckActive=!!active(run)
    if(S.page!=='recheck')return
    closeModal()
    offset=0
    toast(start?'已启动复核':run.message)
    return refresh()
  }
}
