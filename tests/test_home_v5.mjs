import test from 'node:test'
import assert from 'node:assert/strict'
import {S} from '../frontend/js/core.js'
import {dashboard} from '../frontend/js/dashboard.js'
import {weekDates,weekPanel} from '../frontend/js/homeWeek.js'

const sample=id=>({id,state:'shortlist',application:'未申请',school:'学校 Example '+id,title:'PhD & <lab>',score:8.9,
  guide:{rank:id,active:true,group:'立即处理',step:'Read <requirements>',reason:'申请节点在今天'},
  due:'2026-12-31',days:0,due_kind:'申请',calendar_nodes:[{day:'2026-12-31',kind:'申请'}]})
function setup(jobs){
  Object.assign(S,{today:'2026-12-31',jobs,batches:[],progress:{decided:0,pairs:[]},settings:{round_id:1,blind:true}})
}

test('周历按服务器日期计算，跨年和闰日的周一至周日连续',()=>{
  const days=['2026-12-28','2026-12-29','2026-12-30','2026-12-31','2027-01-01','2027-01-02','2027-01-03']
  for(const day of days)assert.deepEqual(weekDates(day),days)
  assert.equal(weekDates('2028-03-02')[1],'2028-02-29')
})

test('首页只列首个可行动岗位和随后五项，保留完整队列与盲选',()=>{
  const deferred=sample(1)
  deferred.guide={...deferred.guide,active:false,resume_on:'2027-01-03'}
  setup([sample(9),sample(3),sample(5),sample(4),deferred,sample(2),sample(6),sample(7)])
  const home=dashboard()
  assert.match(home,/2026 年 12 月 31 日 · 星期四/)
  assert.match(home,/data-focus-id="2"/)
  assert.match(home,/Example 2<small>学校<\/small>/)
  assert.match(home,/PhD &amp; &lt;lab&gt;/)
  assert.match(home,/Read &lt;requirements&gt;/)
  const next=home.slice(home.indexOf('class="today-next"'),home.indexOf('class="week-schedule"'))
  assert.match(home,/data-act="guide-start" data-id="2"/)
  assert.deepEqual([...next.matchAll(/data-act="detail" data-id="(\d+)"/g)].map(m=>Number(m[1])),[3,4,5,6,7])
  assert.match(home,/data-act="guide-restore" data-id="1"/)
  assert.match(home,/id="tasks"/)
  assert.match(home,/class="home-stats"/)
  assert.doesNotMatch(home,/AI 匹配|<lab>|<requirements>/)
})

test('周历合并同类日程，按日查看时区换算和所有关联岗位，排除缺年份、结束和已完成项',()=>{
  const timed=sample(1), missing=sample(2), second=sample(3)
  timed.calendar_nodes=[{kind:'申请',day:'2027-01-01',time:'10:00',local:'2026-12-31 21:00',timezone:'EST'}]
  timed.contact_summary={next_on:'2027-01-02'}
  timed.reminders=[{id:1,title:'<材料>',day:'2027-01-02'},{id:2,done:true,title:'DONE',day:'2027-01-03'}]
  timed.guide.resume_on='2027-01-03'
  missing.calendar_nodes=[{day:'12-31',kind:'奖学金'}]
  second.calendar_nodes=[{day:'2027-01-01',kind:'申请'}]
  setup([timed,missing,second,{...sample(4),application:'已录取'},{...sample(5),state:'archived'}])
  const week=weekPanel()
  assert.match(week,/12 月 28 至 1 月 3 日/)
  assert.equal(week.match(/aria-current="date"/g).length,1)
  assert.match(week,/2026-12-31 星期四，0 项/)
  assert.match(week,/2 项申请截止/)
  assert.match(week,/2 项日程/)
  assert.match(week,/恢复申请任务/)
  assert.doesNotMatch(week,/DONE|奖学金|Example [245]/)
  const day=weekPanel('2027-01-01')
  assert.match(day,/北京时间/)
  assert.match(day,/10:00/)
  assert.match(day,/data-act="cal-open" data-day="2027-01-01" data-id="1"/)
  assert.match(day,/data-act="cal-open" data-day="2027-01-01" data-id="3"/)
  assert.doesNotMatch(day,/21:00/)
  assert.match(weekPanel('2027-01-02'),/导师跟进/)
  assert.match(weekPanel('2027-01-02'),/&lt;材料&gt;/)
  assert.match(weekPanel('2026-12-31'),/这天没有日程/)
})

test('没有岗位或没有可用任务时，首页仍给出相应入口',()=>{
  setup([])
  assert.match(dashboard(),/导入工作簿/)
  setup([{...sample(1),state:'pending',guide:null}])
  const pending=dashboard()
  assert.match(pending,/开始筛选/)
  assert.match(pending,/本周日程/)
  assert.doesNotMatch(pending,/data-focus-id/)
})

test('缺少年份只做月日提示，首页不会显示今天截止标记或安排日程',()=>{
  const job={...sample(1),review_days:0,review_md:'12-31',due:null,days:null,
    calendar_nodes:[{day:'12-31',kind:'申请'}],guide:{...sample(1).guide,group:'核对条件'}}
  setup([job])
  const home=dashboard()
  const focus=home.slice(home.indexOf('data-focus-id='),home.indexOf('class="today-grid"'))
  assert.match(focus,/12 月 31 日 · 仅月日/)
  assert.match(focus,/核对年份/)
  assert.doesNotMatch(focus,/今天截止/)
  assert.match(weekPanel(),/本周接下来没有日程/)
})
