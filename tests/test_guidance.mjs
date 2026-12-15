import test from 'node:test'
import assert from 'node:assert/strict'
import {S,clockText,deadline,deadlineOrder,dueSoon,isActionable,guideOrder} from '../frontend/js/core.js'
import {dashboard} from '../frontend/js/dashboard.js'
import {decisionPage} from '../frontend/js/decision.js'
import {guideAction} from '../frontend/js/guidance.js'

const sample={id:10,school:'Example',title:'Project',application:'未申请',state:'shortlist',effective_track:'open',
  days:0,due:'2027-01-10',due_kind:'申请',tags:[],comparison:{rated:0},guide:{active:true,group:'立即处理',
    rank:1,reason:'申请节点在今天',step:'核对入口',factors:[],coverage:0,score:null}}
function setup(jobs){
  Object.assign(S,{jobs,settings:{blind:true,round_id:1},today:'2027-01-10',batches:[],progress:{decided:0,pairs:[]}})
}

test('相同队列顺序和首项行动，筛完不再提示继续筛选',()=>{
  const later={...sample,id:9,school:'Other',guide:{...sample.guide,rank:2}}
  setup([later,sample])
  const home=dashboard()
  assert.match(home,/data-focus-id="10"/)
  assert.match(home,/开始今日申请/)
  assert.match(home,/核对入口/)
  assert.doesNotMatch(home,/继续筛选|待核实|待确认|待审核/)
  assert.deepEqual(S.jobs.slice().sort(guideOrder).map(j=>j.id),[10,9])
  const decision=decisionPage()
  assert.ok(decision.indexOf('data-id="10"')<decision.indexOf('data-id="9"'))
})

test('已处理和暂缓岗位保留日期提醒和恢复入口',()=>{
  setup([{...sample,guide:{...sample.guide,active:false,done:true}}])
  const home=dashboard()
  assert.match(home,/今天没有其他行动/)
  assert.match(home,/guide-restore/)
  assert.match(home,/还有 1 个已处理或推迟的节点/)
  assert.doesNotMatch(home,/data-focus-id/)
})

test('今天截止弹窗可直接处理完整日期，不混入只有月日的提醒',async t=>{
  setup([sample,{...sample,id:11,days:null,due:null,review_md:'01-10',review_days:0}])
  const dialog={showModal(){this.open=true}}
  globalThis.document={querySelector:()=>dialog}
  t.after(()=>{delete globalThis.document})
  await guideAction('guide-today',{dataset:{}})
  assert.ok(dialog.open)
  assert.match(dialog.innerHTML,/data-act="guide-start" data-id="10"/)
  assert.doesNotMatch(dialog.innerHTML,/#11/)
})

test('已关闭与副本不会进入自动配对或截止提醒',()=>{
  for(const j of [{...sample,duplicate_of:2},{...sample,recheck:{status:'closed'}}]){
    assert.equal(isActionable(j),false)
    assert.equal(dueSoon(j),false)
  }
})

test('本地时刻、北京时间与过期提示，缺年份时不借用其他节点的时区',()=>{
  const clock={local:'2027-01-10 12:00',timezone:'UTC',beijing:'2027-01-10 20:00',remaining_hours:2.5}
  const job={...sample,deadline_clock:clock}
  assert.match(deadline(job),/12:00 UTC.*北京 2027-01-10 20:00.*2 小时/)
  assert.match(clockText({...job,deadline_clock:{...clock,expired:true}}),/节点已过/)
  assert.ok(deadlineOrder(job,sample)<0)
  assert.equal(clockText({...job,days:1,review_days:0,review_md:'01-09'}),'')
})

test('继续上次时使用个人计划并安全显示来源文本',()=>{
  setup([{...sample,plan:'check <script>',school:'A & B',guide:{...sample.guide,started:true}}])
  const home=dashboard()
  assert.match(home,/继续上次/)
  assert.match(home,/check &lt;script&gt;/)
  assert.match(home,/A &amp; B/)
  assert.doesNotMatch(home,/<script>/)
})
