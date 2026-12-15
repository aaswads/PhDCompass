import {$,h,btn,select,score,toast} from './core.js'
import {sourceText} from './fields.js'

export const stages=['待核实','未申请','准备申请','已申请','等待回复','面试中','已录取','已收到拒信','放弃申请']
export const tracks={open:'申请路线',lead:'导师线索',paused:'暂缓跟进'}
const kinds=['申请','导师','奖学金','推荐信','其他']
const zones=['UTC','UTC+08:00',...(Intl.supportedValuesOf?.('timeZone')||[])]

export function priorityHint(j){
  if(j.effective_track==='lead')return '先核实名额'
  if(j.effective_track==='paused')return '暂缓跟进'
  if(j.eligible===0)return '条件不满足'
  if(j.days<0)return '节点已过'
  if(j.priority!=null)return '优先级 '+score(j.priority)
  return ''
}

let serial=0
function nodeRow(node={}){
  return `<div class="milestone-row">
    ${select('node-kind-'+(++serial),kinds,node.kind,'aria-label="节点类型"')}
    <input class="node-date" aria-label="节点日期" maxlength="10" placeholder="YYYY-MM-DD" value="${h(node.date)}">
    <input class="node-time" aria-label="当地时刻" maxlength="5" pattern="([01][0-9]|2[0-3]):[0-5][0-9]" title="当地时刻，24 小时制 HH:MM" placeholder="HH:MM" value="${h(node.time)}">
    <input class="node-zone" aria-label="节点时区" maxlength="64" list="node-zones" placeholder="时区" value="${h(node.timezone)}">
    <textarea class="node-note" aria-label="节点备注" rows="1" maxlength="1000" placeholder="备注">${h(node.note)}</textarea>
    ${btn('node-remove','','x','ghost square','aria-label="移除此节点"')}
    </div>`
}
function nodeControls(nodes,manual){
  // Do not turn a tentative, inferred date into a manual one on the next edit.
  const visible=manual?nodes:nodes.map(n=>({...n,note:sourceText(n.note)}))
    .filter((n,i)=>n.note||(!nodes[i].note&&n.date))
  return `<div id="node-list">${visible.map(nodeRow).join('')}</div>
    <div class="spread">
      ${btn('node-add','添加节点','plus')}
      ${btn('node-auto','恢复自动识别','restore','ghost',manual?'':'disabled')}
    </div>`
}
export function planFields(j,compact){
  const options=[['auto','自动 · '+tracks[j.suggested_track||'open']],...Object.entries(tracks)]
  const manual=j.milestones!=null
  const choices=stages.includes(j.application)?stages:[j.application,...stages]
  const hint=priorityHint(j)
  const original=sourceText(j.deadline_text)
  return `<div class="editor-grid">
      <label>申请状态${select('stage',choices.map(v=>[v,sourceText(v)]),j.application)}</label>
      <label>跟进方式${select('track',options,j.track||'auto')}</label>
      <label>申请条件${select('eligible',[['',''],['1','满足'],['0','不满足']],j.eligible??'')}</label>
      <label>个人兴趣 / 10<input id="interest" type="number" min="0" max="10" step="0.1" value="${h(j.interest)}"></label>
    </div>
    <div class="small muted">${hint?h(hint)+' · ':''}保存后重新计算优先级。跟进方式可手动调整，申请前请核对名额和资助。</div>
    <label>申请计划<textarea maxlength="20000" rows="2" id="plan" placeholder="下一步，例如核对报名要求、联系导师或准备材料">${h(j.plan)}</textarea></label>
    <details id="node-editor" ${compact?'open':''} data-mode="${manual?'manual':'auto'}">
      <summary>日期节点 · <span id="node-source">${manual?'手动设置':'自动识别'}</span></summary>
      <p class="small muted">${original?'原表　'+h(original)+'。':''}当地时刻和时区可一起留空。填入 HH:MM 和时区（如 Europe/London 或 UTC+08:00）后按北京时间倒计时。仅填 MM-DD 时只提醒核对日期，日期留空时请写备注。</p>
      <datalist id="node-zones">${zones.map(zone=>`<option value="${h(zone)}"></option>`).join('')}</datalist>
      <div id="node-controls">${nodeControls(j.deadline_nodes||[],manual)}</div>
    </details>`
}

function markNodes(mode){
  $('#node-editor').dataset.mode=mode
  $('#job-edit').dataset.dirty='yes'
  $('#node-source').textContent=mode==='manual'?'手动设置':'自动识别'
  $('[data-act=node-auto]').disabled=mode==='auto'
}
export function watchNodes(j){
  const editor=$('#node-editor')
  editor.oninput=editor.onchange=event=>{
    const row=event.target.closest('.milestone-row')
    if(!row)return
    const date=row.querySelector('.node-date'),time=row.querySelector('.node-time'),zone=row.querySelector('.node-zone')
    const hasTime=time.value.trim(),hasZone=zone.value.trim()
    date.setCustomValidity((hasTime||hasZone)&&!date.value.trim()?'请填写此时刻对应的日期':'')
    time.setCustomValidity(hasZone&&!hasTime?'请填写当地时刻或清空时区':'')
    zone.setCustomValidity(hasTime&&!hasZone?'请填写时区或清空当地时刻':'')
    markNodes('manual')
  }
  editor.onclick=event=>{
    const el=event.target.closest('button')
    if(!el)return
    const list=$('#node-list')
    if(el.dataset.act==='node-auto'){
      if(!confirm('保存后将根据复核结果和原始资料重新识别，替换此处的手动节点。继续吗？'))return
      $('#node-controls').innerHTML=nodeControls(j.inferred_nodes||j.deadline_nodes||[],false)
      markNodes('auto')
      return
    }
    if(el.dataset.act==='node-add'){
      if(list.children.length>=50)return toast('每个岗位最多 50 个节点')
      list.insertAdjacentHTML('beforeend',nodeRow())
      list.lastElementChild.querySelector('input').focus()
    }else if(el.dataset.act==='node-remove')el.closest('.milestone-row').remove()
    else return
    markNodes('manual')
  }
}

export function readPlan(){
  const milestones=$('#node-editor').dataset.mode==='auto'?null:
    Array.from(document.querySelectorAll('.milestone-row'),row=>({
      date:row.querySelector('.node-date').value.trim(),kind:row.querySelector('select').value,
      note:row.querySelector('.node-note').value.trim(),time:row.querySelector('.node-time').value.trim(),
      timezone:row.querySelector('.node-zone').value.trim()
    }))
  return {interest:$('#interest').value===''?null:+$('#interest').value,eligible:$('#eligible').value===''?null:+$('#eligible').value,
    application:$('#stage').value,track:$('#track').value,plan:$('#plan').value,milestones}
}
