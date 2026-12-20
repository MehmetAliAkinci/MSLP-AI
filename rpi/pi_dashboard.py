"""Local dashboard with optional assistant cancellation. Standard library, localhost only, no external assets."""
import json
import os
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Physical AI | forge-pi</title><style>
:root{--page:#0b0b0b;--card:#191919;--ink:#efefef;--dim:#9c9c9c;--line:#303030;--blue:#338ced;
--good:#0aac23;--warn:#fbb315;--serious:#f18a59;--bad:#dc3c3d}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:14px/1.5 system-ui,"Segoe UI",sans-serif}
main{max-width:1360px;margin:auto;padding:20px;display:grid;gap:14px;grid-template-columns:repeat(12,minmax(0,1fr))}
header{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:6px 16px;align-items:baseline}
h1{font-size:20px;margin:0;font-weight:650}h2{font-size:13px;margin:0 0 10px;color:var(--dim);font-weight:600}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px;min-width:0}
.w3{grid-column:span 3}.w4{grid-column:span 4}.w5{grid-column:span 5}.w6{grid-column:span 6}.w7{grid-column:span 7}.w8{grid-column:span 8}.w12{grid-column:1/-1}
.dim{color:var(--dim)}.big{font-size:24px;font-weight:600}.goal{font-size:20px;font-weight:600;overflow-wrap:anywhere}
.st{white-space:nowrap;font-weight:600}.st::before{content:var(--i);color:var(--c);margin-right:6px}
.good{--c:var(--good);--i:"\25CF"}.warn{--c:var(--warn);--i:"\25B2"}.bad{--c:var(--bad);--i:"\25A0"}.none{--c:var(--dim);--i:"\25CB"}
.bar{height:6px;background:var(--line);border-radius:4px;margin-top:8px;overflow:hidden}.bar i{display:block;height:100%;background:var(--blue);border-radius:4px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;font:inherit}
.scroll{max-height:380px;overflow:auto}table{width:100%;border-collapse:collapse}
td,th{text-align:left;padding:5px 10px 5px 0;border-bottom:1px solid var(--line);vertical-align:top}td:last-child{overflow-wrap:anywhere}th{color:var(--dim);font-weight:500}
.who{font-size:12px;border:1px solid var(--line);border-radius:4px;padding:1px 6px;white-space:nowrap}.who.llm{border-color:var(--blue)}
nav{grid-column:1/-1;display:flex;gap:8px}nav button{font:inherit;font-weight:600;color:var(--dim);background:none;border:1px solid var(--line);border-radius:6px;padding:6px 14px;cursor:pointer}
nav button[aria-selected=true]{color:var(--ink);border-color:var(--blue)}
.env td:last-child{overflow-wrap:break-word}main:not(.envtab)>.env{display:none}main.envtab>section:not(.env),main.envtab>div:not(#off){display:none!important}
.ev{display:grid;grid-template-columns:110px 52px minmax(0,1fr);gap:4px 12px}.ev b{font-weight:500;text-align:right;font-variant-numeric:tabular-nums}
.range{position:relative;height:8px;background:var(--line);border-radius:4px;margin:10px 0 4px}.range i,.range b{position:absolute;top:0;height:100%;border-radius:4px}.range i{background:var(--blue);opacity:.4}.range b{width:4px;top:-3px;height:14px;background:var(--ink)}
#off{display:none;grid-column:1/-1;border-color:var(--bad)}
@media(max-width:900px){.card{grid-column:1/-1}.w3{grid-column:span 6}}
#activity{grid-column:1/-1;border-left:3px solid var(--blue)}
#activity:not([hidden]){display:flex;align-items:center;gap:12px;flex-wrap:wrap}
#activity b{font-size:16px}#activity span{font-variant-numeric:tabular-nums}
#cancel{margin-left:auto;background:transparent;border:1px solid var(--serious);color:var(--serious);border-radius:6px;font:inherit;padding:7px 14px;cursor:pointer}
#cancel:disabled{opacity:.55;cursor:default}
#missions{grid-column:1/-1}
#missions:not([hidden]){display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:12px}
#missions header{align-items:center}#missions h2{margin:0 auto 0 0;color:var(--ink);font-size:16px}
#missions article{border-top:1px solid var(--line);padding-top:10px}
#missions button{font:inherit;cursor:pointer;padding:6px 12px;border-radius:6px;border:1px solid #555;background:transparent;color:var(--ink)}
#missions button:disabled{opacity:.45;cursor:default}
#missions button[data-action=once]{background:#164881;border-color:#2467b0;margin-right:8px}
#missions p{margin:5px 0 10px}#missions b{font-weight:600}
#engineering{grid-column:1/-1;border-top:1px solid var(--line);padding-top:12px}
#engineering div{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}
main:not(.engtab)>.eng{display:none}main.engtab>section:not(.eng),main.engtab>div:not(#off),main.engtab>#missions{display:none!important}
.eng button{font:inherit;cursor:pointer;padding:4px 10px;border-radius:6px;border:1px solid #555;background:transparent;color:var(--ink);margin:0 6px 6px 0}.eng button:disabled{opacity:.45;cursor:default}
.eng form{display:flex;gap:8px;flex-wrap:wrap}.eng input{flex:1 1 280px;min-width:0;font:inherit;color:var(--ink);background:var(--page);border:1px solid #555;border-radius:6px;padding:6px 10px}
.eng article{border-top:1px solid var(--line);padding:12px 0}.eng article:first-child{border-top:0;padding-top:0}.eng h3{font-size:15px;margin:0 0 4px;overflow-wrap:anywhere}.eng h4{font-size:13px;margin:12px 0 4px;color:var(--dim);font-weight:600}
.eng code{font:12.5px/1.5 ui-monospace,Consolas,monospace;overflow-wrap:anywhere}.eng .scroll{max-height:460px}.eng .st{white-space:normal}.num{font-variant-numeric:tabular-nums}
.cols{display:grid;gap:4px 24px;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr))}
#planLog{font-size:13px;line-height:1.65;max-height:155px;overflow:auto}
</style></head><body><main>
<header><h1>Physical AI agent</h1><span class="dim" id="mode"></span><span id="busy" class="st none"></span></header>
<aside id="activity" hidden class="card"><b id="stage"></b><span id="elapsed"></span><span id="usage" class="dim"></span><button id="cancel" disabled>Cancel operation</button><span id="notice" role="status"></span></aside>
<aside id="missions" class="card" hidden>
<header><h2>Sensor tasks</h2><span id="feedback" role="status" class="dim"></span><button id="pauseTasks">Pause all</button></header>
<article><b>IMU</b> · <span id="imuSchedule"></span><p class="dim" id="imuLast"></p>
<p id="gyroProgress"></p><p id="gyroReport" class="dim"></p>
<button data-action="once" id="imuOnce">Sample once</button><button id="imuRepeat">Start monitoring</button></article>
<article><b>Location</b> · <span id="locationSchedule"></span><p class="dim" id="locationLast"></p>
<button data-action="once" id="locationOnce">Where am I?</button><button id="locationRepeat">Start monitoring</button></article>
<article id="engineering"><b>Engineering goal</b> · <span id="planState">No goal</span>
<p id="planNext">Select a read-only experiment. No calibration is applied.</p>
<div><button id="goalLoc">Assess localization</button><button id="goalGyro">Compare gyro corrections</button>
<button id="goalUwb">Diagnose UWB</button><button id="endGoal">Stop goal</button></div>
<pre id="planLog" class="dim"></pre></article>
</aside>
<nav role="tablist"><button role="tab" id="tabmain">Overview</button><button role="tab" id="tabeng">Engineering</button><button role="tab" id="tabenv">Environment</button></nav>
<div class="card" id="off" role="alert">Connection to the agent lost. Everything below is the last received state, not live.</div>
<section class="card w7"><h2>Current goal</h2><div class="goal" id="goal"></div><div class="dim" id="intent"></div></section>
<section class="card w5"><h2>Connected hardware</h2><div id="hw"></div></section>
<div class="w12" id="sensors" style="display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))"></div>
<section class="card w12" id="inv" hidden><h2>Investigation: what was tested and how the conclusion changed</h2>
<div id="hyp" style="display:flex;flex-wrap:wrap;gap:4px 18px;margin-bottom:10px"></div><div id="steps" class="scroll" tabindex="0"></div><div id="rej" class="dim"></div></section>
<section class="card w7"><h2>Answer and recommendation (written by Python from measurements)</h2><pre id="answer" class="scroll"></pre></section>
<section class="card w5"><h2>Who decided what</h2><div id="dec" class="scroll"></div></section>
<section class="card w7"><h2>Execution timeline</h2><div id="tl" class="scroll" tabindex="0"></div></section>
<section class="card w5"><h2>Capabilities available now</h2><div id="caps" class="scroll"></div></section>
<section class="card w3"><h2>CPU load</h2><div class="big" id="cpu"></div><div class="bar"><i id="cpub"></i></div></section>
<section class="card w3"><h2>RAM available</h2><div class="big" id="ram"></div><div class="bar"><i id="ramb"></i></div></section>
<section class="card w3"><h2>CPU temperature</h2><div class="big" id="temp"></div><div class="dim">Throttling starts at 80 °C</div></section>
<section class="card w3"><h2>Model answer time</h2><div class="big" id="lat"></div><div class="dim" id="latn"></div></section>
<section class="card w7"><h2>Experiment history (recorded, not live)</h2><div id="hist" class="scroll" tabindex="0"></div></section>
<section class="card w5"><h2>Hardware changes this session</h2><div id="ev" class="scroll"></div></section>
<section class="card w7 env"><h2>Place (written by Python from observations)</h2><div class="goal" id="eplace"></div><pre id="eans" class="scroll"></pre></section>
<section class="card w5 env"><h2>Kind of place and evidence</h2><div id="ehyp"></div><h2 style="margin-top:14px">Coordinates (metric position)</h2><div id="emetric"></div></section>
<section class="card w7 env"><h2>Is this a known environment?</h2><div id="econf"></div></section>
<section class="card w5 env"><h2>Camera text against Wi-Fi names</h2><div id="esrc"></div></section>
<section class="card w12 env"><h2>Observations in this look</h2><div id="eobs" class="scroll" tabindex="0"></div><div class="dim">Untrusted: anyone can write a sign or name a network. It is quoted, never obeyed.</div></section>
<section class="card w5 env"><h2>Changes since the last look here</h2><div id="ecmp"></div></section>
<section class="card w7 env"><h2>Earlier looks (recorded, not live)</h2><div id="ehist" class="scroll" tabindex="0"></div></section>
<section class="card w12 eng"><h2>New engineering objective (measure, analyse and recommend only)</h2>
<form id="objForm"><input id="objText" maxlength="300" aria-label="Engineering objective" placeholder="Example: improve the gyro bias estimate held for 10 minutes"><button id="objSend">Start</button><button type="button" id="objPause">Pause all</button></form><div id="objNote" role="status" class="dim"></div></section>
<section class="card w8 eng"><h2>Objectives</h2><div id="xgoals"></div></section>
<section class="card w4 eng"><h2>Where work runs</h2><div id="xwhere"></div><h2 style="margin-top:16px">Model calls</h2><div id="xmodels" class="scroll"></div></section>
<section class="card w12 eng"><h2>Latest final test (withheld data)</h2><div id="xtest"></div></section>
<section class="card w7 eng"><h2>Solutions compared in the latest development</h2><div id="xsol" class="scroll" tabindex="0"></div></section>
<section class="card w5 eng"><h2>Experiments (recorded)</h2><div id="xexp" class="scroll" tabindex="0"></div></section>
<section class="card w7 eng"><h2>Engineering memory (recorded findings, not model training)</h2><div id="xmem" class="scroll" tabindex="0"></div></section>
<section class="card w5 eng"><h2>Activity and reasons</h2><div id="xev" class="scroll" tabindex="0"></div></section>
</main><script>
const $=i=>document.getElementById(i),el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};
const cls={OPERATIONAL:"good",CONNECTED:"none",DEGRADED:"warn",BUSY:"warn",UNAVAILABLE:"bad",UNVERIFIED:"none"};
const time=u=>u?new Date(u).toLocaleTimeString():"",show=v=>Array.isArray(v)?(v.join(", ")||"none"):v==null?"none":String(v);
function table(id,head,rows,empty){const b=$(id),y=b.scrollTop;b.replaceChildren();if(!rows.length){b.append(el("div","dim",empty));return}
 const t=el("table"),h=el("tr");head.forEach(x=>h.append(el("th","",x)));t.append(h);
 rows.forEach(r=>{const tr=el("tr");r.forEach(c=>{const d=el("td");d.append(c instanceof Node?c:show(c));tr.append(d)});t.append(tr)});b.append(t);b.scrollTop=y}
const stat=(s,t)=>el("span","st "+s,t);
function who(s){return el("span","who"+(String(s).startsWith("llm")?" llm":""),({llm:"Qwen",llm_alternative:"Qwen",rule_fallback:"Rule",safety_guard:"Safety guard"})[s]||"Python")}
function facts(s,v){const q=v.quality||{};return s=="camera"?[["Brightness",q.luma_mean],["Contrast",q.luma_std]]:s=="imu"?[["Acceleration noise",q.acc_norm_std_g!=null?q.acc_norm_std_g+" g":null],["Rotation noise",q.gyro_scatter_dps!=null?q.gyro_scatter_dps+" °/s":null]]:[["Packets in 4 s",q.t2_packets],["Evidence level",q.level]]}
const mark={confirmed:"✓",supported:"≈",contradicted:"✕",unknown:"?"};
function investigation(v){$("inv").hidden=!v;document.querySelectorAll("h2").forEach(h=>{if(h.textContent.startsWith("Who decided"))h.parentElement.hidden=!!v});if(!v)return;const words=x=>String(x).replaceAll("_"," ");
 $("hyp").replaceChildren(...Object.entries(v.hypotheses||{}).map(([h,s])=>el("span",s=="confirmed"||s=="supported"?"":"dim",mark[s]+" "+words(h)+": "+s)));
 table("steps",["#","Tested","Why","Observed","How the conclusion changed"],(v.steps||[]).map((s,i)=>{const w=el("div");
  w.append(el("span","who"+(s.selected_by.startsWith("Qwen")?" llm":""),s.selected_by),el("div","",words(s.why)));
  const c=el("div");s.changes.forEach(x=>c.append(el("div","",words(x.hypothesis)+": "+x.from+" to "+x.to)));if(!s.changes.length)c.append(el("div","dim","No change"));
  return[i+1,words(s.test),w,s.observed,c]}),"No test run yet");
 const r=(v.decisions||[]).filter(x=>!x.accepted&&x.proposal);$("rej").textContent=r.length?"Rejected Qwen proposals: "+r.map(x=>words(x.proposal)+" ("+x.reason+")").join("; "):""}
let tab=({"#environment":"env","#overview":"main","#engineering":"eng"})[location.hash]||null;
function pick(t){const m=document.querySelector("main").classList;m.toggle("envtab",t=="env");m.toggle("engtab",t=="eng");["main","eng","env"].forEach(x=>$("tab"+x).setAttribute("aria-selected",x==t))}
$("tabmain").onclick=()=>pick(tab="main");$("tabenv").onclick=()=>pick(tab="env");$("tabeng").onclick=()=>pick(tab="eng");
function environment(v,h){const words=x=>String(x).replaceAll("_"," "),E=v||{},by=Object.fromEntries((E.observations||[]).map(o=>[o.id,o]));
 const q=i=>by[i]?by[i].kind+" “"+by[i].value+"”":i;
 $("eplace").textContent=!v?"No look in this session":E.place==null?"Looking…":E.place=="unclear"?"Kind of place unknown":"Kind of place: "+E.place+" (not confirmed)";$("eans").textContent=E.answer||"";
 table("ehyp",["Place","Support","Confidence","Evidence"],(E.hypotheses||[]).map(x=>[x.place,x.level+(x.contested?", contested":""),x.confidence.toFixed(2),x.evidence.map(q).join(", ")]),"No supported place");
 const m=E.metric_position;$("emetric").textContent=m?"None. "+m.reason:"Not evaluated yet";
 table("eobs",["#","Kind","Observed","Source","Trust","Interpreted as","By"],(E.observations||[]).map(o=>[o.id,o.kind,o.value+(o.confidence!=null?" ("+o.confidence.toFixed(2)+(o.cut?", cut off":"")+")":"")+(o.signal_dbm!=null?" ("+o.signal_dbm+" dBm, "+o.strength+(o.new_here?", new here":"")+")":""),o.source,o.trust,o.suspicious?"blocked: reads like an instruction":o.place?words(o.place)+", "+words(o.label):o.uncertain?"uncertain, not used":o.kind=="network"?"repeated or weaker name":"not needed",o.interpreted_by||"Python"]),"No observations yet");
 const c=E.comparison,b=$("ecmp"),f=$("econf");b.replaceChildren();f.replaceChildren();
 if(!c){b.append(el("div","dim","No comparison yet"));f.append(el("div","dim","No comparison yet"))}else{
  f.append(el("div","big",c.verdict=="new"?"New environment "+E.environment_id:c.previous_utc?"Environment "+E.environment_id+", "+(c.verdict=="likely"?"probably":"possibly"):"Cannot decide"));
  if(c.confidence!=null){f.append(el("div","","Confidence "+c.confidence.toFixed(2)+", between "+c.range[0].toFixed(2)+" and "+c.range[1].toFixed(2)+" if one source is left out"));
   const r=el("div","range"),i=el("i"),m=el("b");i.style.left=100*c.range[0]+"%";i.style.width=100*(c.range[1]-c.range[0])+"%";m.style.left="calc("+100*c.confidence+"% - 2px)";r.append(i,m);f.append(r,el("div","dim","A score from fixed points per source, not a measured probability."))}
  if(c.conflict)f.append(stat("warn","The sources disagree"));if(c.ambiguous_with)f.append(stat("warn","Environment "+c.ambiguous_with+" fits almost as well"));
  const g=el("div","ev");g.style.marginTop="10px";(c.evidence||[]).forEach(e=>g.append(el("span","",e.source),el("b","",(e.points>0?"+":"")+e.points.toFixed(1)),el("span","dim",e.detail)));f.append(g);
  const o=(c.candidates||[]).filter(x=>x.environment_id!=E.environment_id);if(o.length)f.append(el("div","dim","Also compared: "+o.map(x=>"environment "+x.environment_id+" ("+x.confidence.toFixed(2)+")").join(", ")));
  if(c.previous_utc){b.append(el("div","dim","Compared with "+new Date(c.previous_utc).toLocaleString()+", "+c.visits+" earlier look(s)"));(E.changes.length?E.changes:["None detected"]).forEach(x=>b.append(el("div","",x)))}else b.append(el("div","dim","Nothing earlier to compare with"))}
 const s=E.sources;if(s){const side=(n,x)=>[n,x.observed,x.unused+x.blocked,x.place||"none",x.place?x.confidence.toFixed(2):"",x.evidence.map(q).join(", ")];
  table("esrc",["Source","Read","Not used","Suggests","Confidence","Evidence"],[side("Camera text",s.camera),side("Wi-Fi names",s.wifi)],"");$("esrc").append(el("div","","Result: "+s.result))}else table("esrc",[],[],"No comparison yet");
 table("ehist",["#","Time","Environment","Match","Text","Networks","Changes"],(h||[]).map(x=>[x.id,new Date(x.utc).toLocaleString(),x.environment_id,(x.verdict||"")+(x.confidence!=null?" "+x.confidence.toFixed(2):""),x.texts,x.networks,x.changes.join(" ")||"none"]),"Nothing recorded")}
function draw(d){pick(tab||(d.intent==="explore"||(!d.activity&&"environment" in d)?"env":"main"));environment(d.environment,d.environments);$("mode").textContent=d.mode||"Loading model…";$("busy").className="st "+(d.busy?"warn":"none");$("busy").textContent=d.busy?"Working":"Idle";
 $("goal").textContent=d.goal||"Waiting for a question";$("intent").textContent=d.intent?"Understood as: "+d.intent:"";
 $("answer").textContent=d.answer||(d.busy?"Collecting evidence…":"No answer yet");
 const inv=d.inventory;$("hw").replaceChildren();if(inv){$("hw").append(el("div","",inv.board));(inv.usb||[]).forEach(u=>$("hw").append(el("div","dim","USB "+u.vendor+":"+u.product_id+" "+(u.product||""))));$("hw").append(el("div","dim","Serial: "+show((inv.serial_nodes||[]).filter(n=>/ACM|USB/.test(n)))))}else $("hw").append(el("div","dim","Not scanned yet"));
 $("sensors").replaceChildren();Object.entries(d.board||{}).forEach(([s,v])=>{const c=el("section","card");c.append(el("h2","",({camera:"Camera",imu:"Motion sensor",uwb:"UWB radio tag"})[s]+" · "+v.identity.model),stat(cls[v.status]||"none",v.status),el("div","dim",v.age_s==null?"Not measured yet":"Measured "+Math.round(v.age_s)+" s ago"+(v.stale?" (expired, last "+v.last_status+")":"")));
  facts(s,v).filter(f=>f[1]!=null).forEach(f=>c.append(el("div","",f[0]+": "+f[1])));(v.failure_reasons||[]).forEach(r=>c.append(el("div","dim",r)));$("sensors").append(c)});
 table("dec",["Decision","By","Rules alone","Used"],(d.decisions||[]).map(x=>{const words=v=>show(v).replaceAll("_"," "),u=el("span","",words(x.final));if(x.llm_changed_outcome)u.append(el("div","dim","Qwen changed what was used"));return[x.stage,who(x.source),words(x.rules_only),u]}),"No decisions yet");
 table("tl",["Time","Step","Detail"],(d.timeline||[]).filter(t=>t.kind!="ANSWER").map(t=>[time(t.utc),t.kind,t.text]),"No steps yet");
 table("caps",["Capability","Evidence"],Object.entries(d.capabilities||{}).map(([k,v])=>[stat(v.available?"good":"none",k.replaceAll("_"," ")+(v.available?"":" (no)")),v.evidence]),"Not evaluated yet");
 investigation(d.investigation);
 const y=d.system||{};$("cpu").textContent=y.cpu_pct==null?"…":y.cpu_pct+"%";$("cpub").style.width=(y.cpu_pct||0)+"%";
 $("ram").textContent=y.mem_available_MiB+" MiB";$("ramb").style.width=100*y.mem_available_MiB/y.mem_total_MiB+"%";$("temp").textContent=y.temp_C==null?"unknown":y.temp_C.toFixed(1)+" °C";
 const l=(d.perf||{}).llm_latency_s;$("lat").textContent=l?l.mean+" s mean":"No calls yet";$("latn").textContent=l?(d.perf.llm_calls+" calls, "+d.perf.llm_failed_calls+" failed, slowest "+l.max+" s"):"";
 table("hist",["#","Time","Question","Understood as","Actions","Seconds"],(d.history||[]).map(h=>[h.id,time(h.utc),h.goal,h.intent,h.actions,h.duration_s]),"No experiments recorded");
 table("ev",["Time","Change","Detail"],(d.events||[]).map(e=>[time(e.utc),e.kind,e.device||[e.before,e.after].filter(Boolean).join(" to ")||e.sensor]),"No changes detected")}
let submitted=null, sending=false;
const missionButtons=()=>document.querySelectorAll("#missions button");
async function dispatchMission(key,command){
 if(!key||sending||submitted===key)return;
 sending=true;submitted=key;missionButtons().forEach(b=>b.disabled=true);
 $("feedback").textContent="Sending…";
 try{
  const r=await fetch("/api/mission",{method:"POST",headers:{"X-Operation":key,"X-Mission":encodeURIComponent(command)},signal:AbortSignal.timeout(4000)});
  $("feedback").textContent=r.ok?"Queued · "+command:"State changed. Check the controls and retry.";
 }catch{$("feedback").textContent="No confirmation. Check task status."}
 finally{sending=false}
}
function missions(d){
 const m=d.missions,a=d.activity,key=a?.command_key;
 $("missions").hidden=!m;if(!m)return;
 if(submitted&&submitted!==key&&!sending){submitted=null;$("feedback").textContent=""}
 function button(id,label,command,blocked){
  const b=$(id);b.textContent=label;b.disabled=blocked||!key||sending||submitted===key;
  b.onclick=()=>dispatchMission(key,command);
 }
 button("pauseTasks",m.paused?"Resume all":"Pause all",m.paused?"resume":"priority",a?.cancelling);
 const g=d.engineering,activeGoal=g&&["WAITING","RUNNING"].includes(g.state);
 $("planState").textContent=g?g.title+" · "+(m.paused&&activeGoal?"PAUSED":g.state):"No goal";
 $("planNext").textContent=g?g.next:"Select a read-only experiment. No calibration is applied.";
 $("planLog").textContent=g?g.history.slice(-6).reverse().map(h=>new Date(h.utc).toLocaleTimeString()+" · "+h.action+" ("+h.source+") — "+h.reason).join("\n"):"";
 for(const [id,kind,label] of [["goalLoc","localization","Assess localization"],["goalGyro","imu","Compare gyro corrections"],["goalUwb","uwb","Diagnose UWB"]]){
  button(id,label,"goal "+kind,!!a?.id||m.paused||!!activeGoal);
 }
 button("endGoal","Stop goal","stop goal",!activeGoal||!!a?.id);
 const n=m.gyro_windows||0,r=m.gyro_report;
 $("gyroProgress").textContent=n<5?"Bias estimate · "+n+"/5 quiet windows":"Fixed bias test · "+(n-5)+"/3 windows";
 $("gyroReport").textContent=r?"Recorded "+new Date(r.utc).toLocaleString()+" · RMS of mean rates assuming rest: "+r.raw_rms_dps.toFixed(4)+" → "+r.residual_rms_dps.toFixed(4)+" °/s · No calibration applied":"Waiting for a complete trial";
 for(const [name,t] of Object.entries(m.tasks)){
  const active=t.due!=null;
  $(name+"Schedule").textContent=active?(m.paused?"Paused":"Every "+t.interval+" s after completion"):"Off";
  let info=t.last?new Date(t.last).toLocaleTimeString()+" · "+t.state.toLowerCase().replaceAll("_"," "):"No observations yet";
  const bias=t.result?.unverified_bias_candidate_dps;
  if(bias)info+=" · Unverified gyro bias (°/s) "+bias.map(x=>x.toFixed(3)).join(", ");
  if(name==="location"&&t.state==="PLACE_HINT"&&t.result.place&&t.result.place!=="unclear")info+=" · "+t.result.place;
  $(name+"Last").textContent=info;
  button(name+"Once",name==="imu"?"Sample once":"Where am I?",name,!!a?.id||m.paused);
  button(name+"Repeat",active?"Stop monitoring":"Start monitoring",(active?"stop ":"start ")+name,!!a?.id||(!active&&m.paused));
 }
}
const tone={COMPLETED:"good",BLOCKED:"bad",FAILED:"bad",PAUSED:"warn"},nice=x=>String(x??"").replaceAll("_"," ").toLowerCase(),code=t=>el("code","",t);
const num=(v,n=4)=>v==null?"":Number(v).toFixed(n),metname=(t,n)=>n==t.winner?"selected":n==t.incumbent?"current method":"no correction";
let engSeen="";
function engineering(d){
 const c=d.core,a=d.activity,m=d.missions,key=a?.command_key,blocked=!key||!!a?.id||sending||submitted===key;
 $("tabeng").hidden=!c;if(!c){if(tab=="eng")pick(tab="main");return}
 $("objSend").disabled=blocked;$("objForm").onsubmit=e=>{e.preventDefault();const t=$("objText").value.trim();if(t.length<4)return;dispatchMission(key,"objective "+t).then(()=>{$("objNote").textContent=$("feedback").textContent;$("objText").value=""})};
 $("objPause").textContent=m?.paused?"Resume all":"Pause all";$("objPause").disabled=!key||sending||submitted===key;$("objPause").onclick=()=>dispatchMission(key,m?.paused?"resume":"priority");
 const now=JSON.stringify([c,blocked]);if(now==engSeen)return;engSeen=now;
 $("xgoals").replaceChildren(...c.goals.map(g=>{const b=el("article"),ended=["COMPLETED","BLOCKED","FAILED","STOPPED"].includes(g.state),done=g.subtasks.filter(s=>s.status=="done").length;
  b.append(el("h3","",g.id+". "+g.instruction),stat(tone[g.state]||"none",nice(g.state)),el("span","dim"," · "+done+" of "+g.subtasks.length+" subtasks done · round "+Math.min(g.budget.rounds,g.budget.used+1)+" of "+g.budget.rounds+" · "+nice(g.constraints.hardware_access)));
  b.append(el("div","","Next: "+g.next_action+(g.state.startsWith("WAITING")&&g.waiting_for?". "+g.waiting_for:"")));
  const r=el("div");r.style.marginTop="8px";(ended?["retry",...(Object.keys(g.best_solution).length?["recheck"]:[])]:[g.state=="PAUSED"?"resume":"pause","stop"]).forEach(v=>{const k=el("button","",v[0].toUpperCase()+v.slice(1));k.disabled=blocked;k.onclick=()=>dispatchMission(key,v+" objective "+g.id);r.append(k)});b.append(r);
  const cols=el("div","cols"),left=el("div"),right=el("div");left.append(el("h4","","Subtasks"));g.subtasks.forEach(s=>{left.append(stat(({done:"good",blocked:"bad",ready:"warn"})[s.status]||"none",s.title));left.append(el("div","dim",s.note||nice(s.status)))});
  right.append(el("h4","","Success criteria"));g.success_criteria.forEach(x=>right.append(el("div","",(x.met?"✓ ":x.met===false?"✕ ":"○ ")+x.text)));
  if(g.hypotheses.length){right.append(el("h4","","Hypotheses"));g.hypotheses.forEach(h=>right.append(el("div","",h.text+": "+h.result+(h.rms_ratio?" (RMS ratio "+h.rms_ratio+")":""))))}
  if(g.blockers.length){right.append(el("h4","","Blockers"));g.blockers.forEach(x=>right.append(el("div","",x)))}
  if(g.failed_approaches.length){right.append(el("h4","","Rejected or failed"));g.failed_approaches.slice(-4).forEach(x=>right.append(el("div","dim",x.step+": "+x.reason)))}
  if(g.report)right.append(el("div","dim","Report: "+g.report));cols.append(left,right);b.append(cols);return b}));
 if(!c.goals.length)$("xgoals").append(el("div","dim","No objectives yet"));
 const R=c.resources,P=c.pc.last||{},w=$("xwhere");w.replaceChildren(el("div","","Pi level: "+({wait:"paused for other work",rules:"rules only","0.6":"small model allowed","1.7":"larger model allowed"}[R.tier]||"not measured yet")),el("div","dim",R.ram_mib==null?"":R.ram_mib+" MiB free, "+num(R.temp_c,1)+" °C, CPU "+R.cpu_pct+" % at the last decision"),
  el("div","","Windows PC: "+(!c.pc.paired?"not connected, the Pi works alone":P.error||(P.busy?"busy, "+P.busy:P.model?"available with "+P.model:"paired"))));
 table("xmodels",["Time","Task","Ran on","Result"],c.model_calls.map(x=>[time(x.utc),x.task,x.provider+", "+x.location,(x.ok?"answered":"failed")+" in "+x.latency_s+" s"]),"No model was needed yet");
 const dev=c.experiments.find(e=>e.solutions),T=(c.experiments.find(e=>e.test)||{}).test,q=$("xtest");
 table("xsol",["Solution","Origin","Development RMS","Selection RMS"],dev?dev.solutions.map(r=>[code(r.solution),r.origin,num(r.development_rms),num(r.selection_rms)]):[],"No development yet");
 if(dev){const r=dev.model;$("xsol").append(el("div","dim",(r.proposals?r.proposals+" proposals from "+r.name+" on "+r.location+". ":"No model proposals. "+(r.reason||""))+(dev.rejected.length?" Rejected: "+dev.rejected.map(x=>x.solution+" ("+x.reason+")").join("; "):"")))}
 if(T){q.replaceChildren();const t=el("div");t.id="xt";q.append(el("div","big",nice(T.verdict)),el("div","","Recommended: "),t);q.children[1].append(code(T.recommended));
  table("xt",["Solution","RMS ("+T.unit+")","Without window noise","Largest error","CPU ms"],Object.entries(T.metrics).map(([n,v])=>{const s=el("div");s.append(code(n),el("div","dim",metname(T,n)));return[s,num(v.rms),num(v.rms_without_window_noise),num(v.max_error),num(v.cpu_ms,3)]}),"");
  const v=T.versus_incumbent;q.append(el("div","dim",T.targets+" withheld windows, "+nice(T.source)+" data. Selected against current: RMS ratio "+v.ratio+", 95 % interval "+v.low+" to "+v.high+". Rest is assumed. Not a localization accuracy."))}else q.replaceChildren(el("div","dim","No final test yet"));
 table("xexp",["#","Step","Status","Result"],c.experiments.map(e=>[e.id,nice(e.tool)+" ("+nice(e.quantity)+")",nice(e.status),e.summary+(e.duration_s!=null?" · "+e.duration_s+" s":"")+(e.location?" · "+e.location:"")]),"No experiments yet");
 table("xmem",["When","Kind","Finding","Basis"],c.findings.map(f=>[new Date(f.utc).toLocaleString(),f.kind,f.statement,f.validated?"tested":"observation"]),"Nothing recorded yet");
 table("xev",["Time","Objective","What and why"],c.events.map(e=>[time(e.utc),e.goal_id,e.kind+" ("+nice(e.source)+"): "+e.detail]),"No activity yet")
}
let requestId=null;
function activity(d){
 const a=d.activity,y=d.system||{};$("activity").hidden=!a;if(!a)return;
 if(requestId!==a.id)$("notice").textContent="";
 requestId=a.id;$("stage").textContent=a.stage;
 $("elapsed").textContent=(a.id?"Elapsed ":"Last operation ")+a.elapsed.toFixed(1)+" s";
 $("usage").textContent=["CPU "+(y.cpu_pct??"–")+"%",(y.mem_available_MiB??"–")+" MiB available",
   (y.temp_C?.toFixed(1)??"–")+" °C",a.model_mib==null?"Model offline":"Model "+a.model_mib+" MiB"].join(" · ");
 $("cancel").disabled=!requestId||a.cancelling;
 $("busy").textContent=a.id?"Working":"Idle";$("busy").className="st "+(a.id?"warn":"none");
}
$("cancel").onclick=async()=>{
 const id=requestId;if(!id)return;$("cancel").disabled=true;
 try{const r=await fetch("/api/cancel",{method:"POST",headers:{"X-Operation":id},signal:AbortSignal.timeout(4000)});
 if(id===requestId)$("notice").textContent=r.ok?"Cancelling…":"Operation no longer active";
 }catch{ $("notice").textContent="Could not confirm cancellation"; }
};
async function tick(){try{const r=await fetch("/api/state",{cache:"no-store",signal:AbortSignal.timeout(5000)});if(!r.ok)throw 0;const d=await r.json();draw(d);activity(d);missions(d);engineering(d);$("off").style.display="none"}catch(e){missionButtons().forEach(b=>b.disabled=true);$("cancel").disabled=true;$("off").style.display="block"}setTimeout(tick,requestId?750:1500)}tick();
</script></body></html>
"""


class System:
    """CPU load between reads, memory and temperature, straight from /proc and /sys."""

    def __init__(self):
        self.last, self.lock = None, threading.Lock()

    def read(self):
        out = {"cpu_pct": None, "mem_available_MiB": None, "mem_total_MiB": None, "temp_C": None}
        try:
            t = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
            now = (sum(t), t[3] + t[4])
            with self.lock:
                last, self.last = self.last, now
            if last and now[0] > last[0]:
                out["cpu_pct"] = round(100 * (1 - (now[1] - last[1]) / (now[0] - last[0])))
            mem = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
            out["mem_available_MiB"] = int(mem["MemAvailable"].split()[0]) // 1024
            out["mem_total_MiB"] = int(mem["MemTotal"].split()[0]) // 1024
            out["temp_C"] = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
        except (OSError, KeyError, ValueError):
            pass
        return out


def serve(live, memory, port):
    system = System()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            # A foreign Host header means another site resolved its name to this address.
            if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
                return self.reply(403, "text/plain", b"forbidden")
            if self.path == "/" and getattr(live,"assistant",False):
                return self.reply(200, "text/html; charset=utf-8", (Path(__file__).resolve().parents[1] / "console.html").read_bytes())
            if self.path in ("/", "/classic"):
                return self.reply(200, "text/html; charset=utf-8", PAGE.encode("utf8"))
            if self.path == "/api/state":
                state = {**live.snapshot(), "history": memory.history(15),
                         "environments": memory.environment_history(), "system": system.read(), "pid": os.getpid()}
                if state.get("core") and getattr(live, "pc", None):
                    state["core"]["pc"] = live.pc()
                control = getattr(live, "control", None)
                if control:
                    state["activity"] = control.snapshot()
                return self.reply(200, "application/json", json.dumps(state, default=str).encode("utf8"))
            return self.reply(404, "text/plain", b"not found")

        def do_POST(self):
            control = getattr(live, "control", None)
            if not control or self.path not in ("/api/cancel", "/api/mission"):
                return self.reply(501, "text/plain", b"unsupported")
            host = self.headers.get("Host", "")
            token = self.headers.get("X-Operation")
            if (host.split(":")[0] not in ("127.0.0.1", "localhost") or not token
                    or self.headers.get("Origin") != "http://" + host):
                return self.reply(403, "text/plain", b"forbidden")
            if self.path == "/api/mission":
                if not control.submit(token, urllib.parse.unquote(self.headers.get("X-Mission") or "")):
                    return self.reply(409, "text/plain", b"refresh state")
                return self.reply(202, "text/plain", b"queued")
            if not control.cancel(token):
                return self.reply(409, "text/plain", b"inactive")
            return self.reply(202, "text/plain", b"cancelling")

        def reply(self, code, kind, body):
            self.send_response(code)
            for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                         ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                         ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                                                     "script-src 'unsafe-inline'; connect-src 'self'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
