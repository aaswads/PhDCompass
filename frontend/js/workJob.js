import {S,$,h,icon,byId,joined,modal,select,btn,safeLink,deadline} from './core.js'
import {institution} from './institution.js'

// Keep the same job context when switching between a checklist and a draft.
export function workSubject(job,actions=''){
  const {name,alias}=institution(job)
  const status=job.duplicate_of?'副本 · 主记录 #'+job.duplicate_of:job.state==='archived'?'已归档':''
  const date=deadline(job)
  const ref=joined('#'+job.id,status)
  return `<div class="work-subject">
    <div>
      <h2>${name?h(name):ref}${name?`<small>${joined(alias,'#'+job.id,status)}</small>`:''}</h2>
      ${job.title?`<p>${h(job.title)}</p>`:''}
    </div>
    <div>
      ${date?`<div class="row work-dates">${date}</div>`:''}
      <div class="row work-actions">${safeLink(job.recheck?.url||job.url,'岗位原文')}
        ${btn('detail','岗位详情','file-text','ghost',byId(job))}${actions}</div>
    </div>
  </div>`
}

// The caller chooses the order, filters and action. Job selection stays local.
export function chooseWorkJob({action,jobs=S.jobs,filters=[],summary=()=>''}){
  const groups=[...filters,['全部',()=>true]]
  const opts=groups.map(([name,test],i)=>[i,name+' '+jobs.filter(test).length])
  modal('切换岗位',`<div class="stack">
    <div class="work-pick"><input type="search" id="work-query" aria-label="搜索岗位" placeholder="学校、课题、导师或编号">
      ${select('work-filter',opts,0,'aria-label="按岗位范围筛选"')}</div>
    <div id="work-options"></div></div>`)
  const input=$('#work-query'),filter=$('#work-filter'),options=$('#work-options')
  function update(){
    const q=input.value.trim().toLowerCase()
    const rows=jobs.filter(groups[+filter.value][1]).filter(j=>!q||(/^#?\d+$/.test(q)?
      j.id===Number(q.replace('#','')):[j.school,j.title,j.advisor].some(v=>String(v||'').toLowerCase().includes(q))))
    options.innerHTML=`<p class="small muted" role="status">${q?'找到 '+rows.length+' 个岗位':'输入关键词可搜索全部岗位，包含归档记录。'}</p>`+
      rows.map(j=>{
        const status=j.duplicate_of?'副本 · 主记录 #'+j.duplicate_of:j.state==='archived'?'已归档':''
        return `<button type="button" class="work-option" data-act="${h(action)}" ${byId(j)} aria-pressed="${j.id===S.workJob}">
          <span><b>${h(j.school||'#'+j.id)}</b><small>${joined(j.school?'#'+j.id:'',status,j.title)}</small></span>
          <span class="small">${h(summary(j))}${icon(j.id===S.workJob?'check':'chevron-right',15)}</span></button>`
      }).join('')
    options.scrollTop=0
  }
  input.focus()
  input.oninput=()=>{filter.value=input.value.trim()?groups.length-1:0;update()}
  filter.onchange=update
  input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)options.querySelector('button')?.click()}
  update()
}
