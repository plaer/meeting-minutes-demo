# 会议纪要与项目信息助手

[![CI](https://github.com/plaer/meeting-minutes-demo/actions/workflows/ci.yml/badge.svg)](https://github.com/plaer/meeting-minutes-demo/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/plaer/meeting-minutes-demo)](https://github.com/plaer/meeting-minutes-demo/releases/latest)

把一场会议的录音或转写稿，整理成一份可以逐条核对的会议纪要。

摘要、会议决议、待确认议题、行动项分开放，每条结论都能点回原文对应原句。没写负责人的行动项标「负责人未明确」，没写截止时间的标「截止时间未明确」——不替人猜。

演示录屏：[4 分 05 秒实机操作](https://github.com/plaer/meeting-minutes-demo/releases/download/v1.0.1/meeting-minutes-demo-presentation.mp4)（连续录制未剪辑），讲解顺序见 [docs/录屏讲解稿.md](docs/录屏讲解稿.md)。

![首页](docs/preview-home.png)

## 它解决什么问题

会议开完，信息通常散在三处：录音里没人愿意重听，聊天记录翻起来费劲，各人的笔记过两天就对不上。

这个工具只做一件事：把会议内容沉淀成可核对的结构化纪要。先转写，再人工校对，最后让模型按条目整理；每条结论都带原文依据，对不上的会明确标出来。

## 核心能力

**完整链路**：上传录音或粘贴转写稿 → 机器转写 → 人工校对 → 生成纪要 → 逐条核对原文 → 导出 Word / Excel / Markdown / JSON。机器初稿始终保留，校对错了可以随时对照。

**四类内容分开看**：摘要、会议决议（已明确决定的事）、待确认议题（提了但没拍板）、行动项（谁做、何时做、做没做）。

**每条都能回到原话**：点击左侧条目，右侧原文高亮对应原句；溯源分「原文原句 / 原文匹配 / 近似匹配或未定位」三档，对不上的明确标出。

**缺的字段不猜**：行动项缺负责人或截止时间时直接标注，不自动生成人名和日期。

**项目视角**：同一件事跨多场会议时，可归入项目——当前情况、待办任务、变更记录、待确认更新四块；模型提议需人工确认后才写入项目事实。

**可编辑、可追溯、可导出**：条目、摘要、行动项状态均可人工修改，每次修改留版本记录。

## 界面预览

纪要详情：左侧是摘要与四类条目，点任意一条，右侧原文高亮对应原句，溯源不到位的条目单独标注。

![会议详情](docs/preview-detail.png)

转写校对：左侧对照录音与机器句子，右侧是人工校对文本，低置信度句子会标出。

![转写校对](docs/preview-transcript.png)

## 快速开始

环境要求：Windows 10 / 11，Python 3.11+，Node.js 18+（推荐 20 LTS）。

```powershell
# 安装依赖（自动创建 venv、生成 .env、安装前端依赖）
scripts\setup.bat

# 启动前后端
scripts\start.bat
```

也可以双击根目录的 `启动.bat`（仅演示包内提供；从源码运行时用上面的两个脚本）。首次安装需要联网，装好后每次直接启动。

打开 <http://127.0.0.1:5173/>，后端在 <http://127.0.0.1:8000>，接口文档在 <http://127.0.0.1:8000/docs>。

不想装环境的话，[Releases](https://github.com/plaer/meeting-minutes-demo/releases/latest) 里有一份打包好的演示包，解压后双击 `启动.bat` 即可，包内自带 6 场虚构会议和已生成的纪要。

> 默认端口 8000 / 5173，前端代理固定指向 8000，不建议改端口。

## 配置模型

首次运行后由 `.env.example` 生成 `backend\.env`：

```ini
LLM_PROVIDER=openai
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen3.7-plus
LLM_API_KEY=你的百炼Key
```

需要导入录音时再补转写配置：

```ini
ASR_PROVIDER=dashscope
DASHSCOPE_API_KEY=你的百炼Key
DASHSCOPE_WORKSPACE_ID=你的业务空间ID
```

没有 Key 也能浏览、编辑、导出已有纪要；只有重新生成纪要和导入录音需要模型服务。

## 演示数据

启动后会自动写入 6 场虚构会议、2 个演示项目，其中一场带可直接试听的演示录音，能完整走一遍转写校对与纪要生成。人名、会议内容、项目信息均为虚构，与真实人员无关。

恢复到初始状态：停止服务，删除 `backend\peixun.db`，重新启动。

## 脱敏样例

下面是演示库中 m-04（项目检查会）的一小段，纯文本、可直接在页面里对照复现。人名、时间、地点均为虚构，仓库里不放任何真实录音。

**原文（节选）**

> 林舟：分享会时间已经定了，十二月十一日下午两点到四点，地点教二楼 301。
>
> 李思远：人数上限原来按八十人计划，教室容量不够，后来调整成六十人，正式报名五十六人。
>
> 王悦：借出、归还的页面草图，我十二月十七日之前交。

**整理结果（节选）**

| 类型 | 内容 | 溯源 |
| --- | --- | --- |
| 决议 | 分享会定于 12 月 11 日 14:00—16:00，地点教二楼 301 | 第 1 句 |
| 决议 | 人数上限由 80 人调整为 60 人，正式报名 56 人 | 第 2 句 |
| 行动项 | 王悦 12 月 17 日前交付借出、归还页面草图 | 第 3 句 |

每条结论都能点回它依据的那一句原文；依据被改得对不上时，条目会标成待确认，而不是硬挂在原文上。这段原文也可以直接在「会议库 → 项目检查会」里找到，改一遍再重新生成，能得到同样的条目和不同的表述。

## 目录结构

```text
backend/
  app/
    api/        接口路由
    models/     数据模型
    services/   抽取、溯源、项目、导出
    db/         会话与建表
  tests/        后端测试
  run.py
frontend/
  src/
    pages/      会议库、详情、录音、转写、项目
    components/
    api/
  vite.config.ts
docs/           设计与验收文档、界面截图
scripts/        安装与启动脚本
logs/           运行日志，首次启动时自动创建
```

## 技术栈

- 后端：FastAPI + SQLAlchemy + SQLite
- 前端：Vue 3 + Vite + TypeScript
- 模型：阿里云百炼 `qwen3.7-plus`（OpenAI 兼容接口，可替换其他兼容网关）
- 录音转写：阿里云百炼文件转写，或本机 Windows 识别器

## 常见问题

**双击启动脚本一闪就退**：Python 或 Node 没装好，或未加入 PATH。先确认 `python --version`、`node -v`、`npm -v` 都能返回版本号。

**提示 `Unable to create process using ...python.exe`**：`py` 启动器还指着一个已经删掉或挪走的 Python 安装。执行 `py -0p` 看它登记的路径，重装 Python 或删掉残留的 `py.ini` 后重试；安装脚本会自动跳过失效的解释器，继续找下一个可用的 `python`。

**端口被占用**：先在任务管理器结束旧的 `python.exe` / `node.exe`，再重新启动。

**提示模型鉴权失败**：检查 `backend\.env` 的 `LLM_API_KEY`，改完重启后端。

**上传录音失败**：检查 `ASR_PROVIDER`、`DASHSCOPE_API_KEY`、`DASHSCOPE_WORKSPACE_ID`；文件转写对单个文件的大小和时长有限制。

## 关于 AI 协作

这个项目的代码由人与 AI 编程工具协作完成，分工是明确的：人负责需求边界、数据模型、溯源规则与验收标准，判断"什么算对、什么算错"；AI 负责脚手架、接口样板、组件与文案的批量改写。凡是模型生成的内容，都要先过一遍测试与人工复核才会留下。

具体的协作方式、几次关键纠偏（例如模型编造负责人、溯源错位）以及最终取舍，记录在 [`docs/AI协作说明.md`](docs/AI协作说明.md)。

## 结课提交材料

1. **可运行代码与使用说明**：本仓库源码（`main` 分支），一键启动的完整演示包见 [`v1.0.0` Release](https://github.com/plaer/meeting-minutes-demo/releases/tag/v1.0.0) 的 zip 附件，解压后双击 `启动.bat` 即可；
2. **3–5 分钟实机录屏**：[演示录屏](https://github.com/plaer/meeting-minutes-demo/releases/download/v1.0.1/meeting-minutes-demo-presentation.mp4)，连续录制未剪辑，含原文溯源、人工补齐、删除防护与导出；
3. **一页纸 AI 协作说明**：[AI协作说明-一页纸-严方号.docx](docs/AI协作说明-一页纸-严方号.docx)；逐条踩坑记录见 [`docs/AI协作说明.md`](docs/AI协作说明.md)；
4. **T2 测试记录**：[测试记录-T2-严方号.docx](docs/测试记录-T2-严方号.docx)，13 条操作记录，覆盖新增、更新、取消三类操作与两次报错处理；需求与测试的逐条对应见 [`docs/验收对照-T1-T2.md`](docs/验收对照-T1-T2.md)，自动化测试 72 项由持续集成执行；
5. **现场核验**：启动、演示、答疑，可按讲师要求现场改一处代码或调一次接口。

## 持续集成

每次推送到 `main` 或发起 Pull Request，GitHub Actions 会跑两件事：后端 `pytest`（72 项，使用临时数据库与假模型，不需要密钥），前端 `vue-tsc` 类型检查与生产构建。配置见 [`.github/workflows/ci.yml`](.github/workflows/ci.yml)。

本地自查命令：

```powershell
cd backend; .\.venv\Scripts\python.exe -m pytest -q
cd frontend; npm run type-check; npm run build
```

## 数据与隐私

仓库不包含任何真实录音、真实姓名或个人 API Key，`backend\.env`、数据库与运行日志均在 `.gitignore` 中；演示数据全部虚构。会议原文、上传录音与导出文件只保存在本机 `backend` 目录，除调用模型服务外不上传到其他位置。