# frontend —— 前端应用

会议纪要与项目信息助手的前端：Vue 3 + TypeScript + Vite，无 UI 组件库，样式由 `src/styles` 自带。

## 命令

```powershell
npm install          # 安装依赖
npm run dev          # 开发服务器 http://127.0.0.1:5173（/api 代理到 8000）
npm run type-check   # vue-tsc 类型检查
npm run build        # 类型检查 + 生产构建，产物在 dist/
```

前端默认连本机 `127.0.0.1:8000` 的后端，请先按根目录 README 启动后端，否则页面只有框架、没有数据。

## 页面与路由

| 路由 | 页面 | 内容 |
| --- | --- | --- |
| `/` | `HomePage` | 首屏主张、服务器时间面板、会议库统计、能力三卡、流程四步 |
| `/meetings` | `MeetingsPage` | 关键词搜索（防抖）、状态筛选、会议列表与空态 |
| `/meetings/record` | `RecordPage` | 录音导入：上传音频、发起转写、查看进度 |
| `/meetings/new` | `MeetingNewPage` | 手工新建：主题 / 时间 / 参会人 / 会议原文 |
| `/meetings/:id` | `MeetingDetailPage` | 摘要、会议决议、待确认议题、行动项；条目溯源与原文高亮；编辑留痕；导出 |
| `/meetings/:id/transcript` | `TranscriptPage` | 转写校对：机器稿与人工稿对照，低置信度句标注 |
| `/projects` | `ProjectsPage` | 项目列表与当前状态 |
| `/projects/:id` | `ProjectDetailPage` | 项目当前情况、待办任务、变更记录、待确认更新 |

路由采用分包：首屏只加载首页，其余页面按需 `import`，导航栏悬停时预取对应 chunk。

## 结构

```text
src/
├── main.ts                # 应用入口
├── App.vue                # 导航 + RouterView
├── router/index.ts        # 路由表、标题、预取
├── api/
│   ├── client.ts          # 原生 fetch 封装：拆统一包体、错误翻译、超时与取消
│   ├── meetings.ts        # 会议列表 / 详情 / 统计 / 新建
│   ├── minutes.ts         # 纪要条目、摘要、行动项状态
│   ├── audio.ts           # 录音上传与转写任务
│   ├── projects.ts        # 项目与变更记录
│   └── time.ts            # 服务器时间
├── components/            # AppNav、CurrentTimePanel、ContourPlot、骨架屏、空态、提示条
├── pages/                 # 上述 8 个页面
├── types/index.ts         # 与后端 schemas 对齐的类型
└── styles/
    ├── main.css           # 设计系统：墨绿 / 米纸 / 橄榄，方角细线，断点 1020 / 760 / 560
    └── redesign.css       # 页面层微调覆盖，统一间距、字号与卡片层级
```

## 约定

- 请求：全部走 `api/client.ts`，只写相对路径 `/api/...`，不写死域名；拦截层把 `{code, message, data}` 拆成 `data`，业务代码直接拿对象。
- 超时：普通接口 10 秒，模型相关 600 秒，上传 180 秒；搜索框连续输入时用 `AbortSignal` 取消上一笔请求，避免竞态。
- 报错：HTTP 状态在 `client.ts` 统一翻成中文提示，页面只负责展示与重试。
- 类型：`src/types` 与后端 `backend/app/schemas` 保持同步，改接口两边一起改。
- 样式：所有样式写在 `styles/` 中，页面内不写 `style` 属性；新页面的局部样式优先落到 `redesign.css`，不覆盖设计系统。
- 数字：统计值一律来自接口，不在前端写死。