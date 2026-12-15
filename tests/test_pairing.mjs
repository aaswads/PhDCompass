// Optional offline checks for the browser decision and pairing rules (Node.js 22+).
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {isCandidate,isActionable,dueSoon,deadlineOrder,dateLabel,timing} from '../frontend/js/core.js'

Object.defineProperty(globalThis,'localStorage',{value:{getItem:()=>null},configurable:true})
const {suggestPair}=await import('../frontend/js/compare.js')
const job=(id,extra={})=>({id,elo:1500,comparison:{rated:0},application:'未申请',
  state:'shortlist',effective_track:'open',days:null,...extra})
const pool=[1,2,3,4].map(id=>job(id))

test('候选和自动配对区分申请进度及跟进方式',()=>{
  assert.ok(isActionable(job(1)))
  assert.ok(isActionable(job(1,{application:'准备申请',days:0})))
  for(const extra of [{days:-1},{eligible:0},{effective_track:'paused'},{effective_track:'lead'}]){
    assert.ok(isCandidate(job(1,extra)))
    assert.equal(isActionable(job(1,extra)),false)
  }
  for(const extra of [{state:'archived'},{state:'pending'},{application:'已申请'},{application:'放弃申请'}]){
    assert.equal(isCandidate(job(1,extra)),false)
  }
})

test('只有月日时参与提醒但不显示年份占位，完整日期在同一天优先',()=>{
  const hint=job(1,{review_days:0,review_md:'12-15',due:'2027-01-15',days:31})
  assert.ok(dueSoon(hint))
  assert.equal(dateLabel(hint),'12-15')
  assert.equal(timing(hint),'')
  assert.equal(dueSoon({...hint,effective_track:'paused'}),false)
  assert.equal(dueSoon({...hint,application:'已申请'}),false)
  assert.equal(dueSoon(job(4,{days:14})),true)
  assert.equal(dueSoon(job(5,{days:15})),false)
  assert.deepEqual([hint,job(2,{days:0}),job(3,{days:1})].sort(deadlineOrder).map(j=>j.id),[2,1,3])
})

test('先连接独立组，同轮跳过的组合不重复，外部对手不计入当前组',()=>{
  const known=[[1,2],[3,4],[2,8],[8,3]]
  const result=suggestPair(pool,known,[[1,3],[1,4],[3,2]],6)
  assert.equal(result.groups,2)
  assert.equal(result.edges,2)
  assert.equal(result.tier,0)
  assert.deepEqual(result.ids.sort(),[2,4])
})

test('优先未直接比较的组合，跨轮允许复比，穷尽后停止',()=>{
  const known=[[1,2],[2,3],[1,3],[1,4],[2,4]]
  const result=suggestPair(pool,known,[],2)
  assert.equal(result.tier,1)
  assert.deepEqual(result.ids.sort(),[3,4])
  known.push([3,4])
  assert.equal(suggestPair(pool,known,[],3).tier,2)
  assert.equal(suggestPair(pool,known,known,3).ids,null)
  assert.equal(suggestPair([],known,[],3).ids,null)
})

test('主动补齐六个互相没有比较的心动岗位',()=>{
  const jobs=[1,2,3,4,5,6].map(i=>job(i,{favorite:1}))
  const pairs=[]
  for(let remaining=6;remaining>1;remaining--){
    const next=suggestPair(jobs,pairs,pairs,6)
    assert.equal(next.groups,remaining)
    pairs.push(next.ids)
  }
  assert.equal(suggestPair(jobs,pairs,pairs,6).groups,1)
})
