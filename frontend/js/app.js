import {S,$,btn,api,render,findJob,configure,toast,closeModal,modal,empty} from './core.js'
import {pages,chrome,dashboard} from './dashboard.js'
import {library,resetFilters,libraryAction,libraryEvents,detail,searchDialog,selection,dirty,saveEdit} from './library.js'
import {discovery,bindCard,decide,forgetCard,setScope,showBatch} from './discovery.js'
import {tagsPage,comparePage,compareAction,leaveComparison} from './compare.js'
import {insightsPage,settingsPage,prefsAction} from './insights.js'
import {dataPage,dataAction} from './data.js'
import {decisionPage,decisionAction,decisionEvents} from './decision.js'
import {poolPage,poolAction,poolEvents,leavePool} from './pool.js'
import {guideAction,resumeTask} from './guidance.js'
import {recheckPage,recheckAction,leaveRecheck} from './recheck.js'
import {duplicatesPage,duplicatesAction} from './duplicates.js'
import {libraryTabs} from './navigation.js'
import {showSection} from './jobDrawer.js'
import {materialsPage,materialsAction,leaveMaterials} from './materials.js'
import {contactsPage,contactsAction,leaveContacts} from './contacts.js'
import {calendarPage,calendarAction,leaveCalendar,calendarForWorkJob} from './calendar.js'

const routes={
  home:dashboard,pool:poolPage,decision:decisionPage,discovery,compare:comparePage,
  insights:insightsPage,data:dataPage,tags:tagsPage,settings:settingsPage,
  recheck:recheckPage,duplicates:duplicatesPage,materials:materialsPage,contacts:contactsPage,calendar:calendarPage
}
const withQueue=()=>['home','decision','applied','materials','contacts','calendar',...libraryTabs].includes(S.page)
const unsavedDialog=()=>dirty()||Boolean($('#dialog[open] [data-work-dirty="yes"]'))
const unsavedWork=()=>unsavedDialog()||Boolean($('#view [data-work-dirty="yes"]'))
const canClose=()=>!unsavedDialog()||confirm('放弃尚未保存的修改？')
let busy=false,revision=0, region=null, checkOnNavigate=false
function current(){
  const key=location.hash.slice(1)
  return Object.hasOwn(pages,key)?key:'home'
}
S.draw=async()=>{
  const ticket=++revision
  if(S.guidanceDirty&&withQueue()){
    const data=await api('/api/state')
    if(ticket!==revision)return
    Object.assign(S,data,{guidanceDirty:false})
  }
  const content=await (routes[S.page]||library)()
  if(ticket!==revision)return
  const tabs=chrome()
  $('#view').dataset.page=S.page
  $('#view').innerHTML=content
  if(tabs)$('#view .heading')?.insertAdjacentHTML('afterend',tabs)
  if(S.page==='discovery')await bindCard(run)
  else forgetCard()
}
async function navigate(){
  if(unsavedWork()&&!confirm('放弃尚未保存的修改并离开？')){
    history.replaceState(null,'','#'+S.page)
    return
  }
  if(S.page==='compare')leaveComparison()
  if(S.page==='pool')leavePool()
  if(S.page==='recheck')leaveRecheck()
  if(S.page==='materials')leaveMaterials()
  if(S.page==='contacts')leaveContacts()
  if(S.page==='calendar')leaveCalendar()
  closeModal()
  document.body.classList.remove('menu-open')
  const previous=S.page
  S.page=current()
  if(S.page==='calendar'&&['contacts','materials'].includes(previous))calendarForWorkJob()
  resetFilters(region?{country:region}:{},libraryTabs.includes(previous)&&libraryTabs.includes(S.page))
  region=null
  scrollTo(0,0)
  // A background search can add jobs while another page is open. Sync on
  // navigation only so that an in-progress review is never interrupted.
  if ((S.poolActive || S.recheckActive || checkOnNavigate) && S.page!=='pool') {
    const ticket=++revision
    const state=await api('/api/state')
    if (ticket!==revision) return
    Object.assign(S,state,{guidanceDirty:false})
    S.profile=null
    checkOnNavigate=false
  }
  await render()
}
async function dispatch(action,el){
  const id=Number(el.dataset.id)
  if($('#view [data-work-dirty="yes"]')&&['search','detail','guide-start','heart','keep','reject','restore','save-job'].includes(action)){
    return toast('请先保存或取消当前页面的修改')
  }
  if(dirty()&&['heart','keep','reject','restore','recheck-open','guide-start','mat-open','contact-open','cal-open','detail'].includes(action)){
    if(!confirm('是否先保存已修改的岗位信息，再继续本次操作？')||!await saveEdit())return
    await render()
  }
  if(action.startsWith('mat-'))return materialsAction(action,el)
  if(action.startsWith('contact-'))return contactsAction(action,el)
  if(action.startsWith('cal-'))return calendarAction(action,el)
  if(action.startsWith('data-'))return dataAction(action,el)
  if(action.startsWith('guide-'))return guideAction(action,el)
  if(action.startsWith('recheck-'))return recheckAction(action,el)
  if(action.startsWith('dup-'))return duplicatesAction(action,el)
  if(action==='pool-discover')return showBatch(el.dataset.batch)
  if(action.startsWith('pool-'))return poolAction(action,el)
  if(['detail','dec-plan'].includes(action)&&el.closest('.task-dialog')&&findJob(id)?.guide?.started){
    await detail(id,action==='dec-plan')
    if($('#dialog[open] #job-edit'))$('#job-edit').dataset.task='yes'
    return
  }
  if(action==='save-job'&&$('#job-edit')?.dataset.task){
    if(await saveEdit())await resumeTask(id)
    return
  }
  if(action==='dec-plan')return detail(id,true)
  if(action.startsWith('dec-'))return decisionAction(action,el)
  if(action.startsWith('cmp-'))return compareAction(action,el)
  if(action.startsWith('prefs-'))return prefsAction(action,el)
  switch(action){
    case 'go':location.hash=el.dataset.page;return
    case 'menu':
      if(matchMedia('(max-width:960px)').matches){
        const open=document.body.classList.toggle('menu-open')
        $(open?'#sidebar .nav-item.active':'#toolbar [data-act=menu]')?.focus()
      }else document.body.classList.toggle('collapsed')
      return
    case 'close':if(canClose())closeModal();return
    case 'search':searchDialog();return
    case 'theme': {
      await configure({theme:S.settings.theme==='dark'?'light':'dark'})
      chrome()
      const currentTheme=$('#pf-form input[name=theme][value="'+S.settings.theme+'"]')
      if(currentTheme)currentTheme.checked=true
      return
    }
    case 'region':
      region=el.dataset.country;location.hash='all';return
    case 'scope-clear':return setScope()
    case 'scope':return setScope(el)
    case 'detail':return detail(id,false,el)
    case 'detail-section':return showSection(el.dataset.section)
    case 'heart':return decide(findJob(id).favorite?'unfavorite':'favorite',[id])
    case 'restore-many':return decide('restore',selection())
    case 'archive':return decide('reject',selection())
    case 'undo':return decide('undo',[])
    case 'skip':case 'keep':case 'reject':case 'reject-no-reason':case 'reject-done':case 'restore':
      return decide(action,[id])
    case 'round':
      modal('开始新一轮',`<div class="stack"><p>本轮跳过的岗位会再次出现，成对比较重新分组。已有待选、心动、归档和评分都会保留。</p>
        <div class="row">${btn('close','取消')}${btn('confirm-round','开始第 '+(S.settings.round_id+1)+' 轮','rotate-clockwise','primary',el.dataset.page==='compare'?'data-page="compare"':'')}</div></div>`)
      return
    case 'confirm-round':
      await configure({round_id:S.settings.round_id+1})
      closeModal();S.focus=null;forgetCard()
      Object.assign(S,await api('/api/state'))
      if(S.page===(el.dataset.page||'discovery'))await render()
      else location.hash=el.dataset.page||'discovery'
      return
    case 'reload':return boot()
    default:return libraryAction(action,el)
  }
}
function error(err){
  const msg=err.message||'操作失败'
  if($('#dialog').open){
    const spot=$('#modal-error')||document.createElement('p')
    spot.id='modal-error';spot.className='red';spot.textContent=msg
    $('.dialog-head').after(spot)
    spot.scrollIntoView({block:'center'})
  }
  toast(msg)
  console.error(err)
}
async function run(action,el){
  if(busy||!S.settings&&action!=='reload')return
  busy=true
  try{await dispatch(action,el)}catch(err){error(err)}finally{busy=false}
}
document.addEventListener('click',e=>{
  if(e.target.closest('#sidebar a'))document.body.classList.remove('menu-open')
  if(e.target.closest('input,select,textarea,label,a,summary'))return
  const el=e.target.closest('[data-act]')
  if(el)run(el.dataset.act,el)
})
$('#dialog').addEventListener('cancel',e=>{
  if(!canClose())e.preventDefault()
})
window.addEventListener('beforeunload',e=>{
  if(unsavedWork()){e.preventDefault();e.returnValue=true}
})
document.addEventListener('change',e=>{if(e.target.matches('[data-scope]'))run('scope',e.target)})
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&document.body.classList.contains('menu-open')){
    document.body.classList.remove('menu-open')
    $('#toolbar [data-act=menu]')?.focus()
  }
  if($('#dialog').open||e.repeat)return
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){
    e.preventDefault()
    const trigger=$('#toolbar [data-act=search]')
    if(trigger)return run('search',trigger)
    return
  }
  if(S.page!=='discovery'||e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input,select,textarea,button,a,summary'))return
  const action={ArrowLeft:'reject',ArrowRight:'keep',h:'heart',H:'heart',' ':'skip',z:'undo',Z:'undo',Enter:'detail'}[e.key]
  if(action&&(S.showCard||action==='undo')){
    const trigger=$('#view [data-act="'+action+'"]:not(:disabled)')
    if(trigger){e.preventDefault();run(action,trigger)}
  }
})
window.addEventListener('hashchange',()=>navigate().catch(error))
// Codex may have started or finished a search while this window was inactive.
// Leave the current card and unsaved edits alone until the next navigation.
window.addEventListener('focus',()=>{if(S.page!=='pool')checkOnNavigate=true})
// Re-evaluate time-sensitive tasks while idle. Don't replace forms or an open dialog.
setInterval(()=>{
  if(document.hidden||busy||$('#dialog').open)return
  if(S.page==='home'&&!$('#view details[open]')){
    S.guidanceDirty=true
    render().catch(error)
  }else if(!withQueue())S.guidanceDirty=true
},60000)
window.addEventListener('unhandledrejection',e=>error(e.reason))
libraryEvents()
decisionEvents()
poolEvents()
async function boot(){
  try{
    Object.assign(S,await api('/api/state'))
    await navigate()
  }catch(err){
    $('#view').innerHTML=empty('无法打开工作台',err.message,btn('reload','重试','rotate-clockwise'))
    error(err)
  }
}
boot()
