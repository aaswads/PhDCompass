import {S,$,h,btn,select,score,toast} from './core.js'

export const stages=['待核实','未申请','准备申请','已申请','等待回复','面试中','已录取','已收到拒信','放弃申请']
export const tracks={open:'申请路线',lead:'导师线索',paused:'暂缓跟进'}
const kinds=['申请','导师','奖学金','推荐信','其他']

export function priorityHint(j){
  if(j.effective_track==='lead')return '先核实名额'
  if(j.effective_track==='paused')return '暂缓跟进'
  if(j.eligible===0)return '条件不满足'
  if(j.days<0)return '节点已过'
  if(j.priority!=null)return '优先级 '+score(j.priority)
  const missing=['兴趣分',S.settings.blind?'匹配数据':'匹配度','完整日期']
    .filter((_,i)=>S.settings.priority[i]>0&&[j.interest,j.score,j.days][i]==null)
  return missing.length?'待补'+missing.join('、'):'待评估'
}

let serial=0
function nodeRow(node={}){
  return `<div class="milestone-row">
    ${select('node-kind-'+(++serial),kinds,node.kind,'aria-label="节点类型"')}
    <input class="node-date" aria-label="节点日期" maxlength="10" placeholder="YYYY-MM-DD" value="${h(node.date)}">
    <input class="node-note" aria-label="节点备注" maxlength="1000" placeholder="备注、时区或待核事项" value="${h(node.note)}">
    ${btn('node-remove','','x','ghost square','aria-label="移除此节点"')}
    </div>`
}
function nodeControls(nodes,manual){
  return `<div id="node-list">${nodes.map(nodeRow).join('')}</div>
    <div class="spread">
      ${btn('node-add','添加节点','plus')}
      ${btn('node-auto','恢复自动识别','restore','ghost',manual?'':'disabled')}
    </div>`
}
export function planFields(j,compact){
  const options=[['auto','自动 · '+tracks[j.suggested_track||'open']],...Object.entries(tracks)]
  const manual=j.milestones!=null
  return `<div class="editor-grid">
      <label>申请状态${select('stage',stages.includes(j.application)?stages:[j.application,...stages],j.application)}</label>
      <label>跟进方式${select('track',options,j.track||'auto')}</label>
      <label>申请条件${select('eligible',[['','待核实'],['1','满足'],['0','不满足']],j.eligible??'')}</label>
      <label>个人兴趣 / 10<input id="interest" type="number" min="0" max="10" step="0.1" placeholder="未评分" value="${h(j.interest)}"></label>
    </div>
    <div class="small muted">${h(priorityHint(j))} · 保存后重新计算。跟进方式可手动调整，申请路线仍需确认名额和资助。</div>
    <label>申请计划<textarea maxlength="20000" rows="2" id="plan" placeholder="下一步，例如核对报名要求、联系导师或准备材料">${h(j.plan)}</textarea></label>
    <details id="node-editor" ${compact?'open':''} data-mode="${manual?'manual':'auto'}">
      <summary>日期节点 · <span id="node-source">${manual?'手动设置':'自动识别'}</span></summary>
      <p class="small muted">原表　${h(j.deadline_text||'未填写')}。核对当地时区后可修改。仅填 MM-DD 将提醒核实年份，日期留空时请写备注。</p>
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
  editor.oninput=editor.onchange=()=>markNodes('manual')
  editor.onclick=event=>{
    const el=event.target.closest('button')
    if(!el)return
    const list=$('#node-list')
    if(el.dataset.act==='node-auto'){
      if(!confirm('保存后将按原始资料重新识别，替换此处的手动节点。继续吗？'))return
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
      note:row.querySelector('.node-note').value.trim()
    }))
  return {interest:$('#interest').value===''?null:+$('#interest').value,eligible:$('#eligible').value===''?null:+$('#eligible').value,
    application:$('#stage').value,track:$('#track').value,plan:$('#plan').value,milestones}
}
