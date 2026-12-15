import {S,$,h,icon,btn,goBtn,heading,joined,empty,byId,findJob,guideOrder,
        modal,closeModal,api,post,render,refresh,toast} from './core.js'
import {sourceText} from './fields.js'
import {chooseWorkJob,workSubject} from './workJob.js'

const common=['学术简历','研究计划','个人陈述','动机信','成绩单','学位与毕业证明','语言成绩或豁免证明',
  '推荐信 1','推荐信 2','推荐信 3','论文或写作样本','奖学金申请表']
const endpoint=id=>'/api/materials/'+id
const size=n=>n<1024?n+' B':n<1048576?Math.ceil(n/1024)+' KB':(n/1048576).toFixed(1)+' MB'
let checklist=null,generation=0

function chooseJob(){
  const jobs=S.jobs.slice().sort(guideOrder)
  return findJob(S.workJob)||jobs.find(j=>j.guide?.active)||jobs.find(j=>j.materials_summary?.total)||
    jobs.find(j=>!j.duplicate_of&&j.state==='shortlist')||jobs.find(j=>!j.duplicate_of)
}

function switchJob(){
  const started=j=>!!j.materials_summary?.total
  const jobs=S.jobs.slice().sort((a,b)=>Number(started(b))-Number(started(a))||guideOrder(a,b))
  chooseWorkJob({action:'mat-open',jobs,filters:[
    ['常用',j=>j.id===S.workJob||started(j)||j.guide||(!j.duplicate_of&&j.state==='shortlist')],
    ['已建清单',started],['尚有缺项',j=>started(j)&&j.materials_summary.done<j.materials_summary.total]],
    summary:j=>started(j)?j.materials_summary.done+' / '+j.materials_summary.total:''})
}

function jobHeader(j,items){
  const done=items.filter(i=>i.done).length, total=items.length
  const files=items.reduce((n,i)=>n+i.files.length,0)
  const next=items.find(i=>!i.done)
  const source=sourceText(j.recheck?.materials)
  const action=j.guide?.active?btn('guide-start',j.guide.started?'继续处理':'处理申请','arrow-right','ghost',byId(j)):''
  return `<div class="mat-head">
    <div class="mat-subject">
      ${workSubject(j,action)}
      ${source?`<details><summary>材料要求 · 来自复核记录</summary><p>${h(source)}</p></details>`:''}
    </div>
    ${total?`<section class="mat-count">
      <div class="spread"><b>材料进度</b><b>${done} / ${total}</b></div>
      <progress class="full" value="${done}" max="${total}" aria-label="已完成材料"></progress>
      <p>${next?'接着准备「'+h(next.name)+'」':'清单已完成，提交前请核对原文和附件。'}</p>
      ${files?`<div class="small muted">${files} 份附件</div>`:''}
    </section>`:''}
  </div>`
}

function fileRow(job,item,file){
  return `<div class="mat-file">
    <a class="textlink" download href="${endpoint(job.id)}/${item.id}/files/${file.id}" title="下载 ${h(file.filename)}">
      ${icon('download',16)}<span>${h(file.filename)}</span></a>
    <span class="small muted">${joined(size(file.size),file.created_at.slice(0,16).replace('T',' '))}</span>
    ${btn('mat-delete-file','','x','ghost square',`data-item="${item.id}" data-file="${file.id}" title="删除附件" aria-label="删除附件 ${h(file.filename)}"`)}
  </div>`
}

function itemRow(job,item){
  const ref=`data-item="${item.id}"`
  return `<article class="mat-item">
    <div class="mat-line">
      <button data-act="mat-toggle" role="checkbox" aria-checked="${item.done}" ${ref}>
        <span>${item.done?icon('check',15):''}</span>${h(item.name)}</button>
      <div class="row mat-tools">
        ${btn('mat-upload','添加附件','upload','ghost',ref)}
        ${btn('mat-edit','','pencil','ghost square',ref+' title="编辑材料" aria-label="编辑材料 '+h(item.name)+'"')}
        ${btn('mat-delete','','trash','ghost square',ref+' title="删除材料" aria-label="删除材料 '+h(item.name)+'"')}
      </div>
    </div>
    ${item.note?`<p class="muted">${h(item.note)}</p>`:''}
    ${item.files.length?`<div class="mat-files">${item.files.map(f=>fileRow(job,item,f)).join('')}</div>`:''}
  </article>`
}

export async function materialsPage(){
  const title=heading('材料清单','进度同步至今日申请',
    S.jobs.length?btn('mat-switch','切换岗位','arrows-shuffle','ghost'):'')
  const job=chooseJob()
  if(!job)return title+empty('还没有岗位','导入或筛选岗位后即可建立清单。',goBtn('data','导入岗位','upload'))
  S.workJob=job.id
  const ticket=++generation
  const data=await api(endpoint(job.id))
  if(ticket!==generation)return ''
  checklist=data
  const tools=btn('mat-template','选择常用材料','list',data.items.length?'':'primary')+
    btn('mat-add','自定义材料','plus',data.items.length?'primary':'')
  return title+`<div class="stack mat-page">${jobHeader(job,data.items)}
    ${data.items.length?`<section class="mat-list">
      <div class="mat-list-head spread"><h2>我的清单</h2><div class="row">${tools}</div></div>
      ${data.items.map(i=>itemRow(job,i)).join('')}
    </section>`:`<section class="mat-start">
      ${icon('folder-open',32)}
      <h2>建立这份申请的材料清单</h2>
      <p>对照岗位原文选择所需材料。简历、研究计划和推荐信等可直接从常用清单添加。</p>
      <div class="row">${tools}</div>
    </section>`}
    <p class="muted small mat-storage">${icon('database',15)} 附件随本地数据库备份。常规导出和联网检索均不包含附件。</p>
  </div>`
}

export function leaveMaterials(){
  generation++
  checklist=null
}

function editor(title,content,action,label,attrs='',danger=false){
  modal(title,`<form id="mat-form" class="stack">
    ${content}
    <div class="spread">${btn('close','取消')}${btn(action,label,danger?'trash':'check',danger?'danger':'primary',attrs)}</div>
  </form>`)
  const form=$('#mat-form')
  form.oninput=form.onchange=()=>{form.dataset.workDirty='yes'}
  form.onsubmit=e=>{e.preventDefault();form.querySelector('[data-act="'+action+'"]').click()}
  form.querySelector('input:not(:disabled)')?.focus()
}

function edit(item){
  editor(item?'编辑材料':'添加自定义材料',`<label>材料名称<input name="name" required maxlength="160" value="${h(item?.name)}"></label>
    <label>备注（选填）<textarea rows="4" name="note" maxlength="4000" placeholder="例如文件格式、页数或推荐人要求">${h(item?.note)}</textarea></label>`,
    'mat-save','保存',item?`data-item="${item.id}"`:'')
}

function template(){
  const used=new Set(checklist.items.map(i=>i.name.toLowerCase()))
  editor('从常用清单选择',`<p class="small muted">请根据该岗位公告选择适用的项目。已添加的材料不会重复加入。</p>
    <div class="mat-common">${common.map(name=>`<label><input type="checkbox" name="names" value="${h(name)}" ${used.has(name.toLowerCase())?'disabled checked':''}>${h(name)}</label>`).join('')}</div>`,
    'mat-add-selected','添加所选材料')
}

function upload(item){
  editor('添加附件',`<p>${h(item.name)}</p>
    <label>选择文件<input type="file" name="file" required accept="${checklist.extensions.map(ext=>'.'+ext).join(',')}"></label>
    <p class="small muted">单件不超过 ${size(checklist.max_bytes)}。支持 ${h(checklist.extensions.join('、'))}。可以保存多个版本，添加后请自行勾选完成。</p>`,
    'mat-save-file','保存附件',`data-item="${item.id}"`)
}

function deletion(item,file){
  const name=file?file.filename:item.name
  const desc=file?'仅删除工作台中的这份附件，材料完成状态不变。':
    item.files.length?`将同时删除这项材料中的 ${item.files.length} 份附件。`:'将从本岗位清单中删除该项。'
  editor(file?'删除附件':'删除材料',`<strong>${h(name)}</strong><p>${desc}此操作无法撤销，电脑上的原文件会保留。</p>`,
    'mat-remove','确认删除',`data-item="${item.id}" data-file="${file?.id||''}"`,true)
}

export async function materialsAction(action,el){
  if(action==='mat-open'){
    const job=findJob(el.dataset.id)
    if(!job)throw new Error('请重新选择岗位')
    S.workJob=job.id
    closeModal()
    if(S.page==='materials')return render()
    location.hash='materials'
    return
  }
  if(action==='mat-switch')return switchJob()
  if(action==='mat-add')return edit()
  if(action==='mat-template')return template()
  const item=checklist.items.find(i=>i.id===Number(el.dataset.item))
  const file=item?.files.find(f=>f.id===Number(el.dataset.file))
  if(el.dataset.item&&!item||el.dataset.file&&!file)throw new Error('清单已变化，请刷新页面')
  if(action==='mat-edit')return edit(item)
  if(action==='mat-upload')return upload(item)
  if(action==='mat-delete'||action==='mat-delete-file')return deletion(item,file)
  const form=el.closest('#mat-form')
  if(form&&!form.reportValidity())return
  const base=endpoint(S.workJob),url=base+'/'+item?.id,ticket=generation
  const data=form&&new FormData(form)
  el.disabled=true
  try{
    if(action==='mat-add-selected'){
      const names=data.getAll('names')
      if(!names.length)throw new Error('请选择要添加的材料')
      await post(base+'/add',{names})
    }else if(action==='mat-save'){
      const name=data.get('name'),note=data.get('note')
      if(item)await post(url+'/edit',{name,note})
      else await post(base+'/add',{names:[name],note})
    }else if(action==='mat-toggle'){
      await post(url+'/check',{done:!item.done})
    }else if(action==='mat-save-file'){
      const chosen=data.get('file')
      if(chosen.size>checklist.max_bytes)throw new Error('单个附件不能超过 20 MB')
      await api(url+'/files',{method:'POST',body:data})
    }else if(action==='mat-remove'){
      if(file)await post(url+'/files/'+file.id+'/remove',{confirm:true})
      else await post(url+'/remove',{confirm:true,file_ids:item.files.map(f=>f.id)})
    }else return
    S.guidanceDirty=true
    if(ticket!==generation||S.page!=='materials')return
    if(form){
      delete form.dataset.workDirty
      if(form.isConnected)closeModal()
    }
    await refresh()
    if(action==='mat-toggle')$(`[data-act="mat-toggle"][data-item="${item.id}"]`)?.focus({preventScroll:true})
    else toast(action==='mat-remove'?'已删除':'已保存')
  }finally{el.disabled=false}
}
