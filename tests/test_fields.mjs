import {test} from 'node:test'
import assert from 'node:assert/strict'
import {sourceText,sourceView} from '../frontend/js/fields.js'
import {S,score,ai,joined,deadline,jobSummary} from '../frontend/js/core.js'
import {planFields,priorityHint} from '../frontend/js/planning.js'
import {decisionPage} from '../frontend/js/decision.js'

test('隐藏占位内容及整条未证实的断言',()=>{
  for (const value of [null,'待核实','待审核','待确认','待复核','待岗位或招生公告','待发布具体博士招聘',
    '国际全奖待确认','全奖（待审核）','个人及暑期待确认','日期待公布','待核（线索为 2026-12-31）',
    '官网未列','联合授位待校方确认','TBC','unknown','未提供','资助未说明','尚未确认']) {
    assert.equal(sourceText(value),'',value)
  }
})

test('保留已知事实、金额、研究主题和流程状态',()=>{
  for (const value of [0,'待遇对标工业界水平','等待回复','待选岗位','等待审核结果','怎样看待 AI 增强决策',
    '研究不确定性下的任务分配。','按年支付 £21,805。\n无需学费。','国际生不保证全额资助']) {
    assert.equal(sourceText(value),value)
  }
  assert.equal(sourceText('3 年研究奖助＋学费减免\n生活津贴金额待核'),'3 年研究奖助＋学费减免')
  assert.equal(sourceText('2027-06-01 院系秋季外限\n课题组截止待核'),'2027-06-01 院系秋季外限')
  assert.equal(sourceText('滚动受理，招满时间待确认'),'滚动受理')
  assert.equal(sourceText('Alice（项目负责人，具体导师待配）'),'Alice（项目负责人）')
  assert.equal(sourceText('金额待定，需英语 C1；德语待核'),'需英语 C1')
  assert.equal(sourceText('获奖可免学费。若读满 4 年，最后一年资助待核。'),'获奖可免学费。')
  assert.equal(sourceText('博士岗位 · 资助未说明 · 官方公告\n院系与授位　公告未说明\n申请途径　在线提交'),'博士岗位 · 官方公告\n申请途径　在线提交')
})

test('卡片和表格无空图标或孤立分隔符，零值和不满足条件仍可见',()=>{
  S.settings={blind:false}
  const source={id:1,tags:[],funding:'待确认',qs:'待核',country:'未知',advisor:'待审核',title:'<HCI>'}
  const j=sourceView(source)
  assert.equal(source.funding,'待确认')
  assert.doesNotMatch(jobSummary(j),/待审核|待确认|未知|待核|#wallet|#users|#calendar-event|· QS/)
  assert.match(jobSummary(j),/&lt;HCI&gt;/)
  assert.equal(ai(j),'')
  assert.match(ai({...j,score:0}),/AI 0/)
  assert.equal(score(0),0)
  assert.equal(score(null),'')
  assert.equal(joined('',0,undefined,'<a>'),'0 · &lt;a&gt;')
  assert.equal(deadline(j),'')
  assert.match(deadline({...j,eligible:0}),/条件不满足/)
  assert.match(deadline({days:0,due:'2027-01-03'}),/今天截止/)
  assert.match(deadline({review_days:1,review_md:'01-03'}),/amber.*01-03/)
})

test('编辑器保留真实状态值、人工计划与节点，隐藏推断的占位日期',()=>{
  const j=sourceView({application:'待核实',eligible:null,plan:'材料待审核',deadline_text:'待核（线索为 2026-12-31）',
    deadline_nodes:[{kind:'申请',date:'2026-12-31',note:'待核（线索为 2026-12-31）'}]})
  const form=planFields(j)
  assert.equal(priorityHint(j),'')
  assert.match(form,/<option value="待核实" selected><\/option>/)
  assert.match(form,/<select id="eligible"[^>]*><option value="" selected><\/option>/)
  assert.match(form,/材料待审核/)
  assert.doesNotMatch(form,/2026-12-31|待评估|待补|未评分|>待核实</)
  const nodes=[{kind:'导师',date:'',note:'手写待确认'}]
  assert.match(planFields({...j,milestones:nodes,deadline_nodes:nodes}),/手写待确认/)
})

test('决策页日期和分数缺失时保留空单元格',()=>{
  S.jobs=[{id:1,state:'shortlist',application:'未申请',effective_track:'open',comparison:{rated:0}}]
  const html=decisionPage()
  assert.doesNotMatch(html,/待核|待补|待确认|待评估|暂无明确日期|未比较|建议 · <|—/)
  assert.match(html,/日期不完整/)
})
