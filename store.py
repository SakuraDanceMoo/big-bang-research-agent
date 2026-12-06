import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("RESEARCH_DATA", ROOT / "state")).resolve()
DATA.mkdir(parents=True, exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, title TEXT, question TEXT, created REAL);
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, project TEXT, kind TEXT, name TEXT, path TEXT, sha TEXT, meta TEXT, UNIQUE(project,sha));
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, project TEXT, kind TEXT, spec TEXT, created REAL, status TEXT);
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, run TEXT, kind TEXT, label TEXT, deps TEXT, payload TEXT,
 status TEXT DEFAULT 'queued', attempts INT DEFAULT 0, available REAL DEFAULT 0, lease REAL DEFAULT 0, token TEXT, output TEXT, error TEXT);
CREATE INDEX IF NOT EXISTS tasks_state ON tasks(status,available);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, run TEXT, task TEXT, phase TEXT, message TEXT, created REAL);
CREATE TABLE IF NOT EXISTS notices(run TEXT PRIMARY KEY, status TEXT, created REAL, sent INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS browser_frames(project TEXT PRIMARY KEY, url TEXT, title TEXT, path TEXT, updated REAL);
"""

def uid():
    return uuid.uuid4().hex

def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)

def connect():
    connection = sqlite3.connect(DATA / "workspace.db", timeout=30)
    connection.row_factory = sqlite3.Row
    return connection

@contextmanager
def tx():
    connection = connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    finally:
        connection.close()

def init():
    connection = connect()
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(SCHEMA)
    finally:
        connection.close()

def rows(sql, args=()):
    connection = connect()
    try:
        return [dict(row) for row in connection.execute(sql, args)]
    finally:
        connection.close()

def one(sql, args=()):
    found = rows(sql, args)
    return found[0] if found else None

def file_path(value):
    path = (DATA / value).resolve()
    if not path.is_relative_to(DATA):
        raise ValueError("Invalid artifact path")
    return path

def relative(path):
    return Path(path).resolve().relative_to(DATA).as_posix()

def json_file(path, value):
    path.write_text(dump(value), encoding="utf-8")
    return relative(path)

def register(project, name, content, kind, meta=None):
    sha = hashlib.sha256(content).hexdigest()
    path = DATA / "objects" / sha[:2] / sha
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        temp = path.with_name(uid())
        temp.write_bytes(content)
        temp.replace(path)
    with tx() as db:
        db.execute("INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?,?,?)",
                   (uid(), project, kind, name, relative(path), sha, dump(meta or {})))
        return dict(db.execute("SELECT * FROM sources WHERE project=? AND sha=?", (project, sha)).fetchone())

def event(db, run, task, phase, message):
    db.execute("INSERT INTO events(run,task,phase,message,created) VALUES(?,?,?,?,?)",
               (run, task, phase, message, time.time()))

def add_task(db, run, kind, label, deps=(), **payload):
    task = uid()
    db.execute("INSERT INTO tasks(id,run,kind,label,deps,payload) VALUES(?,?,?,?,?,?)",
               (task, run, kind, label, dump(list(deps)), dump(payload)))
    return task

def create_run(project, kind, spec):
    run = uid()
    with tx() as db:
        db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?)", (run, project, kind, dump(spec), time.time(), "queued"))
        remote = add_task(db, run, "compute", "提交课题组计算任务") if kind in {"analysis","paper"} and spec.get("gpu") else None
        if kind in {"review", "paper"}:
            plan = add_task(db, run, "plan", "确定问题与纳入范围")
            search = add_task(db, run, "search", "检索与补齐全文", [plan])
            read = add_task(db, run, "fanout", "分派逐篇精读", [search])
            review = add_task(db, run, "review", "综述与证据综合", [read])
            audit = add_task(db, run, "audit", "科研诚信与引文核验", [review])
        if kind in {"analysis", "paper"}:
            stats = add_task(db, run, "analysis", "运行统计并保存图表", [remote] if remote else [])
        if kind == "paper":
            draft = add_task(db, run, "draft", "生成 LaTeX 稿件", [audit, stats])
            add_task(db, run, "compile", "编译论文 PDF", [draft])
        if kind == "revision":
            add_task(db, run, "analysis", "批注修订并保存新版本")
        if kind == "compile":
            add_task(db, run, "compile", "编译手稿版本")
        event(db, run, None, "queued", "任务已保存")
    return run

def refresh(db, run):
    statuses = {r["status"] for r in db.execute("SELECT status FROM tasks WHERE run=?", (run,))}
    if statuses & {"queued", "running"}:
        state = "running"
    else:
        state = "failed" if statuses & {"failed", "blocked"} else "completed"
    db.execute("UPDATE runs SET status=? WHERE id=?", (state, run))
    if state != "running":
        db.execute("INSERT OR IGNORE INTO notices(run,status,created) VALUES(?,?,?)", (run, state, time.time()))

def claim():
    now = time.time()
    with tx() as db:
        for item in db.execute("SELECT * FROM tasks WHERE status='running' AND lease<?", (now,)).fetchall():
            # An expired lease indicates lost execution, so retain the retry budget.
            db.execute("UPDATE tasks SET status='queued',attempts=MAX(0,attempts-1),token=NULL WHERE id=?", (item["id"],))
            event(db, item["run"], item["id"], "recover", "丢失的执行已排入续跑")
        for item in db.execute("SELECT * FROM tasks WHERE status='queued' AND available<=? ORDER BY rowid", (now,)).fetchall():
            deps = json.loads(item["deps"])
            states = [db.execute("SELECT status FROM tasks WHERE id=?", (d,)).fetchone()[0] for d in deps]
            if set(states) & {"failed", "blocked"}:
                db.execute("UPDATE tasks SET status='blocked',error=? WHERE id=?", ("上游任务失败", item["id"]))
                refresh(db, item["run"])
            elif all(state == "done" for state in states):
                token = uid()
                db.execute("UPDATE tasks SET status='running',attempts=attempts+1,token=?,lease=? WHERE id=?",
                           (token, now + 75, item["id"]))
                event(db, item["run"], item["id"], "perceive", item["label"])
                refresh(db, item["run"])
                return dict(item) | {"token": token, "attempts": item["attempts"] + 1}
    return None

def renew(task):
    with tx() as db:
        db.execute("UPDATE tasks SET lease=? WHERE id=? AND token=? AND status='running'",
                   (time.time()+75, task["id"], task["token"]))

def finish(task, output=None, error=None):
    run, key = task["run"], task["id"]
    with tx() as db:
        if not db.execute("SELECT 1 FROM tasks WHERE id=? AND token=? AND status='running'", (key, task["token"])).fetchone():
            return
        if error:
            state = "queued" if task["attempts"] < 3 else "failed"
            db.execute("UPDATE tasks SET status=?,error=?,available=? WHERE id=?",
                       (state, error, time.time() + 2 ** task["attempts"], key))
            event(db, run, key, "observe", error)
        else:
            if task["kind"] == "fanout":
                refs = [add_task(db, run, "read", "精读 · " + s["name"][:65], source=s["id"], index=i)
                        for i, s in enumerate(output["sources"])]
                review = db.execute("SELECT id FROM tasks WHERE run=? AND kind='review'", (run,)).fetchone()
                db.execute("UPDATE tasks SET deps=? WHERE id=?", (dump([key, *refs]), review["id"]))
            db.execute("UPDATE tasks SET status='done',output=?,error=NULL WHERE id=?", (dump(output), key))
            event(db, run, key, "observe", "已保存检查点")
        refresh(db, run)
