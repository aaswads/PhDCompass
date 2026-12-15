import {icon,btn} from './core.js'

// Every existing hash is a tab, so bookmarks and the browser back button keep working.
export const pages={
  home:['今日申请','layout-dashboard','今日'],
  decision:['申请决策','circle-check','决策'],materials:['材料清单','folder-open','材料'],
  contacts:['导师联系','users','导师'],calendar:['申请日历','calendar-event','日历'],applied:['已申请','send','已申请'],
  shortlist:['待选岗位','bookmark','待选'],favorites:['心动岗位','heart','心动'],all:['全部岗位','briefcase','全部'],
  due:['近期截止','calendar-event','截止'],archive:['已归档','archive','归档'],
  discovery:['岗位筛选','stack-2','筛选'],compare:['成对比较','scale','比较'],
  pool:['更新候选池','search','新增检索'],recheck:['岗位复核','shield-check','复核'],duplicates:['岗位查重','git-merge','查重'],
  insights:['偏好分析','chart-histogram','偏好'],tags:['标签管理','tags','标签'],
  data:['数据中心','database','数据'],settings:['系统设置','settings','设置']
}

export const areas=[
  {title:'今日申请',icon:'layout-dashboard',tabs:['home']},
  {title:'申请管理',icon:'circle-check',tabs:['decision','materials','contacts','calendar','applied']},
  {title:'岗位库',icon:'briefcase',tabs:['shortlist','favorites','all','due','archive']},
  {title:'筛选与比较',icon:'scale',tabs:['discovery','compare']},
  {title:'检索与复核',icon:'search',tabs:['pool','recheck','duplicates']},
  {title:'分析与设置',icon:'settings',tabs:['insights','tags','data','settings']}
]
export const areaFor=page=>areas.find(a=>a.tabs.includes(page))
export const libraryTabs=areaFor('shortlist').tabs

function sidebarLink(area,current,counts){
  const active=area===current
  const first=area.tabs[0]
  const key=first==='discovery'&&!counts.discovery&&counts.shortlist?'compare':first
  const count=first==='decision'?counts.decision:first==='discovery'?counts.discovery:0
  const suffix=first==='decision'?'个未提交':'个未筛选'
  const tooltip=area.tabs.map(k=>pages[k][0]).join(' · ')
  return `<a href="#${key}" class="nav-item${active?' active':''}" title="${tooltip}" ${active?'aria-current="location"':''}>
    ${icon(area.icon,20)}<span>${area.title}</span>${count?`<small aria-label="${count} ${suffix}" title="${count} ${suffix}">${count}</small>`:''}</a>`
}

function tabs(area,page,counts){
  if(area.tabs.length===1)return ''
  return `<nav class="area-tabs ${area.tabs.length>3?'many-tabs':''}" aria-label="${area.title}">
    ${area.tabs.map(key=>{
      const [label,,short]=pages[key]
      const count=counts[key]
      return `<a href="#${key}" title="${label}" aria-label="${label}" ${key===page?'aria-current="page"':''}>
        <span class="tab-long">${label}</span><span class="tab-short">${short}</span>
        ${count==null?'':`<small>${count}</small>`}</a>`
    }).join('')}</nav>`
}

export function navigation(page,counts,dark){
  const current=areaFor(page)
  const links=areas.map(area=>sidebarLink(area,current,counts))
  const sidebar=`<a class="brand" href="#home">${icon('compass',32)}<b>PhD Compass</b></a>
    <nav aria-label="工作空间">${links.slice(0,-1).join('')}</nav>
    <div class="sidebar-floor">${links.at(-1)}<div class="local"><i></i>本地数据库已连接</div></div>`
  const menu=btn('menu','','layout-sidebar','ghost square','aria-label="切换导航" title="切换导航" aria-controls="sidebar"')
  const [target,label,ic]=page==='pool'?['data','导入岗位','upload']:['pool','更新候选池','rotate-clockwise']
  const toolbar=`<div class="toolbar-inner">
    ${menu}
    <div class="row toolbar-main">
      <button class="search-trigger" data-act="search" aria-label="搜索岗位" aria-keyshortcuts="Control+k Meta+k">
        ${icon('search')}<span>搜索岗位、学校或导师</span><kbd>Ctrl K</kbd>
      </button>
    </div>
    <div class="row toolbar-actions">
      <button class="import-btn" data-act="go" data-page="${target}" title="${label}" aria-label="${label}">${icon(ic)}<span>${label}</span></button>
      <div class="vline"></div>
      ${btn('theme','',dark?'sun':'moon','ghost square','aria-label="切换主题" title="切换主题"')}
    </div>
  </div>`
  return {sidebar,toolbar,tabs:tabs(current,page,counts)}
}
