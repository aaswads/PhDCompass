// Use only aliases explicitly present in the source. Preserve campus suffixes.
export function institution(job){
  const school=(job.school||'').trim()
  const parens=school.match(/^([^()（）]+?)\s*[（(]([^()（）]+)[)）]$/u)
  const pair=parens||school.match(/^([\p{Script=Han}·]+)\s+(\p{Script=Latin}.*)$/u)
  if(pair){
    const [left,right]=pair.slice(1).map(x=>x.trim())
    const chinese=s=>/\p{Script=Han}/u.test(s)
    if(chinese(left)&&!chinese(right)&&/^\p{Script=Latin}/u.test(right))return {name:right,alias:left}
    if(!chinese(left)&&chinese(right))return {name:left,alias:right}
  }
  return {name:school,alias:''}
}
