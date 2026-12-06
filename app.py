import asyncio
import base64
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from integrations import attach, launch, models, public_url
from literature import paper_card
from manuscript import TEMPLATES
from store import ROOT, create_run, file_path, init, one, register, rows, tx, uid


@asynccontextmanager
async def lifespan(app):
    init()
    app.state.browser_lock = asyncio.Lock()
    app.state.pages = {}
    try:
        yield
    finally:
        if getattr(app.state,"browser",None):
            await app.state.browser.close()
            await app.state.playwright.stop()

app = FastAPI(title="Big Bang · 科研工作台",lifespan=lifespan)
app.mount("/static",StaticFiles(directory=ROOT/"web"),name="static")

@app.middleware("http")
async def auth(request, call_next):
    password = os.environ.get("RESEARCH_PASSWORD")
    if password:
        expected = "Basic " + base64.b64encode(("research:"+password).encode()).decode()
        if not secrets.compare_digest(request.headers.get("authorization","").encode(), expected.encode()):
            return Response(status_code=401, headers={"WWW-Authenticate":'Basic realm="Research Workbench"'})
    elif request.client and request.client.host not in {"127.0.0.1","::1","testclient"}:
        return Response(status_code=403)
    if request.method not in {"GET","HEAD","OPTIONS"} and request.headers.get("origin"):
        from urllib.parse import urlsplit
        if urlsplit(request.headers["origin"]).netloc != request.headers.get("host"):
            return Response(status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options","nosniff")
    return response

@app.get("/")
def home():
    return FileResponse(ROOT/"web"/"index.html")

class Project(BaseModel):
    title: str = Field(min_length=1,max_length=120)
    question: str = Field(default="",max_length=3000)

class Job(BaseModel):
    kind: Literal["review","analysis","paper"]
    question: str = Field(default="",max_length=3000)
    target: int = Field(default=20,ge=1,le=100)
    online: bool = False
    use_models: bool = False
    model: str | None = Field(default=None,max_length=100)
    dataset: str | None = None
    variable: str | None = Field(default=None,max_length=200)
    group: str | None = Field(default=None,max_length=200)
    method: Literal["descriptive","welch"] = "descriptive"
    template: Literal["article","two-column"] = "article"
    remote: bool = False
    gpu: bool = False

class Revision(BaseModel):
    note: str = Field(default="",max_length=4000)
    marks: list[list[tuple[float,float]]] = Field(default_factory=list,max_length=8)
    use_models: bool = False

class Compile(BaseModel):
    latex: str = Field(max_length=500000)
    template: Literal["article","two-column"] = "article"

class Browse(BaseModel):
    action: Literal["open","click","scroll","back"]
    url: str = Field(default="",max_length=2500)
    x: float = Field(default=0,ge=0,le=1120)
    y: float = Field(default=0,ge=0,le=720)
    delta: int = Field(default=0,ge=-2000,le=2000)

def required(table, row_id):
    row = one("SELECT * FROM "+table+" WHERE id=?", (row_id,))
    if not row:
        raise HTTPException(404,"记录不存在")
    return row

def hydrate(items, *columns):
    for row in items:
        for column in columns:
            row[column] = json.loads(row[column]) if row[column] else None
    return items

@app.get("/api/state")
def workspace():
    available_models = models()
    configured_default = os.environ.get("RESEARCH_DEFAULT_MODEL")
    default_model = next((m["model"] for m in available_models if m["model"] == configured_default),
                        available_models[0]["model"] if available_models else "")
    return {"projects":rows("SELECT * FROM projects ORDER BY created DESC"),
            "notices":rows("SELECT notices.*,runs.project,runs.kind FROM notices JOIN runs ON runs.id=notices.run ORDER BY notices.created DESC LIMIT 12"),
            "models":[{"name":m["name"],"model":m["model"]} for m in models()],
            "default_model":default_model,
            "ssh":bool(os.environ.get("RESEARCH_SSH_ALIAS")),
            "gpu":bool(os.environ.get("RESEARCH_SSH_ALIAS") and os.environ.get("RESEARCH_GPU_RUNNER"))}

@app.post("/api/projects")
def make_project(body:Project):
    key = uid()
    with tx() as db:
        db.execute("INSERT INTO projects VALUES(?,?,?,?)",(key,body.title,body.question,time.time()))
    return {"id":key}

@app.get("/api/projects/{project}")
def project_view(project:str):
    context = required("projects",project)
    sources = hydrate(rows("SELECT id,kind,name,sha,meta FROM sources WHERE project=? ORDER BY rowid DESC",(project,)),"meta")
    latest = {}
    for task in hydrate(rows("""SELECT tasks.payload,tasks.output FROM tasks JOIN runs ON runs.id=tasks.run
                               WHERE runs.project=? AND tasks.kind='read' AND tasks.status='done'
                               ORDER BY tasks.rowid DESC""",(project,)),"payload","output"):
        latest.setdefault(task["payload"]["source"],task["output"])
    for source in sources:
        source["reading"] = latest.get(source["id"])
    return {"project":context,
            "runs":hydrate(rows("SELECT * FROM runs WHERE project=? ORDER BY created DESC",(project,)),"spec"),
            "sources":sources}

@app.post("/api/projects/{project}/sources")
async def upload(project:str, files:list[UploadFile]=File()):
    required("projects",project)
    accepted=[]
    if len(files)>40:
        raise HTTPException(422,"一次最多上传 40 个文件")
    for item in files:
        name = Path((item.filename or "").replace("\\","/")).name[:250]
        suffix = Path(name).suffix.lower()
        if suffix not in {".pdf",".sav",".zsav",".csv"}:
            raise HTTPException(422,"支持 PDF、SAV、ZSAV 和 CSV")
        content = await item.read(64*1024*1024+1)
        if not content or len(content)>64*1024*1024:
            raise HTTPException(422,"文件为空或超过 64 MiB")
        if suffix==".pdf" and not content.startswith(b"%PDF-"):
            raise HTTPException(422,"无效 PDF 文件")
        source = await asyncio.to_thread(register,project,name,content,"pdf" if suffix==".pdf" else "data")
        accepted.append({"id":source["id"],"name":source["name"]})
    return accepted

@app.get("/api/sources/{source}/file")
def original(source:str):
    src=required("sources",source)
    path=file_path(src["path"])
    if src["kind"] in {"pdf","supplement"}:
        return FileResponse(path,media_type="application/pdf",filename=src["name"],content_disposition_type="inline")
    return FileResponse(path,filename=src["name"],media_type="application/octet-stream")

@app.post("/api/projects/{project}/runs")
def submit(project:str, body:Job):
    repo = required("projects",project)
    spec = body.model_dump()
    spec["question"]=(spec["question"] or repo["question"] or repo["title"]).strip()
    available_models = models()
    if body.use_models and not available_models:
        raise HTTPException(422,"服务端尚未配置模型")
    if body.use_models and body.model not in {m["model"] for m in available_models}:
        raise HTTPException(422,"请选择一个已配置的模型")
    if body.remote and not os.environ.get("RESEARCH_SSH_ALIAS"):
        raise HTTPException(422,"服务端尚未配置 SSH")
    if body.gpu and (body.kind=="review" or not (os.environ.get("RESEARCH_SSH_ALIAS") and os.environ.get("RESEARCH_GPU_RUNNER"))):
        raise HTTPException(422,"请为统计或论文任务配置课题组计算入口")
    if body.kind in {"analysis","paper"} and not one("SELECT 1 FROM sources WHERE project=? AND id=? AND kind='data'",(project,body.dataset)):
        raise HTTPException(422,"请选择此课题的原始数据")
    return {"id":create_run(project,body.kind,spec)}

@app.get("/api/runs/{run}")
def run_view(run:str):
    parent=required("runs",run)
    tasks=hydrate(rows("SELECT id,kind,label,deps,status,attempts,output,error FROM tasks WHERE run=? ORDER BY rowid",(run,)),"deps","output")
    events=rows("SELECT task,phase,message,created FROM (SELECT * FROM events WHERE run=? ORDER BY id DESC LIMIT 240) ORDER BY id",(run,))
    return {"run":hydrate([parent],"spec")[0],"tasks":tasks,"events":events}

def task_output(task_id, kind):
    task=required("tasks",task_id)
    if task["status"]!="done" or task["kind"] not in kind:
        raise HTTPException(422,"产物尚未就绪")
    return task,json.loads(task["output"]),required("runs",task["run"])

@app.post("/api/tasks/{task_id}/revision")
def revision(task_id:str, body:Revision):
    _, prior, run=task_output(task_id,{"analysis"})
    if any(len(line)>500 or any(not(0<=x<=1 and 0<=y<=1) for x,y in line) for line in body.marks):
        raise HTTPException(422,"标注坐标超出范围")
    spec=json.loads(run["spec"])
    analysis=json.loads(file_path(prior["analysis"]).read_text(encoding="utf-8"))
    updates=body.model_dump()
    spec.update(updates, parent=task_id, style=analysis["style"], replay_script=prior["script"], prior_analysis=prior["analysis"])
    return {"id":create_run(run["project"],"revision",spec)}

@app.post("/api/tasks/{task_id}/compile")
def recompile(task_id:str, body:Compile):
    _, prior, run=task_output(task_id,{"compile","draft"})
    return {"id":create_run(run["project"],"compile",{"base":prior,"question":json.loads(run["spec"])["question"],**body.model_dump()})}

@app.get("/api/artifacts/{path:path}")
def artifact(path:str):
    if not re.fullmatch(r"runs/[a-f0-9]{32}/[a-f0-9]{32}/[a-f0-9]{32}/[A-Za-z0-9_.-]+",path):
        raise HTTPException(404)
    _,run,task,token,name=path.split("/")
    record=one("SELECT output FROM tasks WHERE id=? AND run=? AND token=? AND status='done'",(task,run,token))
    if not record:
        raise HTTPException(404)
    allowed={value for value in json.loads(record["output"]).values() if isinstance(value,str)}
    if path not in allowed:
        search_log=next((value for value in allowed if value.endswith("/search.json")),None)
        if not search_log or path not in [i.get("screen") for i in json.loads(file_path(search_log).read_text(encoding="utf-8"))["attempts"]]:
            raise HTTPException(404)
    suffix=Path(name).suffix
    media={".pdf":"application/pdf",".png":"image/png",".json":"application/json",".md":"text/plain",".tex":"text/plain",".txt":"text/plain"}
    return FileResponse(file_path(path),media_type=media.get(suffix,"application/octet-stream"),filename=name,
                        content_disposition_type="inline" if suffix in media else "attachment")

@app.post("/api/projects/{project}/browser")
async def browser_action(project:str, body:Browse):
    required("projects",project)
    from playwright.async_api import async_playwright
    async with app.state.browser_lock:
        try:
            if body.action=="open":
                await asyncio.to_thread(public_url,body.url)
            if not getattr(app.state,"browser",None):
                app.state.playwright=await async_playwright().start()
                app.state.browser=await launch(app.state.playwright)
            if project not in app.state.pages:
                if len(app.state.pages)>=8:
                    prior=next(iter(app.state.pages))
                    await app.state.pages.pop(prior).context.close()
                app.state.pages[project]=await attach(app.state.browser)
            page=app.state.pages[project]
            if body.action=="open":
                await page.goto(body.url,wait_until="domcontentloaded",timeout=20000)
            elif body.action=="click":
                await page.mouse.click(body.x,body.y)
            elif body.action=="scroll":
                await page.mouse.wheel(0,body.delta)
            elif body.action=="back":
                await page.go_back(wait_until="domcontentloaded",timeout=15000)
            shot=await page.screenshot(timeout=8000)
            return {"url":page.url,"title":await page.title(),"screen":base64.b64encode(shot).decode()}
        except Exception as error:
            raise HTTPException(422,"浏览器操作失败 · "+error.__class__.__name__) from error

@app.get("/api/projects/{project}/browser/frame")
def worker_frame(project:str, updated:float=0):
    row = one("SELECT * FROM browser_frames WHERE project=? AND updated>?",(project,updated))
    if not row:
        return None
    return {k:row[k] for k in ("title","url","updated")} | {
        "screen":base64.b64encode(file_path(row["path"]).read_bytes()).decode()}
