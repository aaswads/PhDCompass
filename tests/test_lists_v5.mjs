import test from 'node:test'
import assert from 'node:assert/strict'
import {S} from '../frontend/js/core.js'
import {institution} from '../frontend/js/institution.js'
import {decisionPage,decisionIds,listDate,listIdentity} from '../frontend/js/decision.js'
import {rankDetails} from '../frontend/js/jobDrawer.js'
import {library,libraryIds,resetFilters} from '../frontend/js/library.js'

test('校名分开显示已有中英文别名，保留校区、缩写和缺失值',()=>{
  for(const school of ['第一大学 First University','第一大学（First University）','First University (第一大学)']){
    assert.deepEqual(institution({school}),{name:'First University',alias:'第一大学'})
  }
  for(const school of ['第一大学（广州）','First University (FU)','École technique','']){
    assert.deepEqual(institution({school}),{name:school,alias:''})
  }
  assert.deepEqual(institution({}),{name:'',alias:''})
  const html=listIdentity({school:'<script>',title:'AI <b>',advisor:'X & Y'},'')
  assert.doesNotMatch(html,/<script>|AI <b>|X & Y/)
  assert.match(html,/&lt;script&gt;/)
})

test('排序详情在盲选中隐藏 AI 和推荐分，零值与个人评分可见',()=>{
  const job={score:8.3,interest:0,comparisons:0,elo:1500,interest_estimate:0}
  const score=rankDetails(job,{score:75,rank:2},false)
  assert.match(score,/8.3 \/ 10/)
  assert.match(score,/75 \/ 100/)
  const blind=rankDetails(job,{score:75,rank:2},true)
  assert.doesNotMatch(blind,/AI 匹配|推荐分|8\.3|1500/)
  assert.match(blind,/个人兴趣<\/dt><dd>0 \/ 10/)
  assert.match(blind,/比较倾向<\/dt><dd>0 \/ 100/)
  assert.equal(rankDetails({},null,false),'')
})

test('列表节点按北京跨年显示，缺年份的月日不会沿用完整节点的时间',()=>{
  S.today='2026-12-30'
  const job={due:'2026-12-31',days:2,due_kind:'申请',
    deadline_clock:{local:'2026-12-31 23:30',timezone:'EST',beijing:'2027-01-01 12:30',remaining_hours:42}}
  assert.match(listDate(job),/>2027-01-01 12:30.*北京时间/)
  const review=listDate({...job,review_md:'12-31',review_days:1})
  assert.match(review,/12 月 31 日.*仅月日/)
  assert.doesNotMatch(review,/12:30|2027|北京时间/)
})

test('详情切换顺序与申请决策和筛选后的岗位库一致',t=>{
  const jobs=[1,2,3].map(id=>({id,school:'University '+id,title:'Example',country:id===2?'DE':'FR',
    guide:{rank:4-id,active:true,step:'Check'},tags:[],application:'未申请',state:'shortlist',score:9.4}))
  Object.assign(S,{jobs,tags:[],page:'decision',settings:{blind:true}})
  const choices=decisionPage()
  assert.deepEqual(decisionIds(),[3,2,1])
  assert.ok(choices.indexOf('University 3')<choices.indexOf('University 1'))
  S.page='shortlist'
  globalThis.localStorage={getItem:()=>null}
  t.after(()=>{delete globalThis.localStorage})
  resetFilters({country:'FR'})
  const list=library()
  assert.deepEqual(libraryIds(),[3,1])
  assert.match(list,/data-act="lib-clear"/)
  assert.doesNotMatch(list,/University 2|9\.4|AI 匹配/)
  assert.ok(list.indexOf('University 3')<list.indexOf('University 1'))
})
