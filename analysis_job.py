import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from zipfile import ZIP_DEFLATED, ZipFile

from integrations import ask
from store import ROOT, file_path, json_file, one, relative

POSITIONS = {"best","center","upper right","upper left","lower left","lower right","center left","center right"}

def style_update(old, note, marks, enabled, position, model=None):
    style = dict(old)
    if not note:
        return style
    requested = {}
    if enabled:
        result, _ = ask("figure",position,"Convert the requested plot edit to a JSON style object. Allowed keys: title, ylabel, legend, color (#RRGGBB), marker (number 4 to 180). Do not change or exclude data. Choose only requested settings.",
                         {"current":old,"request":note,"normalized_annotations":marks},preferred=model)
        requested = result or {}
    if not requested:
        for words,value in ((("右上","top-right","upper right"),"upper right"),(("左上","top-left","upper left"),"upper left"),
                            (("右下","bottom-right","lower right"),"lower right"),(("左下","bottom-left","lower left"),"lower left")):
            if any(w in note.lower() for w in words):
                requested["legend"] = value
                break
        if any(w in note.lower() for w in ("加大","放大","larger","增大")):
            requested["marker"] = min(180,old.get("marker",15)*1.6)
        if (color:=re.search(r"#[0-9a-fA-F]{6}\b",note)):
            requested["color"] = color.group()
        for key,word in (("title","标题"),("ylabel","纵轴")):
            if (match:=re.search(word+r"\s*[:：]\s*([^\n]+)",note)):
                requested[key] = match.group(1)
    if not requested:
        raise ValueError("没有可执行的图表修订。可指定图例位置、点大小、颜色、标题或纵轴名")
    for key,value in requested.items():
        if key in {"title","ylabel"} and isinstance(value,str):
            style[key] = value[:160]
        elif key=="legend" and isinstance(value,str) and value in POSITIONS:
            style[key] = value
        elif key=="color" and isinstance(value,str) and re.fullmatch(r"#[0-9A-Fa-f]{6}",value):
            style[key] = value
        elif key=="marker" and type(value) in {int,float} and 4<=value<=180:
            style[key] = value
    return style

def process(command, directory, timeout=1800):
    result = subprocess.run(command,cwd=directory,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stdout.decode("utf-8",errors="replace").strip()[-1200:] or "进程退出")
    return result.stdout

def remote(out, key, alias):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,70}", alias):
        raise ValueError("Invalid configured SSH host alias")
    job = ".research-workbench/" + key
    ssh = ["ssh","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=10",alias]
    scp = ["scp","-q","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=10"]
    process(ssh+["mkdir -p "+job],out,45)
    for name in ("analysis_script.py","input.json","dataset"+json.loads((out/"input.json").read_text(encoding="utf-8"))["suffix"]):
        process(scp+[name,alias+":"+job+"/"+name],out,1600)
    # The stable task directory and lock let retries reconcile results after lost transport.
    command = "cd "+job+" && flock -x task.lock sh -c 'test -f done || (python3 analysis_script.py input.json . && touch done)'"
    process(ssh+[command],out,int(os.environ.get("RESEARCH_SSH_TIMEOUT","28800")))
    for name in ("analysis.json","requirements.txt","figure.png","figure.pdf"):
        process(scp+[alias+":"+job+"/"+name,name],out,1600)

def compute(project, spec, out, task):
    """Launch a registered lab runner and reattach after worker restart."""
    alias = os.environ.get("RESEARCH_SSH_ALIAS","")
    executable = os.environ.get("RESEARCH_GPU_RUNNER","")
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,70}",alias)
        or not re.fullmatch(r"/[A-Za-z0-9_./-]+",executable)):
        raise ValueError("需要配置 SSH 主机和实验室计算入口")
    source = one("SELECT * FROM sources WHERE project=? AND id=? AND kind='data'",(project,spec.get("dataset")))
    if source is None:
        raise ValueError("远程计算需先选择原始数据")
    key = task["id"]
    job = ".research-workbench/"+key
    ssh = ["ssh","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=10",alias]
    scp = ["scp","-q","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=10"]
    suffix = Path(source["name"]).suffix.lower()
    local_name = "dataset"+suffix
    shutil.copyfile(file_path(source["path"]),out/local_name)
    json_file(out/"input.json",{"question":spec["question"],"dataset":local_name,"sha256":source["sha"],
                              "variable":spec.get("variable"),"group":spec.get("group")})
    state = process(ssh+["mkdir -p "+job+" && cd "+job+" && if test -e run.started; then echo started; fi"],out,30)
    if state.strip() != b"started":
        for name in (local_name,"input.json"):
            process(scp+[name,alias+":"+job+"/"+name],out,1600)
        command = ("cd "+job+" && flock -x launch.lock sh -c 'if ! test -f run.started; then "
                   "nohup sh -c \""+executable+" > remote.log 2>&1; echo \\$? > run.exit\" </dev/null >/dev/null 2>&1 & touch run.started; fi'")
        process(ssh+[command],out,30)
    deadline=monotonic()+int(os.environ.get("RESEARCH_SSH_TIMEOUT","28800"))
    while monotonic() < deadline:
        code=process(ssh+["cd "+job+" && if test -s run.exit; then cat run.exit; fi"],out,30).decode().strip()
        if code:
            process(scp+[alias+":"+job+"/remote.log","remote.log"],out,300)
            if code!="0":
                raise RuntimeError("课题组计算任务退出 "+code)
            process(scp+[alias+":"+job+"/result.zip","result.zip"],out,1600)
            with ZipFile(out/"result.zip") as result:
                if not result.namelist():
                    raise ValueError("计算产物压缩包为空")
            return {"gpu_result":relative(out/"result.zip"),"gpu_log":relative(out/"remote.log"),
                    "gpu_input":relative(out/"input.json"),"dataset_sha256":source["sha"],"ssh_alias":alias}
        sleep(15)
    raise TimeoutError("等待课题组计算结果超时。重新执行时会继续检查远端任务")

def analysis(project, spec, out, task):
    original = spec.get("parent")
    source = one("SELECT * FROM sources WHERE project=? AND id=? AND kind='data'", (project,spec.get("dataset")))
    if source is None:
        raise ValueError("请先选择此课题的 SAV、ZSAV 或 CSV 文件")
    style = style_update(spec.get("style",{}),spec.get("note",""),spec.get("marks",[]),spec.get("use_models",False),0,spec.get("model"))
    suffix = Path(source["name"]).suffix.lower()
    local_name = "dataset"+suffix
    shutil.copyfile(file_path(source["path"]),out/local_name)
    original_file = file_path(spec["replay_script"]) if spec.get("replay_script") else ROOT/"analysis_script.py"
    shutil.copyfile(original_file,out/"analysis_script.py")
    settings = {"source":source["id"],"name":source["name"],"file":local_name,"suffix":suffix,"sha256":source["sha"],
                "variable":spec.get("variable"),"group":spec.get("group"),"method":spec.get("method","descriptive"),"style":style}
    json_file(out/"input.json",settings)
    alias = os.environ.get("RESEARCH_SSH_ALIAS") if spec.get("remote") else None
    if spec.get("remote") and not alias:
        raise ValueError("尚未配置 SSH 主机")
    if alias:
        remote(out,task["id"],alias)
    else:
        process([sys.executable,"analysis_script.py","input.json","."],out)
    if original:
        old_result = json.loads(file_path(spec["prior_analysis"]).read_text(encoding="utf-8"))
        new_result = json.loads((out/"analysis.json").read_text(encoding="utf-8"))
        if any(old_result[key] != new_result[key] for key in ("sha256","summary","observations","test")):
            raise ValueError("复现统计结果与存档版本不一致")
    else:
        old_result = None
        new_result = json.loads((out/"analysis.json").read_text(encoding="utf-8"))
    json_file(out/"revision.json",{"parent":original,"annotation":spec.get("marks",[]),"instruction":spec.get("note","")})
    json_file(out/"environment.json",{"environment":new_result["renderer"],
               "matches_parent":old_result["renderer"]==new_result["renderer"] if old_result else None,
               "runner":alias or "worker"})
    with ZipFile(out/"snapshot.zip","w",ZIP_DEFLATED) as bundle:
        for item in out.iterdir():
            if item.is_file() and item.name!="snapshot.zip":
                bundle.write(item,item.name)
    return {"analysis":relative(out/"analysis.json"),"plot":relative(out/"figure.png"),"plot_pdf":relative(out/"figure.pdf"),
            "snapshot":relative(out/"snapshot.zip"),"script":relative(out/"analysis_script.py"),"input":relative(out/"input.json"),
            "revision":relative(out/"revision.json"),"parent":original,"runner":alias or "worker"}
