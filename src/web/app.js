"use strict";

const $ = (id) => document.getElementById(id);
const format = (v, digits = 0) => v !== null && v !== undefined && Number.isFinite(Number(v)) ? Number(v).toLocaleString("zh-TW", {minimumFractionDigits:digits, maximumFractionDigits:digits}) : "—";
const formatTime = (s) => typeof s === "string" ? s.replace("T", " ") : "—";
const shortTime = (ms) => new Date(ms).toLocaleTimeString("zh-TW", {hour:"2-digit",minute:"2-digit",hour12:false});
let latestState = null;
let transportConnected = false;
let pollTimer = null;

function set(id, value) { $(id).textContent = value; }
function tag(id, label, tone = "neutral") { const el=$(id); el.textContent=label; el.className="tag "+tone; }
function connection(kind, label) { $("connection").className="connection "+kind; set("connection-text", label); }

const eventNames = {
  FAN_ON:"達門檻啟動",
  FAN_OFF:"達門檻停止",
  FAN_PREDICTED_ON:"預測提前啟動",
  VENTILATION_INEFFECTIVE:"換氣成效提醒"
};

function render(d) {
  latestState=d;
  $("demo-banner").hidden=!d.demo;
  if(d.demo) set("demo-banner","模擬資料模式："+(d.demo_scenario==="ineffective"?"換氣效果不足（風扇啟動後 CO₂ 仍上升）":"正常換氣（風扇啟動後 CO₂ 下降）")+"；非實體量測。");
  const s=d.latest,c=d.config;
  const isFresh=Boolean(d.fresh && transportConnected);
  if (!transportConnected) connection("offline","伺服器離線");
  else if (!s) connection("","等待取樣");
  else if (!isFresh) connection("stale","感測資料逾時");
  else connection("online", d.demo ? "模擬連線中" : "即時監控");
  $("warning").hidden=!s || isFresh;
  if (s && !isFresh) set("warning",transportConnected ? "目前未收到有效新資料，以下顯示最後一次取樣，不能視為即時狀態。" : "無法連線至 Raspberry Pi，以下是最後收到的資料。");
  set("updated",s ? "最後取樣："+formatTime(s.timestamp) : "等待感測資料");

  set("co2",format(s?.co2));
  set("temperature",format(s?.temperature,1));
  set("humidity",format(s?.humidity,1));
  let status="等待取樣";
  if(s && s.co2!==null) status=s.co2>=c.co2_high ? "已達啟動門檻" : s.co2<=c.co2_low ? "已達停止門檻" : "介於兩個控制門檻";
  set("co2-status",status);
  document.querySelector(".co2-card").classList.toggle("elevated",s?.co2!==null && s?.co2!==undefined && s.co2>=c.co2_high);
  set("fan",s ? (s.fan_on ? "運轉中" : "停止") : "—");
  $("fan-card").classList.toggle("running",Boolean(s?.fan_on && isFresh));
  set("fan-meta",s && !isFresh ? "最後已知狀態" : "GPIO 控制訊號（非轉速量測）");


  set(
  "control-mode",
  c.adaptive_enabled ? "自適應控制" : "固定門檻"
  );

  set(
    "baseline",
    c.baseline_co2 == null
      ? "未校正"
      : format(c.baseline_co2) + " ppm" +
        (c.baseline_warning ? "（偏高）" : "")
  );

  set("high",format(c.co2_high)+" ppm");set("low",format(c.co2_low)+" ppm");
  set("delay",format(c.control_delay)+" 秒");
  set("predict-enabled",c.prediction_enabled ? "已啟用" : "已停用");
  set("high-legend",format(c.co2_high)+" ppm 啟動門檻");set("low-legend",format(c.co2_low)+" ppm 停止門檻");
  renderVentilation(d,isFresh);
  renderPrediction(d,isFresh);
  renderAnalysis(d);
  renderEvents(d.events);
  drawChart();
}

const ventStatuses={
  collecting:["收集資料","neutral"],
  improving:["CO₂ 持續下降","good"],
  rising:["CO₂ 仍在上升","warn"],
  flat:["CO₂ 未明顯下降","warn"],
  uncertain:["趨勢不明","neutral"],
  target_reached:["已達停止門檻","good"]
};
const signed=(v,digits,unit)=>v==null?"—":(v>0?"+":"")+format(v,digits)+" "+unit;

function renderVentilation(d,fresh){
  const a=d.ventilation,c=d.config;
  $("vent-warning").hidden=true;
  set("vent-eta-label","預估達 "+format(c.co2_low)+" ppm");
  set("vent-before",a?signed(a.before_slope,1,"ppm/min"):"—");
  set("vent-after",a?signed(a.after_slope,1,"ppm/min"):"—");
  set("vent-change",a?signed(a.change_ppm,0,"ppm"):"—");
  set("vent-eta",fresh&&a?.active&&a.minutes_to_low!=null?(a.minutes_to_low===0?"已達門檻":format(a.minutes_to_low,1)+" 分鐘"):"—");
  if(!a){
    tag("vent-badge",fresh?"尚無紀錄":"等待有效資料");
    set("vent-phase","等待風扇啟動");
    set("vent-note","風扇啟動後先等待 "+c.ventilation_settle_seconds+" 秒，再累積至少 "+c.ventilation_min_span_seconds+" 秒有效資料。");
    return;
  }
  const [label,tone]=ventStatuses[a.status]||["未知","neutral"];
  tag("vent-badge",fresh?label:"資料逾時",fresh?tone:"warn");
  set("vent-phase",(a.active?"本輪換氣":"上次換氣紀錄")+" · 觀察 "+format(a.duration_seconds)+" 秒"+(a.interrupted?"（資料中斷後重新計算）":""));
  if(a.alerted){
    $("vent-warning").hidden=false;
    set("vent-warning",(fresh&&a.active&&["rising","flat"].includes(a.status)?"換氣成效不足：請檢查進排氣路徑、風扇及持續 CO₂ 來源。":"本輪觀察曾觸發換氣成效不足提醒。")+" 並非風扇故障判定。");
  }
  const details="換氣後 "+format(a.sample_count)+" 筆 / "+format(a.span_seconds)+" 秒 · R² "+format(a.after_r2,2)+"。";
  set("vent-note",details+(fresh?"依當前趨勢估算，並非保證到達時間；原本啟停規則不變。":"最後已知數值，不提供即時預估。"));
}

function renderPrediction(d,fresh) {
  const c=d.config,s=d.latest,last=d.events.find(e=>["FAN_ON","FAN_OFF","FAN_PREDICTED_ON"].includes(e.event));
  let p=s?.prediction;
  let past=false;
  if(s?.fan_on) {
    // Before-start prediction is evidence about the event, not the current ETA.
    p=last?.event==="FAN_PREDICTED_ON" ? last.prediction : null;
    past=Boolean(p);
  }
  if (!fresh) p=null;
  let eta="—",badge="等待資料",tone="neutral",note="風扇停止期間累積至少 "+c.prediction_min_span_seconds+" 秒、"+c.prediction_min_samples+" 筆資料才會計算。";
  if (s?.fan_on && !past) {badge="風扇運轉中";note="風扇運轉期間改由上方的換氣成效偵測估計停止門檻。";}
  if (!fresh && s){badge="資料逾時";note="等待有效的新取樣，暫不提供預測。";}
  if(p){
    if(past) {badge="啟動前紀錄";tone="good";note="此數值為提前啟動當下的估計，不代表風扇啟動後的實際結果。";}
    else if(!c.prediction_enabled){badge="僅計算趨勢";note="提前啟動功能已停用。";}
    else if(p.r_squared<c.prediction_min_r2 || p.slope_ppm_min<c.prediction_min_slope){badge="尚未達預測條件";note="上升速率或 R² 尚未達控制條件，預測值僅供參考。";}
    else {badge="趨勢已取得";tone="good";note="預估以現有上升趨勢持續為假設，並非保證。";}
    if(p.minutes_to_high===0) eta="已達門檻";
    else if(p.minutes_to_high!==null && p.minutes_to_high>0) eta=format(p.minutes_to_high,2)+" 分鐘";
    else eta="無上升預估";
  }
  set("eta-label",past ? "提前啟動前估計" : "預估到達 "+format(c.co2_high)+" ppm");
  set("eta",eta);tag("prediction-badge",badge,tone);
  set("slope",p?.slope_ppm_min!==null && p?.slope_ppm_min!==undefined ? (p.slope_ppm_min>0?"+":"")+format(p.slope_ppm_min,1)+" ppm/min":"—");
  set("r2",format(p?.r_squared,2));
  set("samples",p ? format(p.sample_count)+" 筆 / "+format(p.span_seconds,0)+" 秒" : "—");
  set("prediction-note",note);
}

function renderAnalysis(d){
  const a=d.analysis;
  if(!a){tag("analysis-badge","尚無事件");set("analysis","風扇狀態改變時，將由本機模型產生分析及通風建議。");set("analysis-meta","");return;}
  let title="分析中",tone="neutral",text="本機模型正在處理這次事件。";
  if(a.status==="ready"){title=d.demo?"模擬分析":"完成";tone="good";text=a.text;}
  else if(a.status==="unavailable"){title="分析失敗";tone="warn";text="未取得模型回覆。請檢查 Ollama 是否正常執行。";}
  else if(a.status==="queue_full"){title="佇列未接受";tone="warn";text="背景任務佇列目前未接受這次分析。";}
  tag("analysis-badge",title,tone);set("analysis",text);
  set("analysis-meta",formatTime(a.timestamp)+" · "+(eventNames[a.event]||a.event)+(a.elapsed_seconds!==null && a.elapsed_seconds!==undefined ? " · "+format(a.elapsed_seconds,2)+" 秒":""));
}

function renderEvents(events){
  const tbody=$("events");tbody.replaceChildren();
  if(!events.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=5;td.className="empty-cell";td.textContent="尚無控制與換氣事件";tr.append(td);tbody.append(tr);return;}
  for(const e of events){
    const tr=document.createElement("tr");
    const cells=[formatTime(e.timestamp),eventNames[e.event]||e.event,format(e.co2)+" ppm",e.fan_on?"運轉中":"停止",e.prediction?.minutes_to_high!==null && e.prediction?.minutes_to_high!==undefined ? format(e.prediction.minutes_to_high,2)+" 分鐘":"—"];
    cells.forEach((value,i)=>{const td=document.createElement("td");td.textContent=value;if(i===1)td.className="event-name"+(e.event==="FAN_PREDICTED_ON"?" predicted":"");tr.append(td);});tbody.append(tr);
  }
}

function drawChart(){
  const canvas=$("trend-chart"),d=latestState;
  if(!d)return;
  const box=canvas.getBoundingClientRect(),w=box.width,h=box.height;
  if(w<40||h<40)return;
  const ratio=window.devicePixelRatio||1;
  canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);
  const ctx=canvas.getContext("2d");
  ctx.scale(ratio,ratio);ctx.clearRect(0,0,w,h);
  const seconds=Number($("range").value);
  const last=d.history[d.history.length-1]?.time_ms;
  const points=d.history.filter(p=>last-p.time_ms<=seconds*1000 && Number.isFinite(p.co2));
  $("chart-empty").hidden=points.length>0;
  if(!points.length){set("chart-caption","本次監控工作階段");return;}
  set("chart-caption",points.length+" 筆取樣 · "+shortTime(points[0].time_ms)+" – "+shortTime(points[points.length-1].time_ms));
  const c=d.config;
  const left=w<440?43:54,right=17,top=14,bottom=38,pw=w-left-right,ph=h-top-bottom;
  const values=points.map(p=>p.co2).concat([c.co2_low,c.co2_high]);
  const min=Math.max(0,Math.min(...values)),max=Math.max(...values);
  const rawStep=Math.max(50,(max-min)/4);
  const magnitude=10**Math.floor(Math.log10(rawStep));
  const step=[1,2,2.5,5,10].map(x=>x*magnitude).find(x=>x>=rawStep)||magnitude*10;
  const yMin=Math.max(0,Math.floor((min-step*.18)/step)*step);
  const yMax=Math.max(yMin+step*4,Math.ceil((max+step*.18)/step)*step);
  const start=points[0].time_ms;
  const end=Math.max(start+1000,points[points.length-1].time_ms);
  const x=t=>left+(t-start)/(end-start)*pw;
  const y=v=>top+ph-(v-yMin)/(yMax-yMin)*ph;
  ctx.font="11px system-ui, sans-serif";
  ctx.textBaseline="middle";
  ctx.fillStyle="#edf7f4";
  for(let i=0;i<points.length-1;i++){
    if(points[i].fan_on){
      const x1=x(points[i].time_ms),x2=x(points[i+1].time_ms);
      ctx.fillRect(x1,top,Math.max(1,x2-x1),ph);
    }
  }
  for(let v=yMin;v<=yMax+0.00001;v+=step){
    ctx.strokeStyle="#e3eaeb"; ctx.lineWidth=1;
    ctx.beginPath();ctx.moveTo(left,y(v));ctx.lineTo(w-right,y(v));ctx.stroke();
    ctx.fillStyle="#6b8187";ctx.textAlign="right";ctx.fillText(Math.round(v).toLocaleString("zh-TW"),left-7,y(v));
  }
  for(const [v,color] of [[c.co2_high,"#be762f"],[c.co2_low,"#668499"]]){
    ctx.strokeStyle=color;ctx.lineWidth=1.2;ctx.setLineDash([5,4]);
    ctx.beginPath();ctx.moveTo(left,y(v));ctx.lineTo(w-right,y(v));ctx.stroke();
  }
  ctx.setLineDash([]);ctx.strokeStyle="#16776d";ctx.lineWidth=2.8;ctx.lineJoin="round";
  ctx.beginPath();
  points.forEach((p,i)=>{
    const gap=i>0 && (p.time_ms-points[i-1].time_ms)>c.sensor_timeout*1000;
    if(i===0||gap)ctx.moveTo(x(p.time_ms),y(p.co2));else ctx.lineTo(x(p.time_ms),y(p.co2));
  });
  ctx.stroke();
  const current=points[points.length-1];
  ctx.fillStyle="#16776d";ctx.beginPath();ctx.arc(x(current.time_ms),y(current.co2),3.5,0,2*Math.PI);ctx.fill();
  ctx.fillStyle="#6b8187";ctx.textBaseline="top";
  const xticks=w<420?3:5;
  for(let i=0;i<xticks;i++){
    const t=start+(end-start)*i/(xticks-1);ctx.textAlign=i===0?"left":i===xticks-1?"right":"center";ctx.fillText(shortTime(t),x(t),top+ph+12);
  }
  canvas.setAttribute("aria-label","最近 "+points.length+" 筆 CO₂ 濃度趨勢，最新 "+format(current.co2)+" ppm。");
}

async function poll(){
  const ctl=new AbortController(),timeout=setTimeout(()=>ctl.abort(),4500);
  try{
    const response=await fetch("/api/status",{cache:"no-store",signal:ctl.signal});
    if(!response.ok)throw Error("HTTP "+response.status);
    const data=await response.json();
    transportConnected=true;render(data);
  }catch(error){
    transportConnected=false;
    if(latestState)render(latestState);else connection("offline","無法連線");
  }finally{
    clearTimeout(timeout);pollTimer=setTimeout(poll,2000);
  }
}

$("range").addEventListener("change",drawChart);
new ResizeObserver(drawChart).observe($("trend-chart"));
poll();
