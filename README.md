# Big Bang · 端到端科研工作台

FastAPI 提供桌面和手机共用的网页，独立 worker 执行任务。原件、证据和任务状态保存在同一课题中，关掉页面后 worker 继续运行。Linux 镜像预装 Python 科研库、Chromium、XeLaTeX 和中文字体。

## 启动

Windows 使用工作区的 `D:\AgentProject2026\.venv`。已安装项目所需的 Python 库，Tectonic 位于工作区 `.tools\tectonic`。从本目录运行 `powershell -ExecutionPolicy Bypass -File .\start-local.ps1`，打开 [工作台](http://127.0.0.1:8765/)。也可用两个终端分别运行以下命令。

```powershell
..\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8765
..\.venv\Scripts\python.exe worker.py --workers 4
```

云服务器把项目复制到 Linux 主机，将 `.env.example` 另存为 `.env` 并设置 `RESEARCH_PASSWORD`，再运行 `docker compose up -d --build`。Compose 将服务绑定到云主机的回环地址。通过保留 Host 的 HTTPS 反向代理或私有网络访问，用户名为 `research`。手机打开同一地址即可同步进度。挂载卷 `research-data` 存放书目、原始数据、版本和 SQLite 数据库，按同一时间点备份整个卷。工作台为单课题组信任域部署，使用浏览器自动化时由部署网络限制私有网段和云实例元数据的出站访问。

`start-local.ps1` 使用项目根目录下被 Git 忽略的 `.env`。模型 API 地址与 GPT_API_KEY 的读取方式参考工作区 `app/multi_agent/model/gpt6.py`。默认列出 6.2 Sol、6.2 Astra、6.1 Sol 和 6.1 Terra，运行模型可以在侧栏切换，并在任务表单中查看或单独更改。选择的模型会记录在运行参数中，用于选题范围建议、逐篇精读、证据综合、引文审查和图表修订。部署到云端时，在云主机上单独配置密钥，不要上传 `.env`。

只有已配置的模型调用会执行科研分析。套件 Skill 由 Codex 的 Skill runtime 执行，不会自动注入这个独立 Python 服务。Big Bang 保留自己的工作流实现，不能将 Skill 记录的完成状态等同于模型调用或多模态模型实验。

`RESEARCH_WEBHOOK` 为管理员设置的完成通知地址。工作台内的通知始终随任务保存。webhook 发送任务 ID 和完成状态。SSH 需要管理员预配置的主机别名、SSH key、已核对的 known_hosts 和主机端依赖。使用容器时把相关 SSH 配置及密钥按部署方案挂到 worker 用户的 `/home/researcher/.ssh`。固定统计脚本可在远端运行。可选的 `RESEARCH_GPU_RUNNER` 指向实验室批准的绝对路径入口，在作业目录读取 `input.json` 和数据文件，成功时写入 `result.zip`。该脚本可调用具体 GPU 程序或提交 Slurm 并等待完成。工作台保存日志与输入指纹，执行进程重启后按任务 ID 续查。

## 三条工作流

| 工作流 | 输入 | 产物 |
| --- | --- | --- |
| 文献综述 | 研究问题、PDF、目标全文数 | 检索记录、逐篇阅读档案、综述与可点击的原文页、科研诚信报告 |
| 统计与绘图 | SAV、ZSAV 或 CSV、变量及分析方法 | 描述统计或 Welch 检验、PNG/PDF、原始记录映射、带注释和父版本的快照 |
| 数据到论文 | 上述材料与问题 | 并行文献与统计结果、含文献索引和数据证据编号的 LaTeX 初稿、编译 PDF 和 SyncTeX |

上传文件按内容哈希保存，重复导入复用原件。在线检索合并 Crossref 与 OpenAlex 记录，优先公开 PDF，必要时用 Chromium 访问题录、期刊或 arXiv 页面，记录截图及补充材料。未获得全文、文本无法提取或身份未确认会写进覆盖情况。操作浏览器时可打开页面、返回、点击和滚动。跟随智能体模式显示它访问题录时保存的最近截图。

图表审阅支持自由圈点、图例、点大小、颜色、标题和纵轴文字调整。旧版本仍可打开，从归档的代码和数据重放，再核对数值是否一致。快照包含原件、参数、统计结果、图、脚本和依赖版本。LaTeX 工作台支持双栏与单栏内置版式，可继续接入目标期刊类文件。首次在 Windows 编译时，Tectonic 会下载并缓存所需宏包，耗时取决于网络。Compose 使用镜像内的 XeLaTeX 宏包。

## 执行与证据

```mermaid
flowchart LR
    Q[研究问题与资料] --> P[确定范围]
    P --> S[检索和补全文]
    S --> R[并行逐篇阅读]
    R --> V[综述与诚信核验]
    Q --> D[统计与版本快照]
    V --> W[LaTeX 初稿]
    D --> W
    W --> C[编译与交付通知]
```

Graph 记录每个节点的输入、依赖和产物。Loop 用 SQLite 持久化租约和检查点，完成节点可跨进程复用。执行异常会退避重试，上游失败会阻断依赖。已完成的分析和修订用独立目录保存，图表侧可重放。长期任务持续性取决于云主机、磁盘容量和外部服务可用性。

设计采用已安装技能的分工。检索沿用 `nature-academic-search` 与 Light-Science 的引文身份核验思路，精读按 `norman-paper-reading` 记录页码、研究设计与证据边界，综合按 `literature-review`，统计及图表按 `statistical-analysis` 与 `scientific-visualization`，稿件和审稿环节沿用 `nature-writing`、`nature-reviewer` 与 `nature-response` 的分工。程序通过专门的 Python 工作流执行，具体技能包的桌面命令可以从 Codex 按需单独使用。文字版综述的证据编号能在工作台打开原页，统计图的数据侧栏可查看参与计算的原始记录号和值，初稿的 `provenance.json` 提供全部映射。

## 项目自查

1. **一篇综述要读多少文献？** 全文纳入数由研究问题、纳排标准和证据覆盖决定。二十篇是这个验收场景的起始量。系统应读完每篇已提供、可读取的全文，对覆盖不足的主题补检，并报告实际命中、纳入、排除和无法取得全文的数量。系统综述还需要记录可复现的检索与筛选。
2. **一项研究怎样自动跑完？** 先确定问题、可用材料和分析目标，再将检索与统计并行排队。逐篇提取与归纳、引文和原文核验、图表版本、初稿和编译各自留检查点。失败重试，缺证据写入报告。交付后由作者复核科学判断、数据合规和署名资格。
3. **审稿人问数据来源需要拿出什么？** 交出该结论的证据编号与版本。文献类主张可定位论文、版本或 DOI、页码和原文。数据类主张可定位原始文件与 SHA-256、字段和记录、排除与变换规则、代码、参数、运行环境、产物和执行记录。
