import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from store import ROOT, file_path, json_file, relative

TEMPLATES = {"article":r"\documentclass[11pt]{article}", "two-column":r"\documentclass[10pt,twocolumn]{article}"}

def tex(text):
    escapes = {"\\":r"\textbackslash{}", "{":r"\{", "}":r"\}", "%":r"\%", "&":r"\&", "#":r"\#",
               "$":r"\$", "_":r"\_", "~":r"\textasciitilde{}", "^":r"\textasciicircum{}"}
    return "".join(escapes.get(char,char) for char in str(text))

def draft(out, spec, review, analysis):
    lines = [TEMPLATES[spec.get("template","article")],r"\usepackage{graphicx}",r"\usepackage[hidelinks]{hyperref}",
             r"\usepackage{fontspec}",r"\usepackage{xeCJK}",r"\setCJKmainfont{"+os.environ.get("RESEARCH_CJK_FONT","FandolSong-Regular" if os.name!="nt" else "SimSun")+"}",
             r"\title{"+tex(spec["question"])+"}",r"\date{}",r"\begin{document}",r"\maketitle",
             r"\section{研究目标}",tex(spec["question"]),r"\section{文献证据}"]
    for claim in review["claims"]:
        if claim.get("model_audit",{}).get("verdict") in {"partial","unsupported"}:
            continue
        ids = [review["evidence"][key]["id"] for key in claim["ids"]]
        lines.append(tex(claim["text"])+("（待人工核对）" if claim["verification"]!="原文摘录" else "")+
                     r"\cite{"+",".join(dict.fromkeys(ids))+"}。出处 "+", ".join(r"\hyperlink{"+key+"}{"+key+"}" for key in claim["ids"])+r"\par")
    if not review["claims"]:
        lines.append("当前没有可核对的文献证据。")
    data = json.loads(file_path(analysis["analysis"]).read_text(encoding="utf-8"))
    shutil.copyfile(file_path(analysis["plot_pdf"]),out/"figure.pdf")
    lines += [r"\section{方法与结果}",tex(f'{data["name"]} · 栏位 {data["variable"]} · 原始记录 {data["total"]}，有效 {data["analyzed"]}。')]
    for row in data["summary"]:
        lines.append(tex(f'{row["label"]} 的有效样本量为 {row["n"]}，均值 {row["mean"]:.6g}。数据出处 ')+
                     r"\hyperlink{"+row["evidence"]+"}{"+row["evidence"]+"}。"+r"\par")
    if data["test"]:
        lines.append(tex(f'Welch 双侧检验 p = {data["test"]["p"]:.6g}。数据出处 '+", ".join(data["test"]["evidence"])))
    lines += [r"\begin{figure}[ht]",r"\centering",r"\includegraphics[width=\linewidth]{figure.pdf}",r"\caption{观测值与组均值}",r"\end{figure}",
              r"\section{证据索引}",tex("原始数据 SHA-256 "+data["sha256"])+r"\par"]
    for key in dict.fromkeys(key for claim in review["claims"] for key in claim["ids"]):
        evidence = review["evidence"][key]
        lines.append(r"\hypertarget{"+key+"}{"+key+"}"+tex(f' · {evidence["title"]} · PDF 页 {evidence["page"]}')+r"\par")
    for row in data["summary"]:
        lines.append(r"\hypertarget{"+row["evidence"]+"}{"+row["evidence"]+"}"+
                     tex(f' · {data["name"]} · 字段 {data["variable"]} · 有效记录 {row["n"]}，逐条来源见 provenance.json。')+r"\par")
    cited = {review["evidence"][key]["id"] for claim in review["claims"] for key in claim["ids"]}
    if cited:
        lines.append(r"\begin{thebibliography}{99}")
        for card in review["cards"]:
            if card["id"] in cited:
                lines.append(r"\bibitem{"+card["id"]+"} "+tex(". ".join(filter(None,[", ".join(card["authors"]),card["title"],
                              str(card["year"] or ""),card["doi"]]))))
        lines.append(r"\end{thebibliography}")
    lines.append(r"\end{document}")
    (out/"paper.tex").write_text("\n".join(lines)+"\n",encoding="utf-8")
    json_file(out/"provenance.json",{"review":review,"analysis":data})
    return {"tex":relative(out/"paper.tex"),"figure":relative(out/"figure.pdf"),"provenance":relative(out/"provenance.json")}

def compile_tex(out, source, template=None, edited=None):
    content = edited if edited is not None else file_path(source["tex"]).read_text(encoding="utf-8")
    if template:
        content = re.sub(r"\\documentclass(?:\[[^\]]*\])?\{[^{}]*\}",lambda _:TEMPLATES[template],content,count=1)
    # Accept the same narrow package and asset surface used by the bundled templates.
    if edited is not None:
        forbidden = re.compile(r"\\(?:input|include|openin|openout|read|write|catcode|csname|def|edef|gdef|xdef|let|usepackage|setCJKmainfont)", re.I)
        whitelist = {r"\usepackage{graphicx}",r"\usepackage[hidelinks]{hyperref}",r"\usepackage{fontspec}",r"\usepackage{xeCJK}",
                     r"\setCJKmainfont{SimSun}",r"\setCJKmainfont{FandolSong-Regular}"}
        for line in content.splitlines():
            if line.strip() in whitelist or re.fullmatch(r"\\includegraphics\[width=\\linewidth\]\{figure\.pdf\}",line.strip()):
                continue
            if forbidden.search(line) or "^^" in line:
                raise ValueError("手工 LaTeX 支持内置模板、编辑正文与引用，文件访问及其他宏包须由部署者配置")
        if not re.search(r"\\documentclass(?:\[(?:10pt|11pt|10pt,twocolumn)\])?\{article\}",content):
            raise ValueError("请使用内置 article 文档类")
    (out/"paper.tex").write_text(content,encoding="utf-8")
    result = {"tex":relative(out/"paper.tex")}
    for key,name in (("figure","figure.pdf"),("provenance","provenance.json")):
        if source.get(key):
            shutil.copyfile(file_path(source[key]),out/name)
            result[key] = relative(out/name)
    local = ROOT.parent/".tools"/"tectonic"/"tectonic.exe"
    xelatex = shutil.which("xelatex")
    tectonic = os.environ.get("RESEARCH_TECTONIC") or shutil.which("tectonic") or (str(local) if local.is_file() else None)
    if xelatex:
        command=[xelatex,"-no-shell-escape","-halt-on-error","-interaction=nonstopmode","-synctex=1","paper.tex"]
    elif tectonic:
        command=[tectonic,"-X","compile","--untrusted","--synctex","paper.tex"]
    else:
        raise RuntimeError("XeLaTeX / Tectonic 编译器未安装")
    env = os.environ.copy()
    env.update(openin_any="p",openout_any="p",TECTONIC_UNTRUSTED_MODE="1")
    if os.name == "nt" and not xelatex:
        cache = ROOT.parent/".cache"/"tectonic"
        cache.mkdir(parents=True,exist_ok=True)
        env["TECTONIC_CACHE_DIR"] = str(cache)
    logs = []
    for _ in range(2 if xelatex else 1):
        run = subprocess.run(command,cwd=out,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=190)
        output=run.stdout.decode("utf-8",errors="replace")
        logs.append(output)
        (out/"compiler.txt").write_text("\n".join(logs),encoding="utf-8")
        if run.returncode:
            raise RuntimeError("LaTeX 编译失败 · "+output[-1100:])
    result.update(pdf=relative(out/"paper.pdf"),log=relative(out/"compiler.txt"),
                  sha256=hashlib.sha256((out/"paper.pdf").read_bytes()).hexdigest())
    if (out/"paper.synctex.gz").is_file():
        result["synctex"]=relative(out/"paper.synctex.gz")
    return result
