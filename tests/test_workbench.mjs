import test from 'node:test'
import assert from 'node:assert/strict'
import {pages,areas,areaFor,navigation} from '../frontend/js/navigation.js'
import {S,workLinks} from '../frontend/js/core.js'
import {calendarItems,ics,calendarPage} from '../frontend/js/calendar.js'
import {personalReminders} from '../frontend/js/guidance.js'

test('六个主入口覆盖全部标签，深链接有唯一的当前导航',()=>{
  assert.equal(areas.length,6)
  assert.deepEqual(areas.flatMap(a=>a.tabs).sort(),Object.keys(pages).sort())
  for(const page of Object.keys(pages)){
    const view=navigation(page,{decision:22,discovery:0,shortlist:32},false)
    assert.equal(view.sidebar.match(/class="nav-item/g).length,6)
    assert.equal(view.sidebar.match(/aria-current="location"/g).length,1)
    assert.ok(view.sidebar.includes('href="#compare"'))
    assert.doesNotMatch(view.toolbar,/area-tabs/)
    assert.match(view.toolbar,/data-act="search"/)
    if(page==='home'){assert.equal(view.tabs,'');continue}
    assert.equal(view.tabs.match(/aria-current="page"/g).length,1)
    for(const key of areaFor(page).tabs)assert.ok(view.tabs.includes('href="#'+key+'"'))
  }
  assert.ok(navigation('home',{discovery:4},false).sidebar.includes('href="#discovery"'))
})

const job={id:9,state:'shortlist',application:'未申请',school:'Example University',title:'Test',
  calendar_nodes:[{kind:'申请',day:'2098-01-01',time:'01:30',local:'2097-12-31 12:30',timezone:'EST'},
                  {kind:'导师',day:'01-15'},{kind:'奖学金',day:'2098-02-01'}],
  contact_summary:{next_on:'2098-01-01'},materials_summary:{total:3,done:2},
  guide:{resume_on:'2098-01-10'},reminders:[
    {day:'2098-01-02',id:2,title:'A;B,C '+('中文'.repeat(32)),done:false},
    {day:'2098-01-09',id:3,title:'Done',done:true},
    {day:'2097-12-29',id:4,title:'Past',done:false}]}

test('日历可汇总及筛除不应出现的岗位与节点，缺年提醒不进入导出',async()=>{
  S.today='2098-01-01'
  S.jobs=[job,{...job,id:10,state:'archived'},{...job,id:11,duplicate_of:9},{...job,id:12,application:'放弃申请'}]
  const scheduled=calendarItems(S.jobs)
  assert.equal(scheduled.length,8)
  const data=ics(scheduled)
  assert.equal(data.match(/BEGIN:VEVENT/g).length,5)
  assert.match(data,/DTSTART:20971231T173000Z/)
  assert.match(data,/DTSTART;VALUE=DATE:20980201/)
  assert.ok(data.includes('A\\;B\\,C'))
  assert.doesNotMatch(data,/01-15|Done|Past/)
  assert.ok(data.split('\r\n').every(line=>Buffer.byteLength(line)<=75))
  assert.match(await calendarPage(),/核对月日 1/)
})

test('今日跟进与材料快捷操作指向同一个岗位，提醒内容被转义',()=>{
  S.today='2098-01-01'
  const j={...job,reminders:[{day:S.today,id:6,title:'<script>'}]}
  S.jobs=[j,{...job,id:3,state:'archived'}]
  const panel=personalReminders()
  assert.match(panel,/&lt;script&gt;/)
  assert.match(panel,/data-reminder="6"/)
  assert.match(panel,/跟进导师联系/)
  assert.doesNotMatch(panel,/<script>|#3 /)
  const links=workLinks(j)
  assert.match(links,/材料清单 2\/3/)
  assert.equal(links.match(/data-id="9"/g).length,3)
  assert.doesNotMatch(workLinks({...j,state:'archived'}),/cal-open/)
})
