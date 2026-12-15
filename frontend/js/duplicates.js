import {api,post,h,btn,heading,goBtn,empty,modal,closeModal,refresh,toast,joined,safeLink,byId} from './core.js'
import {sourceText} from './fields.js'

const state={pending:'未筛选',shortlist:'已入选',archived:'已归档'}
const fields=[
  ['导师','advisor'],['项目编号','external_id'],['截止日期','deadline_text'],
  ['岗位链接','url'],['来源','source'],['检索批次','search_batch'],
  ['个人兴趣','interest'],['计划','plan'],['备注','note']
]

function jobSide(job, pair, rows, attrs){
  const blocked=pair.blocked[job.id]
  const choices=blocked
    ? `<span class="small muted">${h(blocked)}</span>`
    : btn('dup-choose','保留 #'+job.id+' 为主记录','git-merge','',
      attrs+` data-primary="${job.id}" data-state="${h(job.state)}"`)
  const status=joined(state[job.state],job.favorite?'心动':'',sourceText(job.application),
    job.started?'进行中':'',job.pinned?'置顶':'')
  return `<section class="dup-side">
    <div class="spread"><b class="dup-school">${h(job.school)} <small class="muted">#${job.id}</small></b>${btn('detail','完整详情','eye','ghost',byId(job))}</div>
    <h3>${h(job.title)}</h3>
    <div class="muted small">${status}</div>
    ${rows.map(([label,key])=>`<div class="dup-field">
      <span class="small muted">${h(label)}</span>
      <div>${key==='url'?safeLink(job.url,job.url):h(job[key])}</div>
    </div>`).join('')}
    <div class="dup-choice">${choices}</div>
  </section>`
}

function compare(pair, jobs){
  const sides=[jobs.get(pair.left_id),jobs.get(pair.right_id)]
  const rows=fields.filter(([,key])=>sides.some(j=>j[key]!==''&&j[key]!=null))
  const attrs=`data-left="${pair.left_id}" data-right="${pair.right_id}" data-signature="${h(pair.signature)}"`
  return `<article class="panel dup-pair">
    <header class="spread">
      <div class="row"><b>相似线索</b>${pair.reasons.map(reason=>`<span>${h(reason)}</span>`).join('')}</div>
      ${btn('dup-separate','不同课题，分别保留','','',attrs)}
    </header>
    <div class="dup-grid" style="--dup-rows:${rows.length+4}">
      ${sides.map(job=>jobSide(job,pair,rows,attrs)).join('')}
    </div>
  </article>`
}

function history(d,jobs){
  const label=d.primary_id?`主记录 #${d.primary_id} · 副本 #${d.copy_id}`:'不同课题'
  return `<article class="dup-history panel">
    <div>
      <div class="row"><b>${h(label)}</b><time class="muted small">${h(d.created_at.slice(0,16).replace('T',' '))}</time></div>
      ${d.protected?'<p class="amber">副本已有申请或首页任务，已恢复显示。可以撤回合并后重新选择。</p>':''}
      ${[d.left_id,d.right_id].map(id=>{
        const j=jobs.get(id)
        return `<div class="dup-entry">${btn('detail','#'+id,'eye','ghost',byId(j))}
          <span>${joined(j.school,j.title)}</span></div>`
      }).join('')}
    </div>
    ${btn('dup-undo','撤回决定','arrow-back-up','',byId(d))}
  </article>`
}

export async function duplicatesPage(){
  const data=await api('/api/duplicates')
  const jobs=new Map(data.jobs.map(job=>[job.id,{...job,source:sourceText(job.source),search_batch:sourceText(job.search_batch)}]))
  const {pairs,decisions}=data
  const intro=heading('岗位查重','仅合并同一课题，保留两份原始记录和历史',
    btn('dup-refresh','重新检查','rotate-clockwise')+goBtn('all','全部岗位','list'))
  return intro+`<div class="stack dup-page">
    ${pairs.length?`<div class="spread">
      <h2>疑似重复 · ${pairs.length} 组</h2>
      ${decisions.length?btn('dup-history','查看 '+decisions.length+' 条决定','chevron-down','ghost'):''}
    </div>`+pairs.map(p=>compare(p,jobs)).join(''):
      empty('没有发现其他疑似重复岗位','只比较至少有一条未归档记录的组合。')}
    ${decisions.length?`<h2 id="dup-decisions" tabindex="-1">查重决定 · ${decisions.length}</h2>`+
      decisions.map(d=>history(d,jobs)).join(''):''}
  </div>`
}

export async function duplicatesAction(action,el){
  const {left,right,primary,signature,id}=el.dataset
  if(action==='dup-refresh')return refresh()
  if(action==='dup-history')return document.getElementById('dup-decisions')?.focus()
  if(action==='dup-choose'){
    const copy=primary===left?right:left
    return modal('确认合并同一课题',`<div class="stack">
      <p>保留 <b>#${h(primary)}</b> 为主记录，<b>#${h(copy)}</b> 将退出筛选、比较和申请队列。</p>
      ${el.dataset.state==='archived'?'<p class="amber">主记录已归档，合并后该课题将保留在归档中。</p>':''}
      <p class="muted">计划、备注和申请状态仍分别保存在各自的记录中。可在查重决定中打开副本或撤回合并。</p>
      <div class="row">${btn('dup-merge','确认合并','git-merge','primary',
        `data-left="${h(left)}" data-right="${h(right)}" data-primary="${h(primary)}" data-signature="${h(signature)}"`)}
        ${btn('close','取消')}</div>
    </div>`)
  }
  if(action==='dup-undo'){
    await post('/api/duplicates/undo',{id:Number(id)})
    toast('已撤回查重决定')
  }else if(action==='dup-separate'||action==='dup-merge'){
    await post('/api/duplicates/decide',{left_id:Number(left),right_id:Number(right),
      primary_id:action==='dup-merge'?Number(primary):null,signature})
    closeModal()
    toast(primary?`已保留 #${primary} 为主记录`:'两个课题已分别保留')
  }else return
  await refresh()
}
