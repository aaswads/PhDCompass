// Display only. Never rewrite editable text, application values or source records.
const placeholder = /^(?:[-—–]+|unknown|pending|tb[acd]|n\/?a|null|none|not (?:specified|available)|暂无(?:信息|数据|研究摘要)?|未定|机构不适用)$/i
const pending = /(?<![等看对接优招])待(?:核|审|复核|复查|查|验|确认|确定|定|补|填|明确|公布|发布|落实|商定|议|配|匹配|重新核实|具体|岗位|更新|齐|(?:院系|项目方|校方|博士院|导师|学校|官方)(?:核实|确认|回复))/
const missing = /^(?:(?:当期|专项|招聘|奖项|奖学金|导师)?(?:公告|官网|页面|招聘|招聘页|项目页|岗位|奖学金页|实验室))?未(?:列明?|公布|提供|说明|披露|标注)(?:申请费|费用|固定日(?:期)?|固定截止(?:日期)?|日期|金额|薪资|时区|截止时间)?$/
const uncertain = /^(?:尚未|未)(?:核实|确认)|(?:未确认|未核实|未知|不详|未确定|未披露|未公布|未说明|未明确|未标注|未填写|未设置|未提供|未列明|不明确|不确定)$/

function omit(part) {
  const text=part.trim().replace(/[。.]$/,'')
  return !text || placeholder.test(text) || pending.test(text) || missing.test(text) || uncertain.test(text)
}

// Drop a whole uncertain claim, never just its qualifier (“全奖待确认” is not
// “全奖”). Keep independent facts, decimal amounts and punctuation intact.
export function sourceText(value) {
  if (typeof value!=='string') return value ?? ''
  // A named project lead may be known even if no supervisor has been assigned.
  const text=value.trim().replace(/（(项目负责人|联系人|课题负责人)，[^（）]*导师待(?:配|定|确认)）/g,'（$1）')
  if (!/[待未暂不]|\b(?:unknown|pending|tb[acd]|n\/?a|null|none|not)\b|^[-—–]+$/i.test(text)) return text
  let result='', start=0, depth=0, separator='', removed=false
  function append(end,delimiter) {
    const part=text.slice(start,end).trim()
    if (!omit(part)) {
      result+=(result?separator:'')+part
      separator=delimiter
    } else if (part) {
      removed=true
      if (delimiter && !['，',', '].includes(delimiter)) separator=delimiter
    }
    start=end+delimiter.length
  }
  for (const {index,0:token} of text.matchAll(/[（()），]|[。；;！？｜\n]+| · |, /g)) {
    if (token==='（'||token==='(') depth++
    else if (token==='）'||token===')') depth=Math.max(0,depth-1)
    else if (!depth || token==='\n') append(index,token)
  }
  append(text.length,'')
  if (!removed) return text
  result=result.replace(/(^|[。\n])若[^，。\n]+$/,'')
  if (result && /[。！？]$/.test(text)) result+=text.at(-1)
  return result
}

const fields=['school','title','country','region','qs','qs_year','subject_rank','advisor','description',
  'topics','direction','methods','background','funding','salary','fee','language','reason','deadline_text',
  'source_note','source_status','external_id','eligibility','skill_checks','evidence','checked_at']

export function sourceView(record) {
  const view={...record}
  for (const key of fields) {
    if (typeof record[key]==='string') view[key]=sourceText(record[key])
  }
  return view
}
