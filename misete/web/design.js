// 見た目を選ぶ・画像から作る・直す画面。ホームと編集画面の両方で使う。
async function designDlg({pid="",theme={},template="",onApply=null}){
 const $e=(t,p={},...c)=>{const e=Object.assign(document.createElement(t),p);e.append(...c);return e};
 const call=async(u,b,raw)=>{const r=await fetch(u+(pid?(u.includes("?")?"&":"?")+"p="+pid:""),b===undefined?{}:{method:"POST",body:raw?b:JSON.stringify(b)});const j=await r.json().catch(()=>({error:"応答がありません"}));if(!r.ok)throw Error(j.error||r.status);return j};
 document.querySelector("#dd")?.remove();
 let cur={...theme},name=template,seq=0,timer;
 const big=$e("img",{className:"big",alt:"見た目の確認"}),warn=$e("div",{className:"warn",role:"status"}),cards=$e("div",{className:"cards"}),made=$e("div"),form=$e("div"),fixb=$e("button",{textContent:"読みやすく直す",hidden:true});
 const err=e=>{warn.className="warn";warn.textContent=e.message||e},good=t=>{warn.className="warn ok";warn.textContent=t};
 const show=async()=>{const n=++seq;try{const r=await call("/api/preview",{theme:cur});if(n!==seq)return;big.src=r.image;warn.className="warn";warn.textContent=r.problems.join("。");fixb.hidden=!r.problems.length}catch(e){if(n===seq)err(e)}};
 const later=()=>{clearTimeout(timer);timer=setTimeout(show,160)};
 const D={bg:"#C9DED8",paper:"#FFFFFF",ink:"#17302C",accent:"#F0532D",card:"",radius:14,font_kind:"gothic",pattern:"none",side:"right"};
 const val=k=>cur[k]??(k==="card"?cur.ink??D.ink:D[k]);
 const row=(l,e)=>form.append($e("label",{className:"f"},l,e));
 const build=()=>{form.replaceChildren();
  for(const[k,l]of[["bg","背景"],["card","タイトル画面"],["accent","強調"],["ink","文字"],["paper","字幕の台"]]){const e=$e("input",{type:"color",value:val(k).toLowerCase()});e.dataset.k=k;e.oninput=()=>{cur[k]=e.value.toUpperCase();name="";later()};row(l,e)}
  const r=$e("input",{type:"range",min:0,max:48,value:val("radius")});r.oninput=()=>{cur.radius=+r.value;name="";later()};row("角の丸み",r);
  for(const[k,l,o]of[["font_kind","書体",{gothic:"ゴシック",maru:"丸ゴシック",mincho:"明朝"}],["pattern","背景の柄",{none:"なし",gradient:"ゆるやかな濃淡",dots:"水玉"}],["side","キャラの位置",{right:"右",left:"左"}]]){const e=$e("select");for(const[a,b]of Object.entries(o))e.append($e("option",{value:a,textContent:b}));e.value=val(k);e.dataset.k=k;e.onchange=()=>{cur[k]=e.value;name="";later()};row(l,e)}
  const lb=$e("button",{type:"button",textContent:cur.logo?"ロゴを外す":"ロゴを入れる"});lb.onclick=()=>{if(cur.logo){delete cur.logo;name="";build();show();return}const f=$e("input",{type:"file",accept:"image/png,image/jpeg,image/webp"});f.onchange=async()=>{if(!f.files[0])return;try{cur.logo=(await call("/api/logo",f.files[0],1)).logo;name="";build();show()}catch(e){err(e)}};f.click()};form.append($e("div",{className:"f"},"ロゴ",lb))};
 const take=(t,n)=>{const logo=cur.logo;cur={...t};if(logo&&!cur.logo)cur.logo=logo;name=n;build();show()};
 const card=(img,l,on)=>{const b=$e("button",{type:"button",className:"card"},$e("img",{src:img,alt:""}),$e("span",{textContent:l}));b.onclick=()=>{d.querySelectorAll(".card.on").forEach(x=>x.classList.remove("on"));b.classList.add("on");on()};return b};
 const list=async()=>{try{const ts=await call("/api/templates");cards.replaceChildren(...ts.map(x=>{const b=card(x.image,x.name+(x.builtin?"":" (保存済み)"),()=>take(x.theme,x.name));if(x.name===name)b.classList.add("on");return b}))}catch(e){err(e)}};
 const dz=$e("div",{className:"dz",tabIndex:0,role:"button"});const idle="イメージ画像をここに置くか、押して選んでください。\n写真、ロゴ、ウェブサイトの画面など";dz.textContent=idle;dz.style.whiteSpace="pre-line";
 const from=async f=>{if(!f)return;dz.textContent="画像の色を調べています…";try{const r=await call("/api/design",f,1);const sw=$e("div",{className:"sw",title:"画像から見つけた色"});r.colors.forEach(c=>sw.append($e("i",{style:`background:${c.hex}`,title:c.hex})));
   const cs=r.candidates.map(c=>card(c.image,c.name,()=>take(c.theme,"")));made.replaceChildren(sw,$e("h3",{textContent:"画像から作った候補"}),$e("div",{className:"cards"},...cs));cs[0].click()}catch(e){err(e)}dz.textContent=idle};
 const pick=()=>{const f=$e("input",{type:"file",accept:"image/*"});f.onchange=()=>from(f.files[0]);f.click()};
 dz.onclick=pick;dz.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();pick()}};dz.ondragover=e=>{e.preventDefault();dz.classList.add("over")};dz.ondragleave=()=>dz.classList.remove("over");dz.ondrop=e=>{e.preventDefault();dz.classList.remove("over");from(e.dataTransfer.files[0])};
 fixb.onclick=async()=>{try{const r=await call("/api/fix",{theme:cur});cur=r.theme;name="";build();show()}catch(e){err(e)}};
 const nm=$e("input",{className:"name",placeholder:"テンプレートの名前"}),sv=$e("button",{type:"button",textContent:"テンプレートとして保存"});
 sv.onclick=async()=>{try{if(!nm.value.trim())throw Error("テンプレートの名前を入れてください");await call("/api/templates",{name:nm.value.trim(),theme:cur});name=nm.value.trim();await list();good(`「${name}」を保存しました。ほかの動画でも選べます`)}catch(e){err(e)}};
 const rm=$e("button",{type:"button",textContent:"選んだ保存済みを消す"});rm.onclick=async()=>{const on=cards.querySelector(".card.on span")?.textContent;if(!on?.endsWith("(保存済み)"))return err("消したい保存済みのテンプレートを選んでください");const n=on.replace(/ \(保存済み\)$/,"");if(rm.dataset.n!==n){rm.dataset.n=n;return err(`「${n}」を消します。元に戻せません。よければ、もう一度押してください`)}await call("/api/untemplate",{name:n});name="";list();good("消しました")};
 const d=$e("dialog",{id:"dd"});const ok=$e("button",{type:"button",className:"pri",textContent:"この見た目を使う"});ok.onclick=async()=>{ok.disabled=true;try{await onApply(cur,name);d.close()}catch(e){err(e)}ok.disabled=false};
 d.append($e("h2",{textContent:onApply?"見た目を変える":"見た目のテンプレート"}),$e("div",{className:"cols"},$e("div",{},big,$e("div",{className:"row",style:"margin-top:0"},warn,fixb),dz,made,$e("h3",{textContent:"テンプレート"}),cards),$e("div",{},$e("h3",{textContent:"細かく直す",style:"margin-top:0"}),form,$e("div",{className:"row"},nm,sv,rm))),
  $e("div",{className:"row"},...(onApply?[ok]:[]),$e("button",{type:"button",textContent:"閉じる",onclick:()=>d.close()})));
 d.onclose=()=>d.remove();document.body.append(d);d.showModal();build();show();list()}
