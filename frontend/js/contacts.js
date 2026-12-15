import {S,$,h,api,post,heading,goBtn,byId,btn,select,joined,safeLink,guideOrder,modal,closeModal,
        findJob,empty,refresh,render,toast,onCalendar} from './core.js'
import {sourceText} from './fields.js'
import {chooseWorkJob,workSubject} from './workJob.js'

const endpoint='/api/contacts/'
const kinds={sent:'发出邮件',received:'收到回复',meeting:'会面交流',note:'个人笔记'}
const templates=[['inquiry','咨询名额'],['funding','咨询资助'],['followup','跟进申请']]
let current=null, events, epoch=0

const input=(name,title,value,limit,type='text')=>`<label>${title}
  <input id="ct-${name}" name="${name}" type="${type}" maxlength="${limit}" value="${h(value)}"></label>`
const userInput=()=>$('#ct-form')
const currentData=()=>Object.fromEntries(new FormData(userInput()))
const dirty=()=>userInput()?.dataset.workDirty==='yes'
const modified=form=>{form.dataset.workDirty='yes'}
const dayLabel=day=>day===S.today?'今天跟进':day<S.today?'跟进日已过':'下次跟进'
const candidate=j=>!j.duplicate_of&&j.state==='shortlist'
const lead=j=>candidate(j)&&j.effective_track==='lead'
const scheduled=j=>onCalendar(j)&&j.contact_summary?.next_on
const compareJobs=(a,b)=>(scheduled(a)||'9999-12-31').localeCompare(scheduled(b)||'9999-12-31')||
  Number(lead(b))-Number(lead(a))||guideOrder(a,b)

function picker(){
  return chooseWorkJob({
    action:'contact-open',jobs:S.jobs.slice().sort(compareJobs),
    filters:[['常用',j=>candidate(j)||j.contact_summary?.configured],
      ['导师线索',lead],['有提醒',scheduled],['已沟通',j=>j.contact_summary?.count]],
    summary:j=>[j.contact_summary?.next_on?'跟进 '+j.contact_summary.next_on:'',
      j.contact_summary?.count?'沟通 '+j.contact_summary.count+' 次':'',
      j.contact_summary?.has_draft?'已存草稿':''].filter(Boolean).join(' · ')
  })
}

function reminders(jobs){
  const ordered=jobs.filter(scheduled).sort(compareJobs)
  if(!ordered.length)return ''
  return `<div class="ct-reminders">
    <div class="spread"><h2>跟进提醒 <small class="muted">${ordered.length}</small></h2>
      ${goBtn('calendar','查看日历','calendar-event','ghost')}</div>
    <div class="ct-upcoming">${ordered.slice(0,3).map(j=>`
      <button type="button" data-act="contact-open" ${byId(j)} title="${joined('#'+j.id,j.school,j.title)}">
        <time class="${j.contact_summary.next_on<=S.today?'amber':'muted'}">${h(j.contact_summary.next_on)}</time>
        <span class="ellipsis">${joined('#'+j.id,j.school)}</span>
      </button>`).join('')}</div>
    </div>`
}

function profileFields(job,p){
  const advisor=sourceText(job.recheck?.advisor)||sourceText(job.advisor)
  const next=p.next_on
  return `<section class="stack ct-profile">
    <div class="spread"><h2>导师资料</h2>${safeLink(p.url,'导师主页')}</div>
    ${advisor?`<p class="ct-source small"><span class="muted">来源记录</span>${h(advisor)}</p>`:''}
    ${input('name','导师称呼',p.name,200)}
    ${input('email','联系邮箱',p.email,320,'email')}
    ${input('url','导师主页链接',p.url,2048,'url')}
    <label>研究方向与联系要求<textarea id="ct-notes" name="notes" rows="3" maxlength="5000">${h(p.notes)}</textarea></label>
    <div class="ct-reminder stack">
      <label>下次跟进日期 <span class="muted small">北京时间</span>
        <input type="date" id="ct-next" name="next_on" max="9999-12-31" value="${h(next)}"></label>
      ${next?`<div class="spread">
        <b class="${next<=S.today?'amber':''} small">${dayLabel(next)}</b>
        <div class="row">${btn('contact-complete','完成跟进','check')}${btn('contact-clear','清除','','ghost')}</div>
      </div>`:''}
    </div>
  </section>`
}

function draftFields(p){
  return `<section class="stack ct-draft">
    <div class="spread"><h2>英文联系草稿</h2>
      <div class="row">${select('ct-template',templates,'inquiry','aria-label="联系目的"')}
      ${btn('contact-compose','生成草稿','file-text','ct-compose')}</div>
    </div>
    <p class="muted small">填写称呼、课题和署名后生成草稿。复制前请核对内容。</p>
    <div class="ct-two">
      ${input('topic','英文课题或研究方向',p.topic,250)}
      ${input('signature','本人署名',p.signature,100)}
    </div>
    ${input('subject','邮件主题',p.subject,500)}
    <label>邮件正文<textarea id="ct-body" name="body" rows="10" maxlength="20000" lang="en">${h(p.body)}</textarea></label>
    <div class="spread">
      <div class="row">${btn('contact-copy-subject','复制主题','','ghost')}${btn('contact-copy-body','复制正文','','ghost')}</div>
      ${btn('contact-copy-all','复制整封草稿','file-text')}
    </div>
  </section>`
}

function draft(profile,mode){
  const {name,topic,signature}=profile
  const topicLabel=topic.trim()
  const focus=topicLabel?' on '+topicLabel:''
  const [subject,text]={
    inquiry:['PhD supervision inquiry','I am interested in pursuing a PhD'+focus+'. Are you considering new doctoral students for the next intake? If so, could you let me know which research projects are open and what information would help you assess a potential fit?'],
    funding:['PhD funding inquiry','I am exploring PhD opportunities'+focus+'. Could you let me know whether doctoral applicants can be considered for funding through your group? I would also appreciate guidance on any separate funding application and its deadline.'],
    followup:['PhD application follow-up','I wanted to check whether there are any updates on doctoral recruitment'+focus+'. Could you let me know the expected timeline for the next stage and whether any further information would be helpful?']
  }[mode]
  return {subject:subject+(topicLabel?' — '+topicLabel:''),
    body:[name.trim()?'Dear '+name.trim()+',':'Hello,',text,'Thank you for your time.',
      'Best regards,'+(signature.trim()?'\n'+signature.trim():'')].join('\n\n')}
}

function timeline(logs){
  function row(log){
    const attr=`data-log="${log.id}"`
    return `<article class="ct-log">
      <div><div class="row"><time class="muted small">${h(log.happened_on)}</time>
        <strong>${joined(kinds[log.kind]||'完成跟进提醒',log.person)}</strong></div>
        ${log.notes?`<p>${h(log.notes)}</p>`:`<p class="muted small">原跟进日 ${h(log.reminder_on)}</p>`}
      </div>
      <div class="row">${log.undone?btn('contact-restore','恢复','restore','',attr):
        (log.kind==='completed'?'':btn('contact-edit','修改','pencil','ghost',attr))+
        btn('contact-undo','撤销','arrow-back-up','ghost',attr)}</div>
    </article>`
  }
  const active=logs.filter(log=>!log.undone),removed=logs.filter(log=>log.undone)
  return `<section class="stack ct-history">
    <div class="spread"><h2>沟通历史 <small class="muted">${active.length}</small></h2>
        ${btn('contact-add','记录沟通','plus')}</div>
    ${active.length?active.map(row).join(''):'<p class="muted">在这里手动记录邮件、回复、会面与笔记。复制草稿不会自动新增记录。</p>'}
    ${removed.length?`<details><summary>已撤销 · ${removed.length}</summary>${removed.map(row).join('')}</details>`:''}
  </section>`
}

function logDialog(log){
  const p=current.profile
  modal(log?'修改沟通记录':'记录沟通',`<form class="stack" id="ct-log-form" autocomplete="off">
    <div class="ct-two">
      <label>日期<input name="happened_on" type="date" max="${S.today}" value="${h(log?.happened_on||S.today)}" required></label>
      <label>类型${select('ct-kind',Object.entries(kinds),log?.kind||'note','name="kind"')}</label>
    </div>
    ${input('person','联系人',log?.person??p.name,200)}
    <label>内容<textarea id="ct-message" name="notes" rows="5" maxlength="5000" required>${h(log?.notes)}</textarea></label>
    <div class="dialog-actions spread">${btn('close','取消')}${btn('contact-log','保存记录','check','primary',log?`data-log="${log.id}"`:'')}</div>
  </form>`)
  const form=$('#ct-log-form')
  form.oninput=form.onchange=()=>modified(form)
  form.onsubmit=e=>{e.preventDefault();form.querySelector('[data-act="contact-log"]').click()}
}

function bind(){
  events?.abort()
  events=new AbortController()
  const host=$('#view')
  host.addEventListener('input',e=>{
    if(e.target.closest('#ct-form')&&e.target.name)modified(userInput())
  },{signal:events.signal})
  host.addEventListener('submit',e=>{
    if(e.target===userInput()){e.preventDefault();userInput().querySelector('[data-act="contact-save"]').click()}
  },{signal:events.signal})
}

export function leaveContacts(){
  events?.abort()
  epoch++
  current=null
}

export async function contactsPage(){
  const ticket=++epoch
  const intro=heading('导师联系','仅在本地保存，不会发送邮件',
    S.jobs.length?btn('contact-choose','切换岗位','arrows-shuffle','ghost'):'')
  const job=findJob(S.workJob)||S.jobs.slice().sort(compareJobs).find(j=>candidate(j)||scheduled(j)||j.contact_summary?.configured)||S.jobs[0]
  if(!job)return intro+empty('还没有可以联系的岗位','导入或筛选岗位后，在这里管理导师和联系记录。',goBtn('all','查看岗位','briefcase'))
  S.workJob=job.id
  const data=await api(endpoint+job.id)
  if(ticket!==epoch)return ''
  current=data
  bind()
  const p=data.profile
  return intro+`<div class="stack ct-page">
    <div class="ct-job">${workSubject(job)}${reminders(S.jobs)}</div>
    <form id="ct-form" class="stack" autocomplete="off">
      <div class="ct-grid">${profileFields(job,p)}${draftFields(p)}</div>
      <div class="ct-save spread">
        <span class="small muted"><strong>有未保存的更改</strong>${onCalendar(job)?'保存后，跟进日期会同步至申请日历。':'当前岗位不在申请日历范围内，跟进日期仅保存在此页。'}</span>
        <div class="row">${btn('contact-reset','取消修改','','ghost')}${btn('contact-save','保存资料与草稿','device-floppy','primary')}</div></div>
    </form>
    ${timeline(data.logs)}
  </div>`
}

async function save(payload,message,form=userInput()){
  const {job_id,version}=current.profile
  const ticket=epoch
  await post(endpoint+job_id,{version,...payload})
  S.guidanceDirty=true
  if(ticket!==epoch||S.page!=='contacts')return
  delete form.dataset.workDirty
  if(form.id==='ct-log-form')closeModal()
  toast(message)
  await refresh()
}

async function copy(action){
  const {subject,body}=currentData()
  const texts={'contact-copy-subject':subject,'contact-copy-body':body,
    'contact-copy-all':[subject.trim()?'Subject: '+subject:'',body].filter(Boolean).join('\n\n')}
  const text=texts[action]
  if(!text.trim())return toast('请先填写要复制的内容')
  try{
    await navigator.clipboard.writeText(text)
    toast('已复制到剪贴板')
  }catch{
    modal('手动复制',`<label>已选中文字，可按 Ctrl+C 复制<textarea id="ct-copy" rows="10" readonly>${h(text)}</textarea></label>`)
    $('#ct-copy').select()
  }
}

export async function contactsAction(action,el){
  if(action==='contact-open'){
    const job=findJob(el.dataset.id)
    if(!job)return toast('找不到岗位')
    if(S.page==='contacts'&&dirty()&&!confirm('放弃尚未保存的联系资料并切换岗位？'))return
    closeModal()
    S.workJob=job.id
    if(S.page!=='contacts'){location.hash='contacts';return}
    return render()
  }
  if(!current||S.page!=='contacts')return
  if(action==='contact-choose')return picker()
  if(action.startsWith('contact-copy-'))return copy(action)
  if(action==='contact-compose'){
    const values=currentData()
    if((values.subject||values.body)&&!confirm('重新生成会替换当前主题与正文，继续吗？'))return
    const message=draft(values,$('#ct-template').value)
    $('#ct-subject').value=message.subject
    $('#ct-body').value=message.body
    modified(userInput())
    $('#ct-body').focus()
    return
  }
  if(action==='contact-reset'){
    userInput().reset()
    delete userInput().dataset.workDirty
    return
  }
  if(action==='contact-save'){
    if(!userInput().reportValidity())return
    return save({action:'save',profile:currentData()},'已保存联系资料和草稿')
  }
  if(dirty())return toast('请先保存或取消当前修改')
  const id=Number(el.dataset.log)
  if(action==='contact-clear'){
    const next=currentData()
    next.next_on=''
    return save({action:'save',profile:next},'已清除跟进日期')
  }
  if(action==='contact-complete')return save({action:'complete'},'已完成跟进提醒')
  if(action==='contact-add')return logDialog()
  if(action==='contact-edit')return logDialog(current.logs.find(log=>log.id===id))
  if(action==='contact-log'){
    const form=$('#ct-log-form')
    if(!form.reportValidity())return
    const log=Object.fromEntries(new FormData(form))
    if(!log.notes.trim())throw new Error('请填写沟通内容')
    return save({...log,id:id||null,action:'log'},'已保存沟通记录',form)
  }
  if(action==='contact-undo'||action==='contact-restore'){
    const undo=action==='contact-undo'
    return save({action:undo?'undo':'restore',id},undo?'已撤销，可从历史恢复':'已恢复记录')
  }
}
