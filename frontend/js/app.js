import {S,$,btn,api,render,findJob,configure,toast,closeModal,modal,empty} from './core.js'
import {pages,chrome,dashboard} from './dashboard.js'
import {library,resetFilters,libraryAction,libraryEvents,detail,searchDialog,selection,dirty,saveEdit} from './library.js'
import {discovery,bindCard,decide,forgetCard,setScope,showBatch} from './discovery.js'
import {tagsPage,comparePage,compareAction,leaveComparison} from './compare.js'
import {insightsPage,settingsPage,prefsAction} from './insights.js'
import {dataPage,dataAction} from './data.js'
import {decisionPage,decisionAction,decisionEvents} from './decision.js'
import {poolPage,poolAction,poolEvents,leavePool} from './pool.js'

const routes={home:dashboard,pool:poolPage,decision:decisionPage,discovery,compare:comparePage,insights:insightsPage,data:dataPage,tags:tagsPage,settings:settingsPage}
let busy=false,revision=0, region=null
function current(){
  const key=location.hash.slice(1)
  return Object.hasOwn(pages,key)?key:'home'
}
S.draw=async()=>{
  const ticket=++revision
  chrome()
  const content=await (routes[S.page]||library)()
  if(ticket!==revision)return
  $('#view').innerHTML=content
  if(S.page==='discovery')await bindCard(run)
  else forgetCard()
}
async function navigate(){
  if(dirty()&&!confirm('放弃尚未保存的岗位修改并离开？')){
    history.replaceState(null,'','#'+S.page)
    return
  }
  if(S.page==='compare')leaveComparison()
  if(S.page==='pool')leavePool()
  closeModal()
  document.body.classList.remove('menu-open')
  S.page=current()
  resetFilters(region?{country:region}:{})
  region=null
  scrollTo(0,0)
  // A background search can add jobs while another page is open. Sync on
  // navigation only so that an in-progress review is never interrupted.
  if (S.poolActive && S.page!=='pool') {
    const ticket=++revision
    const state=await api('/api/state')
    if (ticket!==revision) return
    Object.assign(S,state)
    S.profile=null
  }
  await render()
}
async function dispatch(action,el){
  const id=Number(el.dataset.id)
  if(dirty()&&['heart','keep','reject','restore'].includes(action)){
    if(!confirm('是否先保存已修改的岗位信息，再继续本次操作？')||!await saveEdit())return
  }
  if(action.startsWith('data-'))return dataAction(action,el)
  if(action==='pool-discover')return showBatch(el.dataset.batch)
  if(action.startsWith('pool-'))return poolAction(action,el)
  if(action==='dec-plan')return detail(id,true)
  if(action.startsWith('dec-'))return decisionAction(action,el)
  if(action.startsWith('cmp-'))return compareAction(action,el)
  if(action.startsWith('prefs-'))return prefsAction(action,el)
  switch(action){
    case 'go':location.hash=el.dataset.page;return
    case 'menu':document.body.classList.toggle(matchMedia('(max-width: 960px)').matches?'menu-open':'collapsed');return
    case 'close':if(!dirty()||confirm('放弃尚未保存的岗位修改？'))closeModal();return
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
    case 'detail':return detail(id)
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
  if(dirty()&&!confirm('放弃尚未保存的岗位修改？'))e.preventDefault()
})
window.addEventListener('beforeunload',e=>{
  if(dirty()){e.preventDefault();e.returnValue=true}
})
document.addEventListener('change',e=>{if(e.target.matches('[data-scope]'))run('scope',e.target)})
document.addEventListener('keydown',e=>{
  if(e.key==='Escape')document.body.classList.remove('menu-open')
  if($('#dialog').open||e.repeat)return
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();return run('search',{})}
  if(S.page!=='discovery'||e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input,select,textarea,button,a,summary'))return
  const action={ArrowLeft:'reject',ArrowRight:'keep',h:'heart',H:'heart',' ':'skip',z:'undo',Z:'undo',Enter:'detail'}[e.key]
  if(action&&(S.showCard||action==='undo')){e.preventDefault();run(action,{dataset:{id:S.showCard}})}
})
window.addEventListener('hashchange',()=>navigate().catch(error))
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
