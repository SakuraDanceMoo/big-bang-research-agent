const $=id=>document.getElementById(id);
const labels={review:"文献综述",analysis:"统计分析",paper:"数据到论文",revision:"图表修订",compile:"稿件编译"};
const status={queued:"排队",running:"执行中",done:"完成",completed:"完成",failed:"失败",blocked:"上游失败"};
const state={project:localStorage.getItem("research-project"),tab:"tasks",runs:[],detail:null,marks:[],runPinned:false,preferredModel:localStorage.getItem("research-model")||""};
const h=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const button=(txt,name,id="",cls="outlined")=>'<button type="button" class="'+cls+'" data-action="'+name+'" data-key="'+h(id)+'">'+h(txt)+'</button>';
const badge=x=>'<span class="badge '+x+'">'+(status[x]||x)+'</span>';
const url=p=>"/api/artifacts/"+p;
const file=(id,page)=>"/api/sources/"+id+"/file"+(page?"#page="+page:"");
const link=(label,target)=>target?'<a target="_blank" rel="noopener" href="'+h(target)+'">'+h(label)+'</a>':"";
const links=items=>'<div class="bar artifact-bar">'+items.map(([label,p])=>link(label,p&&url(p))).join("")+'</div>';
const field=(label,name,attrs="")=>'<label>'+label+'<input name="'+name+'" '+attrs+'></label>';
const area=(label,name,attrs="")=>'<label>'+label+'<textarea name="'+name+'" '+attrs+'></textarea></label>';
const select=(label,name,values)=>'<label>'+label+'<select name="'+name+'">'+values.map(([key,name])=>'<option value="'+h(key)+'">'+h(name)+'</option>').join("")+'</select></label>';
const check=(label,name,attrs="")=>'<label class="check"><input type="checkbox" name="'+name+'" '+attrs+'>'+label+'</label>';
const panel=(title,body)=>'<section class="panel"><h2>'+title+'</h2>'+body+'</section>';
const time=t=>new Date(t*1000).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"});
const tell=(text="")=>{$("status").textContent=text;};
const task=id=>state.detail?.tasks.find(t=>t.id===id);
const workflows = [
  {id:"review", icon:"book", title:"文献综述", description:"检索、精读并核对引用，生成带出处的综述。"},
  {id:"analysis", icon:"chart", title:"统计与绘图", description:"运行统计分析，审阅图表并保存可复现的版本。"},
  {id:"paper", icon:"page", title:"数据到论文", description:"汇合文献与数据结果，生成可编辑的 LaTeX 初稿。"},
];
const projectViews = {
  library: {title:"文献与数据", action:"导入和查看课题的文献与数据"},
  figures: {title:"图表审阅", action:"查看和修订课题的图表"},
  manuscript: {title:"LaTeX 稿件", action:"编辑和编译课题的 LaTeX 稿件"},
  browser: {title:"云端浏览器", action:"使用课题的云端浏览器"},
};

function onboarding() {
  const cards = workflows.map(({id, icon, title, description}) => `
    <button type="button" class="workflow-card" data-action="new" data-key="${id}">
      <span class="workflow-icon"><span class="icon icon-${icon}" aria-hidden="true"></span></span>
      <span class="workflow-arrow" aria-hidden="true">↗</span>
      <strong>${title}</strong>
      <span class="workflow-description">${description}</span>
    </button>`).join("");
  return `
    <section class="welcome">
      <div class="orbital" aria-hidden="true">
        <span class="orbital-ring"></span><span class="orbital-ring"></span><span class="orbital-ring"></span>
        <span class="orbital-center"></span>
      </div>
      <div class="welcome-copy">
        <h1>建立你的<br>第一个课题</h1>
        <p>在一个课题里管理文献和数据，<wbr>追踪从研究问题到论文初稿的每一步。</p>
        <button type="button" class="welcome-action" data-action="new"><span aria-hidden="true">＋</span> 新建课题</button>
      </div>
    </section>
    <section class="workflows">
      <h2>研究工作流</h2>
      <div class="workflow-grid">${cards}</div>
    </section>`;
}

function modal(html){$("modal-body").innerHTML=html;if(!$("modal").open)$("modal").showModal();}
async function api(path,data){
  const options=data===undefined?{}:{method:"POST",body:data instanceof FormData?data:JSON.stringify(data),
    headers:data instanceof FormData?{}:{"Content-Type":"application/json"}};
  const response=await fetch("/api"+path,options);
  if(!response.ok){let msg;try{msg=(await response.json()).detail;}catch{}throw Error(typeof msg==="string"?msg:"请求失败 · "+response.status);}
  return response.json();
}
async function load(path,type="json"){const r=await fetch(url(path));if(!r.ok)throw Error("产物读取失败");return r[type]();}
async function sync(force=false){
  if(state.loading&&!force)return;
  const generation=state.generation=(state.generation||0)+1;
  state.loading=true;
  try{
    const work=await api("/state");
    const project=work.projects.some(p=>p.id===state.project)?state.project:work.projects[0]?.id;
    const context=project?await api("/projects/"+project):null;
    const id=state.runPinned&&context?.runs.some(r=>r.id===state.run)
      ? state.run : context?.runs[0]?.id;
    const detail=id?await api("/runs/"+id):null;
    if(generation!==state.generation)return;
    Object.assign(state,{work,project,context,run:id,detail});
    chrome();
    if(force||!state.rendered)await render();
    else if(state.tab==="tasks")updateTasks();
    else if(state.tab==="browser"&&state.follow&&state.project){
      const frame=await api("/projects/"+state.project+"/browser/frame?updated="+(state.frame?.updated||0));
      if(frame&&state.follow&&state.tab==="browser")showFrame(frame);
    }
  } catch(e){tell(e.message);}
  finally{if(generation===state.generation)state.loading=false;}
}
function chrome(){
  const project=state.context?.project;
  $("workspace-location").textContent=project?"工作台 / 课题空间":"工作台";
  $("title").hidden=!project;
  $("title").textContent=project?.title||"";
  $("question").hidden=!project?.question;
  $("question").textContent=project?.question||"";
  $("service").textContent=state.work.models.length?state.work.models.length+" 个模型可用":"工作台已连接";
  $("notice-count").textContent=state.work.notices.length||"";
  $("projects").innerHTML=state.work.projects.map(p=>button(p.title,"project",p.id,p.id===state.project?"active":"")).join("");
  const picker=$("model-choice");
  const hasModels=state.work.models.length>0;
  picker.disabled=!hasModels;
  picker.innerHTML=hasModels
    ? state.work.models.map(m=>'<option value="'+h(m.model)+'">'+h(m.name)+'</option>').join("")
    : '<option value="">未配置模型</option>';
  const selected=state.work.models.some(m=>m.model===state.preferredModel)
    ? state.preferredModel : state.work.default_model||state.work.models[0]?.model||"";
  picker.value=selected;
  state.preferredModel=selected;
  if(selected)localStorage.setItem("research-model",selected);
  document.querySelectorAll("[data-tab]").forEach(el=>{
    const active=el.dataset.tab===state.tab;
    el.classList.toggle("active",active);
    if(active)el.setAttribute("aria-current","page");
    else el.removeAttribute("aria-current");
  });
}
async function render(){
  state.rendered=true;
  const view=$("view");
  if(!state.context){
    const section=projectViews[state.tab];
    view.innerHTML=section
      ? panel(section.title,'<p>创建课题后即可'+section.action+'。</p>'+button("新建课题","new","","form-action"))
      : onboarding();
    return;
  }
  if(state.tab==="tasks"){
    view.innerHTML='<div class="two"><div id="task-main"></div><div>'+panel("启动任务",jobForm())+panel("运行历史",'<div id="runs"></div>')+'</div></div>';
    if(state.workflow)$("run-form").elements.kind.value=state.workflow;
    $("run-form").elements.model.value=state.preferredModel;
    updateTasks();
  }
  if(state.tab==="library")view.innerHTML=library();
  if(state.tab==="figures")await figures();
  if(state.tab==="manuscript")await papers();
  if(state.tab==="browser"){
    view.innerHTML=panel("云端浏览器",'<form id="browse-form" class="bar">'+field("公开论文页面","url",'type="url" required placeholder="https://arxiv.org/abs/…"')+'<button>打开</button>'+
      button("返回","browser","back")+button("向上","browser","up")+button("向下","browser","down")+button("跟随智能体","follow")+'</form><p id="frame-title" class="muted"></p><img id="frame" class="browser-screen" alt="Chromium 屏幕" hidden>');
    if(state.frame)showFrame(state.frame);
  }
}
function jobForm(){
  const datasets=state.context.sources.filter(s=>s.kind==="data");
  return '<form id="run-form" class="form">'+select("工作流","kind",Object.entries(labels).slice(0,3))+area("研究问题","question",'rows=2 placeholder="'+h(state.context.project.question||state.context.project.title)+'"')+
    '<div class="compact">'+field("目标全文数","target","type=number min=1 max=100 value=20")+
    select("原始数据","dataset",[["","选择数据"],...datasets.map(x=>[x.id,x.name])])+field("结果字段","variable",'placeholder="可自动检测"')+field("分组字段","group",'placeholder="可留空"')+
    select("统计方法","method",[["descriptive","描述统计"],["welch","Welch t 检验"]])+select("版式","template",[["article","单栏"],["two-column","双栏"]])+'</div>'+
    select("运行模型","model",state.work.models.length
      ? state.work.models.map(m=>[m.model,m.name])
      : [["","未配置模型"]])+
    check("网上检索与核验","online","checked")+check("使用已配置的模型","use_models",state.work.models.length?"checked":"disabled")+
    (state.work.ssh?check("在课题组 SSH 主机运行统计","remote"):"")+
    (state.work.gpu?check("在课题组运行预注册的 GPU 作业","gpu"):"")+'<button class="form-action">开始运行</button></form>';
}
function updateTasks(){
  if(!$("task-main"))return;
  $("runs").innerHTML=state.context.runs.map(r=>{
    const detail=r.kind==="review"?" · 目标 "+r.spec.target+" 篇":"";
    const current=r.id===state.run?" current-run":"";
    return '<div class="row'+current+'">'+button(labels[r.kind]+detail,"run",r.id)+
      '<small>'+time(r.created)+'</small>'+badge(r.status)+'</div>';
  }).join("")||"<p>暂无运行</p>";
  const details=state.detail;
  if(!details){$("task-main").innerHTML=panel("任务总览",'<p>先上传资料，再选择要运行的工作流。</p>'+button("上传资料","tab","library"));return;}
  const nodes=Object.fromEntries(details.tasks.map(t=>[t.id,t]));
  const depths=new Map();
  const depth=task=>{
    if(!depths.has(task.id))depths.set(task.id,task.deps.length?1+Math.max(...task.deps.map(key=>depth(nodes[key]))):0);
    return depths.get(task.id);
  };
  const stages=new Map();
  for(const t of details.tasks.filter(t=>t.kind!=="read")) {
    const level=depth(t);
    stages.set(level,[...(stages.get(level)||[]),'<a class="badge '+t.status+'" href="#node-'+t.id+'">'+h(t.label)+'</a>']);
  }
  const graph=[...stages.entries()].sort(([a],[b])=>a-b).map(([,links])=>'<div class="list">'+links.join("")+'</div>').join("");
  $("task-main").innerHTML=panel(labels[details.run.kind]||"任务",'<div class="bar">'+badge(details.run.status)+graph+'</div><div class="list">'+details.tasks.map(t=>{
    const options=[["markdown","综述与出处","review"],["card","精读档案","card"],["search_log","检索记录","search"],["plot","图表审阅","figure"],["tex","打开稿件","paper"]].filter(([key])=>t.output?.[key]);
    return '<div class="node '+t.status+'" id="node-'+t.id+'"><div class="bar spread"><b>'+h(t.label)+'</b>'+badge(t.status)+'</div>'+
      (t.deps.length?'<small>依赖 '+h(t.deps.slice(0,4).map(id=>nodes[id]?.label).join("、"))+(t.deps.length>4?" 等 "+t.deps.length+" 项":"")+'</small>':"")+
      (t.error?'<p class="muted">'+h(t.error)+'</p>':"")+'<div class="bar">'+options.map(([,name,action])=>button(name,action,t.id)).join("")+'</div>'+
      (t.kind==="compute"&&t.output?links([["计算产物",t.output.gpu_result],["运行日志",t.output.gpu_log],["输入指纹",t.output.gpu_input]]):"")+'</div>';
  }).join("")+'</div>')+panel("执行记录",'<ol class="timeline">'+details.events.slice().reverse().map(e=>'<li><time>'+time(e.created)+'</time><span>'+h(e.message)+'</span></li>').join("")+'</ol>');
}
function library(){
  return panel("导入文献与数据",'<form id="upload-form" class="bar">'+field("PDF、SAV、ZSAV 或 CSV","files",'type="file" multiple required accept=".pdf,.sav,.zsav,.csv"')+'<button>上传</button></form>')+
    panel("课题资料库",'<input id="filter" aria-label="过滤资料" placeholder="搜索文件名或 DOI">'+state.context.sources.map(s=>'<div class="row" data-source="'+h((s.name+" "+(s.meta?.doi||"")+" "+(s.reading?.title||"")).toLowerCase())+'"><div>'+link(s.reading?.title||s.meta?.title||s.name,file(s.id))+'<br><small>'+h(s.kind==="data"?"原始数据":s.kind==="supplement"?"补充材料":"论文 PDF")+' · '+h(s.meta?.doi||s.sha.slice(0,12))+'</small></div>'+(s.reading?button("精读档案","library-card",s.id):"")+'</div>').join(""));
}
function history(kind){
  const modes=kind==="figure"?["analysis","paper","revision"]:["paper","compile"];
  const runs=state.context.runs.filter(r=>r.status==="completed"&&modes.includes(r.kind));
  return runs.length?panel("版本历史",'<div class="bar">'+runs.map(r=>button(labels[r.kind]+" "+time(r.created),"history-"+kind,r.id)).join("")+'</div>'):"";
}
async function figures(){
  const item=state.figure||state.detail?.tasks.find(t=>t.output?.plot);
  $("view").innerHTML=history("figure");
  if(!item){$("view").insertAdjacentHTML("beforeend",panel("图表审阅","<p>完成统计任务后，可在这里圈点、修订和重放。</p>"));return;}
  const a=await load(item.output.analysis);
  if(state.tab!=="figures")return;
  state.figure=item;state.analysis=a;
  $("view").insertAdjacentHTML("beforeend",'<div class="two">'+panel("图表审阅",'<div class="plot"><img id="plot" src="'+url(item.output.plot)+'" alt="观测值与组均值"><canvas aria-label="圈点标注" id="ink"></canvas></div>'+
    links([["PNG",item.output.plot],["PDF",item.output.plot_pdf],["版本快照",item.output.snapshot]])+
    '<form id="revision-form" class="form">'+check("点击散点查原始记录","inspect")+area("修订说明","note",'required rows="2" placeholder="例如把图例移到右上角，放大散点"')+
    '<div class="bar"><button>生成新版本</button>'+button("清除圈点","clear")+button("重放本版本","replay")+'</div></form>')+
    panel("数据出处",link(a.name,file(a.source))+'<p>纳入 '+a.analyzed+' / '+a.total+' 个观测</p>'+a.summary.map(r=>'<div class="row"><span>'+h(r.label)+' · 均值 '+r.mean.toPrecision(5)+'</span>'+button(r.evidence,"point",r.evidence)+'</div>').join("")+
      (a.test?'<p>Welch 检验 p = '+a.test.p.toPrecision(5)+'</p>':"")+'<pre>'+h(a.sha256)+'</pre>')+'</div>');
  ink();
}
function ink(){
  const canvas=$("ink");if(!canvas)return;
  let line;
  const context=canvas.getContext("2d");
  function redraw(){canvas.width=canvas.clientWidth;canvas.height=canvas.clientHeight;context.strokeStyle="#cb5026";context.lineWidth=3;context.lineCap="round";
    for(const points of state.marks){context.beginPath();points.forEach(([x,y],i)=>context[i?"lineTo":"moveTo"](x*canvas.width,y*canvas.height));context.stroke();}}
  function xy(e){const r=canvas.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))];}
  canvas.onpointerdown=e=>{
    const [x,y]=xy(e);
    if($("revision-form").elements.inspect.checked){
      const radius=Math.pow(14,2);
      const point=(state.analysis.points||[]).reduce((best,p)=>{
        const distance=((x-p.x)*canvas.clientWidth)**2+((y-p.y)*canvas.clientHeight)**2;
        return distance<best.distance?{distance,p}:best;
      },{distance:radius}).p;
      if(!point){tell("请点击图中的原始观测散点");return;}
      modal('<h2>原始观测 '+h(point.record)+'</h2>'+link(state.analysis.name,file(state.analysis.source))+
        '<p>字段 '+h(state.analysis.variable)+' · 数值 '+h(point.value)+' · '+h(point.evidence)+'</p>');
      return;
    }
    if(state.marks.length>=8)return;canvas.setPointerCapture(e.pointerId);line=[[x,y]];state.marks.push(line);
  };
  canvas.onpointermove=e=>{if(line&&line.length<500){line.push(xy(e));redraw();}};
  canvas.onpointerup=canvas.onpointercancel=()=>{line=null;};
  $("plot").onload=redraw;redraw();
}
async function papers(){
  const p=state.paper||state.detail?.tasks.find(t=>t.kind==="compile"&&t.output?.pdf)||state.detail?.tasks.find(t=>t.kind==="draft"&&t.output?.tex);
  $("view").innerHTML=history("paper");
  if(!p){$("view").insertAdjacentHTML("beforeend",panel("LaTeX 工作台","<p>完成数据到论文任务后，可在这里编辑和编译。</p>"));return;}
  const source=await load(p.output.tex,"text");
  if(state.tab!=="manuscript")return;
  state.paper=p;
  $("view").insertAdjacentHTML("beforeend",panel("LaTeX 工作台",links([["源码",p.output.tex],["PDF",p.output.pdf],["出处索引",p.output.provenance],["SyncTeX",p.output.synctex],["日志",p.output.log]])+
    '<form class="form" id="compile-form"><div class="bar">'+select("版式","template",[["article","单栏"],["two-column","双栏"]])+check("停顿后自动编译","auto")+'<button>编译新版本</button></div>'+
    '<div class="two equal">'+area("LaTeX 源码","latex",'class="editor" spellcheck="false" required')+'<iframe title="稿件 PDF" '+(p.output.pdf?'src="'+url(p.output.pdf)+'"':"")+'></iframe></div></form>'));
  const form=$("compile-form");
  form.elements.latex.value=source;
  if(source.split("\n",1)[0].includes("twocolumn"))form.elements.template.value="two-column";
  let timer;form.elements.latex.oninput=()=>{clearTimeout(timer);if(form.elements.auto.checked)timer=setTimeout(()=>form.requestSubmit(),2200);};
}
function showFrame(frame){state.frame=frame;if(!$("frame"))return;$("frame").hidden=false;$("frame").src="data:image/png;base64,"+frame.screen;$("frame-title").textContent=frame.title+" · "+frame.url;}
async function operateBrowser(action,extra={}){
  state.follow=false;
  showFrame(await api("/projects/"+state.project+"/browser",{action,...extra}));
}
async function inspectReview(item){
  const r=await load(item.output.review);
  state.evidence=r.evidence;state.reviewTask=item;
  modal('<h2>综述初稿</h2>'+links([["研究报告",item.output.markdown],["诚信核验",item.output.audit],
    ["实验方案",item.output.protocol],["预实验记录",item.output.pilot_csv],["复现脚本",item.output.pilot_code]])+
    '<p>已读 '+r.cards.length+' 篇 · 全文缺口 '+item.output.missing+'</p>'+
    r.claims.map(c=>'<div class="claim">'+h(c.text)+' '+c.ids.map(k=>button(k,"evidence",k,"evidence")).join("")+'<br><small>'+h(c.verification)+(c.model_audit?" · "+h(c.model_audit.verdict):"")+'</small></div>').join(""));
}
async function inspectCard(path){
  const card=await load(path);
  modal('<h2>'+h(card.title)+'</h2><p>解析 '+card.text_pages+' / '+card.pages+' 页 · '+h(card.mode.join("、"))+'</p>'+
    card.notes.map(n=>'<div class="claim">'+link("第 "+n.page+" 页",file(card.id,n.page))+' · '+h(n.category)+
      '<p>'+h(n.note)+'</p><blockquote>'+h(n.quote)+'</blockquote></div>').join(""));
}
async function selectTab(name){state.tab=name;chrome();await render();}
async function jump(id){state.run=id;state.runPinned=true;state.tab="tasks";await sync(true);}
async function guard(fn){try{await fn();}catch(e){tell(e.message);if($("modal").open){const p=document.createElement("p");p.textContent=e.message;$("modal-body").append(p);}}}
document.addEventListener("click",e=>guard(async()=>{
  const el=e.target.closest("button");const action=el?.dataset.action,key=el?.dataset.key;
  if(e.target.id==="frame"&&!state.follow){const r=e.target.getBoundingClientRect();await operateBrowser("click",{x:(e.clientX-r.left)*1120/r.width,y:(e.clientY-r.top)*720/r.height});return;}
  if(!el)return;
  tell();
  if(el.id==="new-project"||action==="new"){
    const workflow=workflows.find(item=>item.id===key);
    const title=workflow?"新建课题 · "+workflow.title:"新建课题";
    modal('<h2>'+title+'</h2><form class="form" id="project-form" data-workflow="'+(workflow?.id||"")+'">'+
      field("课题名","title","required maxlength=120")+area("研究问题","question","rows=3")+'<button class="form-action">创建</button></form>');
  }
  if(el.id==="inbox")modal('<h2>任务通知</h2>'+(state.work?.notices.map(n=>'<div class="row">'+button(labels[n.kind],"notice",n.project+"/"+n.run)+badge(n.status)+'</div>').join("")||"<p>暂无通知</p>"));
  if(el.dataset.tab||action==="tab")await selectTab(el.dataset.tab||key);
  if(action==="project"||action==="notice"){
    const [project,run]=key.split("/");Object.assign(state,{project,run,figure:null,paper:null,frame:null,workflow:null,marks:[],tab:"tasks"});localStorage.setItem("research-project",project);
    $("modal").close();await sync(true);
  }
  if(action==="run")await jump(key);
  if(action==="review")await inspectReview(task(key));
  if(action==="back-review")await inspectReview(state.reviewTask);
  if(action==="evidence"){
    const x=state.evidence[key];modal('<h2>'+h(x.title)+'</h2>'+link("打开原始 PDF 第 "+x.page+" 页",file(x.id,x.page))+'<blockquote>'+h(x.quote)+'</blockquote><pre>'+h(x.sha256)+'</pre>'+button("返回综述","back-review"));
  }
  if(action==="search"){
    const x=await load(task(key).output.search_log);modal('<h2>检索记录</h2><p>目标 '+x.target+' · 纳入 '+x.included+' · 尚缺 '+x.missing+'</p>'+x.attempts.map(a=>'<div class="row">'+h(a.candidate.title)+' · '+h(a.status)+link("浏览器截图",a.screen&&url(a.screen))+'</div>').join(""));
  }
  if(action==="card")await inspectCard(task(key).output.card);
  if(action==="library-card")await inspectCard(state.context.sources.find(s=>s.id===key).reading.card);
  if(action==="figure"){state.figure=task(key);state.marks=[];await selectTab("figures");}
  if(action==="paper"){state.paper=task(key);await selectTab("manuscript");}
  if(action?.startsWith("history-")){
    const run=await api("/runs/"+key);
    if(action==="history-figure"){state.figure=run.tasks.find(t=>t.output?.plot);state.marks=[];await selectTab("figures");}
    else {state.paper=run.tasks.find(t=>t.kind==="compile"&&t.output?.tex);await selectTab("manuscript");}
  }
  if(action==="point"){const record=state.analysis.observations.find(x=>x.evidence===key);modal('<h2>数据出处 '+h(key)+'</h2>'+link(state.analysis.name,file(state.analysis.source))+'<p>变量 '+h(record.column)+'</p><pre>'+h(JSON.stringify(record.observations,null,2))+'</pre>');}
  if(action==="clear"){state.marks=[];ink();}
  if(action==="replay"){const r=await api("/tasks/"+state.figure.id+"/revision",{});await jump(r.id);}
  if(action==="browser")await operateBrowser(key==="back"?"back":"scroll",{delta:key==="up"?-470:470});
  if(action==="follow"){state.follow=true;state.frame=null;const fr=await api("/projects/"+state.project+"/browser/frame");if(fr)showFrame(fr);else tell("等待智能体访问文献页面");}
}));
document.addEventListener("input",e=>{if(e.target.id==="filter")document.querySelectorAll("[data-source]").forEach(x=>{x.style.display=x.dataset.source.includes(e.target.value.toLowerCase())?"":"none";});});
document.addEventListener("change",e=>{
  if(e.target.id==="model-choice"){
    state.preferredModel=e.target.value;
    if(state.preferredModel)localStorage.setItem("research-model",state.preferredModel);
    const runModel=document.querySelector('#run-form select[name="model"]');
    if(runModel)runModel.value=state.preferredModel;
  }
});
document.addEventListener("submit",e=>{
  if(e.target.method==="dialog")return;
  e.preventDefault();
  const form=e.target, values=Object.fromEntries(new FormData(form));
  guard(async()=>{
    tell();
    if(form.id==="project-form"){
      const p=await api("/projects",values);
      $("modal").close();
      Object.assign(state,{project:p.id,run:null,figure:null,paper:null,frame:null,marks:[],workflow:form.dataset.workflow,tab:"library"});
      localStorage.setItem("research-project",p.id);
      await sync(true);
    }else if(form.id==="upload-form"){await api("/projects/"+state.project+"/sources",new FormData(form));await sync(true);tell("已导入原始文件");}
    else if(form.id==="run-form"){
      for(const k of ["online","use_models","remote","gpu"])values[k]=Boolean(values[k]);
      values.model=values.model||null;
      for(const k of ["dataset","variable","group"])values[k]=values[k]||null;
      values.target=Number(values.target);const run=await api("/projects/"+state.project+"/runs",values);state.workflow=null;await jump(run.id);
    }else if(form.id==="revision-form"){
      const run=await api("/tasks/"+state.figure.id+"/revision",{note:values.note,marks:state.marks,use_models:state.work.models.length>0});await jump(run.id);
    }else if(form.id==="compile-form"){
      const r=await api("/tasks/"+state.paper.id+"/compile",{latex:values.latex,template:values.template});
      if(!values.auto){await jump(r.id);return;}
      tell("已排队编译");
      for(let i=0;i<140&&form.isConnected;i++){
        await new Promise(resolve=>setTimeout(resolve,1700));const job=await api("/runs/"+r.id);
        if(job.run.status==="failed"){tell(job.tasks[0].error||"编译失败");break;}
        if(job.run.status==="completed"){
          if(form.isConnected&&form.elements.latex.value===values.latex&&form.elements.template.value===values.template){state.paper=job.tasks[0];form.querySelector("iframe").src=url(state.paper.output.pdf);tell("编译成功");}break;
        }
      }
    }else if(form.id==="browse-form")await operateBrowser("open",{url:values.url});
  });
});
sync(true);setInterval(sync,3000);
