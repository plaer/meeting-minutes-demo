# frontend —— 前端应用

Vue 3 + TypeScript + Vite + Element Plus 的多页原型：首页、会议库、新建会议（手动录入原文）、纪要详情（含待办勾选回写）。

> 状态：页面与交互已完成，数据来自后端内存 mock（含手动新建会议）；音频导入、条目抽取、条目编辑、导出尚未接入。

## 命令

```powershell
npm install          # 安装依赖
npm run dev          # 开发服务器，http://127.0.0.1:5173
npm run build        # vue-tsc 类型检查 + 生产构建，产物在 dist/
npm run type-check   # 只做类型检查
```

## 结构

```text
frontend/
├── index.html             # 挂载点、标题、favicon、描述
├── vite.config.ts         # 5173（strictPort）、监听 0.0.0.0、/api 代理到 8000
├── tsconfig.json
└── src/
    ├── main.ts            # 创建应用，按需注册 Element Plus 组件，挂 router
    ├── App.vue            # 导航 + RouterView（带淡入过渡）+ 页脚
    ├── router/index.ts    # /、/meetings、/meetings/new、/meetings/:id，兜底回首页
    ├── pages/
    │   ├── HomePage.vue         # 主张、统计、能力三卡、流程四步、时间面板
    │   ├── MeetingsPage.vue     # 搜索 + 状态筛选 + 会议列表 + 数据/接口说明
│   ├── MeetingNewPage.vue     # 新建会议：主题 / 时间 / 参会人 chip / 原文校验，POST 后跳详情
    │   └── MeetingDetailPage.vue# 纪要正文、条目溯源、会议信息、参与人、待办
    ├── api/
    │   ├── client.ts      # axios 实例：统一拆包与报错，支持 get/post/patch
    │   ├── time.ts        # GET /api/v1/time
    │   ├── meetings.ts    # 列表、详情、新建
    │   └── minutes.ts     # 纪要 + 待办勾选
    ├── components/
    │   ├── AppNav.vue            # sticky 深色导航，当前页金色下划线
    │   ├── ContourPlot.vue       # 首屏等高线纹样（原版视觉的复刻）
    │   └── CurrentTimePanel.vue  # 服务器时间条：大号时:分:秒 + 30 秒校准
    ├── types/index.ts     # 与后端接口对应的 TS 类型
    ├── styles/main.css    # 设计系统（墨绿/米纸/橄榄 + 方角细线 + 响应式）
    └── vite-env.d.ts
```

## 页面与路由

| 路由 | 页面 | 内容 |
| --- | --- | --- |
| `/` | HomePage | 墨绿首屏（等高线纹样 + 三行大标题 + 金色时间条 + 四格统计）、能力三卡、流程四步 |
| `/meetings` | MeetingsPage | 320ms 防抖搜索（服务端 keyword）、状态筛选（全部/已完成/生成中/草稿）、列表行（日期块、主题 chip、时间地点、状态与纪要条数）、空态 |
| `/meetings/new` | MeetingNewPage | 会议主题（0/100 计数）、会议时间（默认当前）、参会人（回车成 chip、可删）、会议原文（至少 50 字、可填示例）、取消/确认；201 落地后跳到详情 |
| `/meetings/:id` | MeetingDetailPage | 摘要与决议、四类条目（决议/待办/风险/议题，含发言人、时间戳、原话）、会议信息、参与人、待办勾选 |

## 交互细节

- 待办勾选：先乐观更新界面，再 `PATCH` 回写；失败自动回滚并提示，请求期间按钮禁用防重复点击
- 搜索与筛选：改关键词/状态后 320ms 触发一次请求，手动不留请求竞态（后一次请求覆盖前一次结果）
- 新建会议：前端先校验（主题必填、原文 ≥50 字）再 `POST /api/v1/meetings`，后端只落「会议 + 占位纪要」，条目抽取留空态；提交期间按钮禁用
- 时间面板：进入页面拉一次 `/api/v1/time`，之后本地每秒推进、每 30 秒校准；失败时保留旧值并给出排查建议

## 约定

- 代理：开发期 `/api` 由 Vite 代理到 `http://127.0.0.1:8000`，代码里只写相对路径，不写死域名
- 端口：`strictPort: true`，5173 被占用直接启动失败，避免局域网地址对不上
- 拆包：`api/client.ts` 拦截器把 `{code, message, data}` 拆成 `data`，业务代码直接拿对象
- 报错：非 0 的 `code` 与网络异常都在拦截器里统一抛 `Error`，页面只负责展示
- 类型：`src/types` 与后端 `backend/app/schemas` 保持同步，改接口两边一起改
- Element Plus 按需引入：`main.ts` 只注册实际用到的组件并逐个引样式，构建产物约 JS 226KB / CSS 59KB
- 样式：全部集中在 `styles/main.css`，页面里不写 `style` 属性；断点 1020 / 760 / 560
- 视觉母题：墨绿整块 `.band`（导航、首屏、二级页头部同色连成一片）+ 等高线纹样 + 金色点缀；纸色区只承载内容，靠细线与留白分层
