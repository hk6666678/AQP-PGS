# AQP-PGS · 研究生拔尖创新人才培养质量研究平台

面向高校研究生院与学院的**数智赋能研究生培养质量评估与研究平台**。平台将分散在多部门的学籍档案、课程成绩、开题/中期里程碑、科研成果（论文/专利/获奖/会议）、论文引用、学位论文盲审与导师课题组数据统一汇聚，通过**多源融合评价、可解释机器学习建模、RAG 知识库与受控 Agent 问答**，实现对研究生个体、课题组与学院三个层级的全周期质量监测、拔尖识别与风险预警。

> **定位声明**：当前版本内置完整的 **60 名深度拟真研究生全生命周期演示库**（3 个年级、6 个课题组、29 篇学位论文与 60 份评分快照），无需外部密钥即可开箱体验全部核心流程；所有模型评分、校准与三方比对结论均定位为**教育教学研究与辅助预警参考**，最终正式定档以专家与学院人工复核为准。

---

## 一、核心功能全景

### 1. 三端角色与细粒度权限体系
- **平台管理员端**：覆盖全院/授权范围内的评价分析、模型训练、知识库维护、数据导入纠错、账号与权限管理、审计追溯。
- **导师端**：严格按师生指导关系隔离，仅可查看与分析本人指导名下的研究生档案、画像、论文评阅与过程预警。
- **学生自助端**：仅可查看本人学业进展、培养节点、科研成果与个人成长反馈，支持提交事实异议反馈。
- **账号与安全机制**：导入学生/导师后自动同步生成账号，首次登录强制修改初始密码；支持按「数据类别 × 操作类型 × 学院 × 专业」配置最小化权限，退出/停用/角色变更即时失效会话，所有敏感操作全程审计留痕。

### 2. 多源融合评价与三级画像（核心模块）
- **学生个人画像（核心置顶）**：汇聚 **7 大模块多源结论**（课程与学分进展、选题与中期里程碑、科研成果与引用、学位论文质量、导师与课题组学术能力、单生培养过程监测、三分类模型与 RAG 结论），呈现五维综合得分、三档定档（拔尖/一般/预警）、纵向成长时间线、五段式专家评审解读与 **Word 评审意见书一键导出**；新导入学生补齐培养材料后实时动态核算画像。
- **研究院总体画像**：呈现全院拔尖/一般/预警分布、专业与年级对比、多维得分均值与标准化二维 Excel 导出。
- **课题组画像评价**：独立课题组评价工作台，支持多课题组五维雷达图与全院基准对照、成员列表一键下钻至学生个人画像及 Excel 导出。
- **三级报告与导出**：支持学生/课题组/学院三级事实与质量报告，支持导出 Excel、PDF 与 Word。

### 3. 三分类自训练小模型三阶段工作台
将「预警学生 / 一般学生 / 拔尖学生」自训练小模型严格拆分为科研与工程标准三阶段，支持模型版本持久化与参数过期自动提醒：
1. **① 模型训练**：支持 **Softmax 逻辑回归 / CART 浅层决策树 / 多层感知机 MLP** 三种算法，可视化训练/测试样本切分条、F1–F5 五维输入口径、损失收敛曲线、特征权重/重要性排序及多版本存档切换。
2. **② 验证测试**：输出 3×3 混淆矩阵热力图、各类别 Precision/Recall/F1、**TRIPOD+AI 概率校准**（Brier Score、ECE、带容差带的可靠性曲线图）、**跨届时间外验证（如用历史年级预测 2024 级）**、**留组交叉验证**，支持一键导出 Markdown 科研验证报告。
3. **③ 使用分析**：按专业/课题组/学号筛选与堆叠分布可视化，支持 **「仅看分歧样本」** 一键聚焦边界学生；展开单生三类概率与五维归因（含决策树命中路径），支持单生 **大模型 + RAG 二次复核**、直达学生画像与三方比对表 Excel 导出。

### 4. 全模块受控 Agent 智能问答
- **9 个只读受控工具直通全平台权威结果**：覆盖学生个人画像、研究院总览、课题组画像、三分类模型现状、单生过程监测与归因、论文盲审汇总、评价知识库 RAG 检索、期刊与引用查询、评价参数与数据完整度。
- **端到端 SSE 流式输出**：问答实时流式呈现，附带可点击核验的结构化证据来源与 **一键跳转目标模块页面** 按钮；普通问答与流式问答全程执行权限与撤权复核。

### 5. 学位论文质量、过程监测与知识底座
- **学位论文质量**：支持 PDF 上传、结构化解析、五维质量评审、真实导入盲审专家评分优先于模拟评分、盲审结果反推导师组指导能力分析与多源综合评估。
- **培养过程与影响因素分析**：课程质量控制图、开题/中期逾期预警、单生全周期轨迹与同届均值归因分析、5 特征可解释培养因素模型及 OULAD 公开基准对比。
- **知识库与评价参数**：评价知识库（RAG 检索与版本管理）、期刊重要性知识库（中科院分区/CCF/影响因子，支持 OpenAlex / Crossref 在线检索论文引用量）、可视化评价权重与分档阈值实时联动配置。

### 6. 极简数据治理与导师课题组管理台
- **多表向导式防重导入**：五步向导支持 `.xlsx` / `.csv` 与官方模板自动识别表头，主键自动去重并输出全库完整性总检报告；全站所有导入表单统一前置校验与中文友好反馈。
- **导师与课题组极简管理台**：支持 4 页签清晰管理（师生关系与按组筛选图谱、导师与课题组名录、唯一智能上传框自动识别 3 类 Excel、指导效能分析）；顶部主动提醒待分配学生人数，支持 **一键智能匹配** 及右侧抽屉 **勾选批量分配学生与无缝转导师**（自动结束原指导关系并留存版本历史）。
- **数据纠错、一致性核对与备份恢复**：跨来源冲突检测、记录版本更正与作废留痕、离线成套数据库与附件备份及隔离恢复。

---

## 二、技术架构与目录结构

- **后端**：Python 3.12 · FastAPI · SQLite（WAL + 连接级查询缓存 `MemoConnection`）· NumPy · OpenPyXL · python-docx · ReportLab
- **前端**：React 19 · TypeScript · Vite · 原生 SVG 数据可视化 · Playwright（Chrome E2E）

```text
AQP-PGS/
├── backend/
│   ├── aqp/                  # 核心后端模块（鉴权、评价、画像聚合、三分类模型、Agent、导师组、论文评审、导入等）
│   │   └── migrations/       # 按序执行的 SQLite 数据库结构迁移脚本
│   └── tests/                # 后端 pytest 自动化测试套件（317 项用例）
├── frontend/
│   ├── src/                  # React + TypeScript 前端组件与样式
│   └── tests/                # Playwright 浏览器端到端回归测试套件
├── demo/
│   └── aqp-demo.zip          # 内置 60 人全生命周期拟真演示库与示范论文包
├── tools/                    # 预检脚本（preflight_check.py）、百炼凭据助手与数据构建工具
├── docs/                     # 接口契约、用户手册、备份恢复与验收文档
├── Start-Aqp.ps1             # Windows 一键启动与演示初始化脚本
├── pyproject.toml            # Python 依赖与工具配置
└── uv.lock                   # 锁定依赖版本
```

---

## 三、快速开始（Windows）

### 环境要求
- Windows PowerShell 5.1+
- [uv](https://docs.astral.sh/uv/)（Python 3.12）
- Node.js 22.12+

### 1. 安装依赖并构建前端
```powershell
uv sync --locked
cd frontend
npm ci
npm run build
cd ..
```

### 2. 一键启动平台
```powershell
.\Start-Aqp.ps1

# 若全新 Windows 首次运行脚本遇到执行策略拦截，可使用：
powershell -ExecutionPolicy Bypass -File .\Start-Aqp.ps1
```
- 首次启动会自动引导为本机 `admin` 账号设置密码（输入时不会显示字符，输完按回车），并将 `demo/aqp-demo.zip` 解压初始化到 `data/demo/`（60 名模拟学生、29 篇论文版本、60 份评分快照）。
- 若未配置百炼 API Key，交互式终端启动前会友好询问一次是否输入并保存到本机 Windows 凭据管理器以启用全部 AI Agent（直接回车即可跳过，先体验全部本地功能）。
- 启动前会自动检查端口占用；打开浏览器访问 **`http://127.0.0.1:8000`** 登录即可体验全部核心模块（自定义端口可用 `.\Start-Aqp.ps1 -Port 8003`，自定义数据库路径可设置环境变量 `$env:AQP_DB`）。
- 后续重启会自动保留本地所有修改；未执行的数据库迁移会在启动时自动应用（也可手动运行 `.venv\Scripts\python -m aqp.cli migrate`）。

### 3. 启用百炼 / 千问大模型（可选）
浏览档案、多源画像、三分类小模型、全模块本地只读 Agent 与报表导出**均无需模型密钥**。如需启用云端千问 Agent 深度自由问答与论文综合评审，可在首次启动提示时直接输入，或使用以下任一安全方式（密钥不入库、不进 Git）：

```powershell
# 方式一：保存到当前 Windows 用户的凭据管理器（推荐，只需配置一次）
.\Start-Aqp.ps1 -SaveBailianKey
.\Start-Aqp.ps1

# 方式二：仅本次启动时在终端隐藏输入 API Key
.\Start-Aqp.ps1 -EnableBailianAgent -PromptBailianKey
```

---

## 四、开发、测试与验证

### 1. 本地全量质量检查
```powershell
# 后端代码检查与单元测试（317 项）
.\.venv\Scripts\ruff.exe check backend
.\.venv\Scripts\python.exe -X utf8 -m mypy
.\.venv\Scripts\python.exe -m pytest -q

# 前端类型检查、构建与 Chrome E2E 回归
cd frontend
npm run build
$env:AQP_BROWSER = 'chrome'
npm run test:e2e
```
> 若本机未安装 Chrome，可先运行 `npx playwright install chromium` 后不设 `AQP_BROWSER` 执行。浏览器测试始终使用完全隔离的临时数据库与合成账号，不会读写业务数据。

### 2. 离线模型边界验收与上线预检
```powershell
# 离线模型与权限边界验收（使用模型替身，无需真实 API Key）
.\tools\Test-ModelAcceptance.ps1

# 核心业务接口 14 项快速预检（默认检测 8003 端口；若服务运行在默认的 8000 端口，请先设置 AQP_PORT）
$env:AQP_PORT = '8000'
.\.venv\Scripts\python.exe .\tools\preflight_check.py
```

### 3. 核心权限回归速查
GitHub Actions 在推送与 PR 时自动在 Windows 环境下运行权限回归。本地修改对应模块后可按需精准验证：

| 改动领域 | 测试文件与覆盖范围 | PowerShell 命令 |
| --- | --- | --- |
| 评价、画像与导出 | [test_evaluation.py](backend/tests/test_evaluation.py)、[test_portrait_aggregation.py](backend/tests/test_portrait_aggregation.py) | `.\.venv\Scripts\python.exe -m pytest -q backend/tests/test_evaluation.py backend/tests/test_portrait_aggregation.py` |
| 科研成果与引用 | [test_research_outputs.py](backend/tests/test_research_outputs.py)、[test_other_outputs.py](backend/tests/test_other_outputs.py) | `.\.venv\Scripts\python.exe -m pytest -q backend/tests/test_research_outputs.py backend/tests/test_other_outputs.py` |
| 三分类与 Agent 全模块 | [test_triclass_v2.py](backend/tests/test_triclass_v2.py)、[test_agent_full_modules.py](backend/tests/test_agent_full_modules.py) | `.\.venv\Scripts\python.exe -m pytest -q backend/tests/test_triclass_v2.py backend/tests/test_agent_full_modules.py` |
| 导师组与权限隔离 E2E | [mentor-groups.spec.ts](frontend/tests/mentor-groups.spec.ts)、[partial-access.spec.ts](frontend/tests/partial-access.spec.ts) | `npm --prefix frontend run test:e2e -- mentor-groups.spec.ts partial-access.spec.ts` |
| 画像、三分类与 Agent E2E | [portrait-and-group.spec.ts](frontend/tests/portrait-and-group.spec.ts)、[triclass-stages.spec.ts](frontend/tests/triclass-stages.spec.ts)、[agent-full-modules.spec.ts](frontend/tests/agent-full-modules.spec.ts) | `npm --prefix frontend run test:e2e -- portrait-and-group.spec.ts triclass-stages.spec.ts agent-full-modules.spec.ts` |

前端热更新开发可在 `frontend/` 目录执行 `npm run dev`（Vite 默认代理 API 至本机 `8000` 端口），同时在根目录运行 `.\Start-Aqp.ps1`。

---

## 五、相关文档索引

- **使用与演示**：[用户操作指南](docs/user-manual.md) · [试用演示交付说明](docs/trial-demo.md) · [领域术语表](GLOSSARY.md)
- **运维与安全**：[离线备份与隔离恢复](docs/backup-restore.md) · [审计与访问控制](docs/audit-access.md) · [模型访问与证据边界](docs/adr/0003-model-access-and-evidence.md)
- **模块契约**：[Agent 契约](docs/agent-contract.md) · [导师与课题组契约](docs/mentor-groups-contract.md) · [成果导入契约](docs/output-import-contract.md) · [真实数据接入准备](docs/real-data-readiness.md)
- **验收记录**：[功能验收记录](docs/trial-validation.md) · [规模性能验证](docs/trial-validation-scale.md) · [备份恢复验证](docs/trial-validation-restore.md)
