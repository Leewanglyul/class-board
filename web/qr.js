'use strict';
/* 주소를 QR 코드로 바꾼다(바이트 모드, 오류 복원 M, 버전 1~9). 외부로 아무것도 보내지 않는다.
   칸의 참/거짓을 담은 2차원 배열을 돌려주고, 너무 길면 null을 돌려준다. */
function qrMatrix(text,want){
  const B=[...new TextEncoder().encode(text)];
  const ecc=[0,10,16,26,18,24,16,18,22,22], blocks=[0,1,1,1,2,2,4,4,4,5], total=[0,26,44,70,100,134,172,196,242,292];
  let v=1;while(v<10&&total[v]-ecc[v]*blocks[v]<B.length+2)v++;
  if(v>9)return null;
  /* 자료 */
  const room=total[v]-ecc[v]*blocks[v], bits=[], put=(x,n)=>{while(n--)bits.push(x>>n&1)};
  put(4,4);put(B.length,8);B.forEach(b=>put(b,8));put(0,4);
  const data=[];for(let i=0;i<bits.length;i+=8)data.push(parseInt(bits.slice(i,i+8).join(''),2));
  for(let p=236;data.length<room;p^=236^17)data.push(p);
  /* 오류 복원 코드 */
  const mul=(a,b)=>{let r=0;for(;b;b>>=1){if(b&1)r^=a;a=a<<1^(a&128?285:0)}return r};
  let gen=[1];for(let i=0,r=1;i<ecc[v];i++,r=mul(r,2)){const next=[...gen,0];gen.forEach((g,j)=>next[j+1]^=mul(g,r));gen=next}
  const parts=[], short=Math.floor(room/blocks[v]), longs=room%blocks[v];
  for(let i=0,at=0;i<blocks[v];i++){
    const d=data.slice(at,at+=short+(i>=blocks[v]-longs?1:0)), r=[...d,...Array(ecc[v]).fill(0)];
    d.forEach((_,k)=>{const f=r[k];if(f)gen.forEach((g,j)=>r[k+j]^=mul(g,f))});
    parts.push([d,r.slice(d.length)]);
  }
  const out=[];
  for(const w of [0,1])for(let k=0;k<Math.max(short+1,ecc[v]);k++)for(const p of parts)if(k<p[w].length)out.push(p[w][k]);
  /* 고정 무늬 */
  const n=17+4*v, M=Array.from({length:n},()=>Array(n).fill(false)), F=Array.from({length:n},()=>Array(n).fill(false));
  const set=(y,x,on)=>{if(y>=0&&x>=0&&y<n&&x<n){M[y][x]=!!on;F[y][x]=true}};
  for(let i=0;i<n;i++){set(6,i,i%2===0);set(i,6,i%2===0)}
  for(const [y,x] of [[3,3],[3,n-4],[n-4,3]])for(let a=-4;a<5;a++)for(let b=-4;b<5;b++){const d=Math.max(Math.abs(a),Math.abs(b));set(y+a,x+b,d!==2&&d!==4)}
  const al=v<2?[]:v<7?[6,n-7]:[6,(n-1)/2,n-7];
  al.forEach((y,i)=>al.forEach((x,j)=>{if(i+j===0||(i===0&&j===al.length-1)||(j===0&&i===al.length-1))return;for(let a=-2;a<3;a++)for(let b=-2;b<3;b++)set(y+a,x+b,Math.max(Math.abs(a),Math.abs(b))!==1)}));
  const bch=(x,g,d)=>{let r=x<<d;for(let i=20;i>=d;i--)if(r>>i&1)r^=g<<i-d;return x<<d|r};
  const format=(T,m)=>{const f=bch(m,0x537,10)^0x5412, b=i=>!!(f>>i&1);
    for(let i=0;i<15;i++){T[i<6?i:i<8?i+1:n-15+i][8]=b(i);T[8][i<8?n-1-i:i<9?7:14-i]=b(i)}
    T[n-8][8]=true};
  for(let i=0;i<9;i++){set(i,8,M[i][8]);set(8,i,M[8][i])}
  for(let i=0;i<8;i++){set(n-1-i,8,false);set(8,n-1-i,false)}
  if(v>6){const f=bch(v,0x1f25,12);for(let i=0;i<18;i++){const a=Math.floor(i/3),b=n-11+i%3;set(a,b,f>>i&1);set(b,a,f>>i&1)}}
  /* 자료 채우기 */
  let k=0;
  for(let x=n-1,up=true;x>0;x-=2,up=!up){if(x===6)x--;
    for(let i=0;i<n;i++){const y=up?n-1-i:i;for(const c of [x,x-1])if(!F[y][c]){M[y][c]=!!(out[k>>3]>>7-(k&7)&1);k++}}}
  /* 가장 읽기 쉬운 가림 무늬 고르기 */
  const masks=[(y,x)=>(y+x)%2,y=>y%2,(y,x)=>x%3,(y,x)=>(y+x)%3,(y,x)=>((y>>1)+Math.floor(x/3))%2,(y,x)=>y*x%2+y*x%3,(y,x)=>(y*x%2+y*x%3)%2,(y,x)=>((y+x)%2+y*x%3)%2];
  const score=T=>{let s=0,dark=0;
    for(const R of [T,T[0].map((_,x)=>T.map(r=>r[x]))])for(const r of R){let run=1;
      for(let i=1;i<=n;i++)if(i<n&&r[i]===r[i-1])run++;else{if(run>4)s+=run-2;run=1}
      const t=r.map(b=>+b).join('');for(const p of ['10111010000','00001011101'])for(let i=t.indexOf(p);i>=0;i=t.indexOf(p,i+1))s+=40}
    T.forEach((r,y)=>r.forEach((b,x)=>{dark+=b;if(y&&x&&b===r[x-1]&&b===T[y-1][x]&&b===T[y-1][x-1])s+=3}));
    return s+Math.floor(Math.abs(dark/n/n*20-10))*10};
  let best=null,low=Infinity;
  masks.forEach((f,m)=>{if(want!==undefined&&m!==want)return;
    const T=M.map((r,y)=>r.map((b,x)=>F[y][x]?b:b!==(f(y,x)===0)));format(T,m);const s=score(T);if(s<low){low=s;best=T}});
  return best;
}
