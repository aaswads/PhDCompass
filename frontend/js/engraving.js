// A generic campus engraving, drawn locally once for both themes.
let campus
export function engraving(){
  return campus??=drawCampus()
}

function drawCampus(){
  let seed=571
  const rand=()=>((seed=(seed*16807)%2147483647)/2147483647)
  let lines=''
  const rep=(n,cb)=>{for(let i=0;i<n;i++)cb(i)}
  const ink='var(--etch)', paper='var(--wash)',shade='url(#shading)'
  const path=(d,fill='none',w=.85)=>{lines+='<path d="'+d+'" fill="'+fill+'" stroke-width="'+w+'"/>'}
  const rect=(x,y,w,h,fill=paper,sw=.85)=>{lines+='<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" fill="'+fill+'" stroke-width="'+sw+'"/>'}
  const dot=(x,y,r,fill=paper,sw=.8)=>{lines+='<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="'+fill+'" stroke-width="'+sw+'"/>'}
  const group=(transform,opacity=1)=>{lines+='<g transform="'+transform+'" opacity="'+opacity+'">'}
  const end=()=>lines+='</g>'
  const line=(x1,y1,x2,y2,sw=.65)=>path('M'+x1+' '+y1+'L'+x2+' '+y2,'none',sw)
  const tree=(x,y,s,alpha)=>{
    group('translate('+x+' '+y+') scale('+s+')',alpha)
    const p=()=>rand()-.5
    for(let i=-2;i<=2;i++)path('M'+(i*1.3)+' 0 Q'+(i*1.1)+' -40 '+(i+2)+' -73')
    for(let j=0;j<10;j++){
      let u=p()*65,v=-43-rand()*41+Math.abs(u)*.47
      path('M0 -'+(21+rand()*34)+'Q'+(u*.75)+' '+(v+18)+' '+u+' '+v,'none',1.1)
      let d=''
      for(let i=0;i<26;i++){
        let t=Math.PI*2*i/26,r=14+rand()*6
        d+=(i?'L':'M')+(u+r*Math.sin(t))+' '+(v+1.1*r*Math.cos(t))
      }
      path(d+'z',j%2?paper:shade,.5)
      rep(38,i=>{
        let dx=p()*27,dy=p()*29
        if(dx*dx+dy*dy<190)path('M'+(u+dx)+' '+(v+dy)+'q1 -3 3 -2l2 -3m-3 4l3 -1','none',.5+rand()*.6)
      })
    }
    end()
  }
  group('translate(0 0)',.55)
  rep(30,()=>{
    let x=390+rand()*443,y=2+rand()*155
    line(x,y,x+28+rand()*90,y,.37)
  })
  for(let x=88;x<930;x+=29){
    const y=157+12*Math.sin(x/57)+rand()*9
    path('M'+x+' 240V'+y+'l12 -6l17 4V240',paper,.5)
  }
  end()
  group('translate(0 0)',.32)
  rep(2,i=>{
    const x=289+153*i,y=74-i*34
    path('M'+x+' '+y+'h14q5 -7 18 -5q8 -17 34 -9q5 -8 19 -6q13 -1 19 10q11 -2 22 4q20 -2 27 6h22M'+(x-5)+' '+(y+4)+'h210')
  })
  end()
  tree(212,241,1.04,.63);tree(382,225,1.31,.47);tree(793,220,1.6,.55)
  const windowAt=(x,y,w,h,arch=false)=>{
    if(arch)path('M'+x+' '+(y+h)+'v-'+(h-w*.5)+'a'+(w/2)+' '+(w/2)+' 0 0 1 '+w+' 0V'+(y+h)+'z',shade)
    else rect(x,y,w,h,shade)
    rect(x+2,y+2,w-4,h-2,'none',.75)
    rect(x-2,y+h,w+4,1.7,paper,.75)
    line(x+w/2,y,x+w/2,y+h,.8)
    rep(3,i=>line(x,y+5+i*6,x+w,y+5+i*6))
    line(x+1.2,y+1,x+1.2,y+h,1.4)
  }
  const wing=(x,w,n)=>{
    group('translate('+x+' 0)')
    rect(0,143,w,103,paper)
    rect(0,139,w,7,shade)
    path('M-3 140L15 116H'+(w-11)+'L'+(w+7)+' 140Z',shade,1.2)
    rep(7,i=>line(16,118+i*3,w-10,118+i*3,.45))
    rep(3,i=>rect(-4,141+3*i,w+9,1.6))
    rect(-1,185,w+2,2);rect(-1,215,w+2,3,shade)
    rect(-2,232,w+4,2.5);rect(-4,240,w+8,4,shade)
    rep(n,i=>{
      let x=(i+.5)*w/n
      windowAt(x-6,155,12,23,true);windowAt(x-6,193,12,18)
      rect(x-6,124,12,12,paper);rect(x-4,126,8,9,shade)
      path('M'+(x-8)+' 124l8 -6 8 6Z',paper)
      rect(x-6,223,12,5,shade)
    })
    rep(Math.floor(w/5),i=>rect(i*5,149,2,2,shade,.35))
    rep(10,i=>{line(0,153+8*i,7,153+8*i);line(w-7,153+8*i,w,153+8*i)})
    end()
  }
  wing(220,223,8);wing(627,215,8)
  group('translate(531 0)')
  // Lantern, clock and stone cornices of an illustrative university hall.
  rect(-62,109,124,31,shade)
  rect(-38,89,76,38)
  rect(-32,63,64,44,shade)
  rect(-27,64,54,42)
  rep(2,i=>{const s=i?1:-1;rect(s*22-2,66,4,39,shade);line(s*18,68,s*18,104)})
  dot(0,84,15,shade,1.15);dot(0,84,12.5)
  rep(12,i=>{
    const t=i*Math.PI/6
    line(10.2*Math.cos(t),84+10.2*Math.sin(t),12*Math.cos(t),84+12*Math.sin(t),1.1)
  })
  path('M-6 80L0 84L6 76','none',1.6);dot(0,84,1.5,ink)
  rep(3,i=>rect(-36+i,58+i*2,72-i*2,2, i===2?shade:paper))
  rect(-24,32,48,26,shade)
  rep(5,i=>{rect(-23+i*10.6,34,4,23);rect(-24+i*10.6,31,6,3)})
  path('M-29 32Q-23 29 -21 25Q-19 16 -6 13L0 9L6 13Q20 16 21 25L29 32Z',shade,1)
  rep(5,i=>path('M0 10Q'+(-16+8*i)+' 18 '+(-18+9*i)+' 32'))
  rect(-26,30,52,2);line(0,10,0,0,1.4);dot(0,7,1.6)
  rep(3,i=>rect(-41-i*2,104+i*3,82+i*4,3,i===2?shade:paper))
  rect(-94,144,188,98);rect(-87,156,174,80,shade)
  rep(5,i=>{windowAt(-73+i*33,162,14,26,true);windowAt(-73+i*33,201,14,30)})
  rect(-14,192,28,44);windowAt(-10,194,20,36,true)
  rep(6,i=>{
    const x=-82.5+i*33
    path('M'+(x-5.3)+' 162h10.6l1.8 67h-14.2Z',paper,1.15)
    rep(6,j=>line(x-4.5+1.8*j,162,x-6+j*2.35,228,.68))
    rep(3,j=>{rect(x-9+j,157+j*2,18-2*j,1.8);rect(x-7-j,228+j*2,14+2*j,2,j===2?shade:paper)})
  })
  rect(-98,148,196,10,shade);rect(-100,146,200,4);rect(-101,157,202,2)
  rep(37,i=>rect(-91+i*5,151,2.2,3,paper,.5))
  path('M-107 147L0 99L107 147Z',paper,1.5)
  path('M-94 144L0 103L94 144Z',shade,1.05)
  path('M-79 141L0 107L79 141Z',paper)
  dot(0,126,10,shade);dot(0,126,7,paper);path('M-5 126h10M0 121v10')
  rep(5,i=>{const x=18+i*9;line(x,125+i*2,x+5,137);line(-x,125+i*2,-x-5,137)})
  rep(7,i=>rect(-100-3*i,233+3*i,200+6*i,3,i%2?paper:shade))
  end()
  tree(268,251,1.14,.93);tree(343,253,.74,.95);tree(739,251,1.03,.97);tree(848,255,1.68,.9)
  rep(48,i=>{const x=rand()*890,y=253+Math.pow(rand(),1.9)*39;line(x,y,x+rand()*177,y,.35+rand()*.66)})
  rep(5,i=>{line(437-i*12,255+i*6,642+i*16,255+i*6,.7);line(454-i*9,255+i*6,628+i*11,255+i*6,.38)})
  return '<svg aria-hidden="true" viewBox="0 0 900 290" xmlns="http://www.w3.org/2000/svg"><defs><pattern id="shading" width="3" height="3" patternUnits="userSpaceOnUse"><path d="M0 3L3 0" stroke="'+ink+'" stroke-width=".65" opacity=".8"/></pattern></defs><g fill="none" stroke="'+ink+'" stroke-linejoin="round">'+lines.replace(/\d+\.\d{3,}/g,n=>Number(n).toFixed(2))+'</g></svg>'
}
