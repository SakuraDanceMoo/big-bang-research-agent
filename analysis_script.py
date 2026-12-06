import argparse
import hashlib
import importlib.metadata
import json
import platform
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyreadstat
from scipy import stats

def load(path, suffix):
    if suffix in {".sav",".zsav"}:
        data, meta = pyreadstat.read_sav(str(path), apply_value_formats=False, user_missing=False)
        return data, dict(meta.column_names_to_labels)
    return pd.read_csv(path), {}

def describe(values):
    size = len(values)
    avg = float(np.mean(values))
    interval = stats.t.interval(.95,size-1,loc=avg,scale=stats.sem(values)) if size>1 and np.std(values)>0 else (None,None)
    return {"n":size,"mean":avg,"sd":float(np.std(values,ddof=1)) if size>1 else None,
            "ci95":[float(x) if x is not None and np.isfinite(x) else None for x in interval]}

def run(info, output):
    source = Path(info["file"])
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    if sha != info["sha256"]:
        raise ValueError("Dataset SHA-256 mismatch")
    data, labels = load(source, info["suffix"])
    variable = info.get("variable") or next(iter(data.select_dtypes(include="number").columns),None)
    group = info.get("group")
    if variable not in data or (group and group not in data) or group == variable:
        raise ValueError("Select a numeric outcome and a distinct grouping column")
    values = pd.to_numeric(data[variable], errors="coerce").replace([np.inf,-np.inf],np.nan)
    groups = data[group] if group else pd.Series("All records",index=data.index)
    table = pd.DataFrame({"value":values,"category":groups}).dropna()
    if table.empty:
        raise ValueError("No valid observations")
    by_group = list(table.groupby("category",sort=False))
    if len(by_group)>24:
        raise ValueError("Grouping supports up to 24 categories")
    summary, raw_values, mapping = [], [], []
    for index,(name, subset) in enumerate(by_group,1):
        records = [int(i)+1 for i in subset.index]
        values = subset["value"].to_numpy()
        raw_values.append(values)
        summary.append({"label":str(name),"evidence":f"D{index:02d}",**describe(values)})
        mapping.append({"evidence":f"D{index:02d}","record_numbers":records,
                        "observations":[{"record":r,"value":float(x)} for r,x in zip(records,values)],
                        "column":variable,"group_column":group})
    method = info.get("method","descriptive")
    test = None
    if method == "welch":
        if len(raw_values)!=2 or any(len(v)<2 for v in raw_values):
            raise ValueError("Welch t-test requires exactly two independent groups with at least two observations each")
        a,b=raw_values
        check = stats.ttest_ind(a,b,equal_var=False)
        if not np.isfinite(check.pvalue):
            raise ValueError("Welch t-test undefined for these observations")
        ci = check.confidence_interval()
        test = {"method":"Welch two-sided independent-samples t-test","statistic":float(check.statistic),
                "p":float(check.pvalue),"df":float(check.df),"effect_mean_difference":float(a.mean()-b.mean()),
                "ci95":[float(ci.low),float(ci.high)],"evidence":[s["evidence"] for s in summary],
                "assumptions":"Independence and analysis design require researcher verification. Missing and non-finite observations are omitted."}
    style = info.get("style",{})
    color = style.get("color","#227760")
    fig, ax = plt.subplots(figsize=(8,4.5),layout="constrained")
    offsets_by_group = [np.random.default_rng(42+i).uniform(-.15,.15,len(values)) for i,values in enumerate(raw_values)]
    for index,(group_row, values, offsets) in enumerate(zip(summary,raw_values,offsets_by_group)):
        ax.scatter(index+offsets,values,s=style.get("marker",15),alpha=.50,color=color,label="Observations" if index==0 else None)
        low,high = group_row["ci95"]
        if low is not None:
            ax.vlines(index,low,high,color="#272b34",lw=2)
        ax.scatter(index,group_row["mean"],marker="D",s=55,color="#272b34",label="Group mean" if index==0 else None)
    ax.set_xticks(range(len(summary)),[r["label"] for r in summary],rotation=20 if len(summary)>5 else 0)
    ax.set_ylabel(style.get("ylabel") or variable)
    ax.set_title(style.get("title") or f"Observed values · {variable}")
    ax.legend(loc=style.get("legend","best"),frameon=False)
    ax.spines[["top","right"]].set_visible(False)
    ax.grid(axis="y",alpha=.17)
    for ext in ("pdf","png"):
        fig.savefig(output/f"figure.{ext}",dpi=300, metadata={"CreationDate":None} if ext=="pdf" else None)
    fig.set_dpi(300)
    fig.canvas.draw()
    width,height = fig.canvas.get_width_height()
    points = []
    for index,(record, offsets) in enumerate(zip(mapping,offsets_by_group)):
        for offset,observation in zip(offsets,record["observations"]):
            x,y = ax.transData.transform((index+offset,observation["value"]))
            points.append(observation | {"x":float(x/width),"y":float(1-y/height),"evidence":record["evidence"]})
    plt.close(fig)
    result = {"source":info["source"],"sha256":sha,"name":info["name"],"variable":variable,"variable_label":labels.get(variable),
              "group":group,"total":len(data),"analyzed":len(table),"excluded":len(data)-len(table),
              "summary":summary,"observations":mapping,"points":points,"test":test,"style":style,
              "renderer":{"python":sys.version,"platform":platform.platform(),
                  "versions":{name:importlib.metadata.version(name) for name in (
                      "numpy","pandas","scipy","matplotlib","pyreadstat","contourpy","cycler",
                      "fonttools","kiwisolver","packaging","pillow","pyparsing","python-dateutil","six")}}}
    (output/"analysis.json").write_text(json.dumps(result,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    (output/"requirements.txt").write_text("\n".join(f"{k}=={v}" for k,v in result["renderer"]["versions"].items())+"\n",encoding="utf-8")

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("spec",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    run(json.loads(args.spec.read_text(encoding="utf-8")), args.output)
