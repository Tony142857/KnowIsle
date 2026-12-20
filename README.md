# 知屿 KnowIsle · 智能课程知识社区

> 以学生社区为驱动、以结构化 RAG-AI 为学习引擎的大学课程知识平台。
> 详细设计见《知屿-智能课程知识社区-项目文档.md》（v3.13.0）。
> 进度跟踪见 [docs/开发进度与目标.md](docs/开发进度与目标.md)（每迭代更新）。

技术栈：FastAPI + Jinja2/HTMX/Alpine.js + Tailwind CSS 3 / esbuild（Docker 多阶段预编译）+ GSAP 3.12.7（含 ScrollTrigger & Flip）+ Lenis 1.1.20 + Floating UI 1.6.13 + canvas-confetti 1.9.3 + KaTeX 0.16.47 + ECharts 5.6.0（双主题） · PostgreSQL 16 · Redis 7 · SeaweedFS（S3） · Chroma · ARQ · Docker Compose

## 当前状态

**字体系统焕新（2026-12-20）**：以「编辑部手账」为方向重建五层中西文字体角色，全部自托管、零运行期外联，并保留离线可用与 `font-display: swap`。① **题签大标题**：Fraunces（拉丁/数字）× 霞鹜文楷 700（`KnowIsle WenKai` 完整字库，覆盖动态课程名、昵称与帖子标题），用于页面主标题、Hero 大标题与登录页主标题，手写笔意与插画风格形成清晰辨识；② **分节标题与数字**：Fraunces（拉丁/数字，含真斜体）× Noto Serif SC 思源宋体（中文），用于栏目名、卡片标题、日期与统计数字，让宋体的书卷气与文楷题签形成层次；③ **正文与界面**：Manrope（拉丁）× Noto Sans SC 思源黑体（中文），用于正文、导航、按钮、表单与图表文字；④ **手写小标**：霞鹜文楷 500（按项目模板字符裁剪为约 209 KiB 子集），只用于「知屿」品牌字、页眉小标题、手册标签与寄语，不进入长正文；⑤ **代码**：继续使用 JetBrains Mono。新字体源文件与 OFL 许可位于 `app/web/static/fonts/`，`app/main.py` 补齐 woff2/woff MIME，`deploy/nginx.conf` 为 `/static/` 单列高吞吐限流，避免多切片中文字体首屏并行加载被通用限流误伤。

**体验优化补丁（2026-12-19，零数据库迁移）**：个人知识库支持本人删除资料 / 课程 / 学期，以及页面顶部「清空个人知识库」一键删除全部本人学期、课程、资料与索引（所有登录角色可用；仅限个人知识库，已上架公共库的副本保留，审核中的投稿随清空撤回）；PPT 课件按「一个课件一个章」组织、每课程章节上限 10；复习工具章节选择上限由 50 降为 10。历史章节可用 `scripts/normalize_personal_chapters.py` 重建。页面脚本改为版本化 URL 且页面/静态资源 `Cache-Control: no-cache`，避免升级后浏览器继续执行旧 JS。

**公共课程删除（2026-12-19）**：管理员后台「空间管理 → 公共课程空间」及管理员查看公共课程详情页新增「彻底删除」入口（`DELETE /api/admin/courses/{course_id}`）。删除课程与教学资料/资源/索引；课程下帖子与 AI 问答历史保留并解除课程关联；不追回已发放贡献分；不影响任何人的个人知识库。

**专业管理（2026-12-19）**：管理后台「空间管理」新增「专业管理」面板（`GET /api/admin/majors`、`DELETE /api/admin/majors/{major_id}`），可新增/删除专业并查看课程空间、用户、帖子引用计数；仍有课程空间的专业需先删除课程。删除专业会解除用户与帖子的专业标记并保留内容。课程空间页管理员可见「管理专业」入口；`/majors` 页面专业卡片由专业数据直接驱动。

**v1.6 结项展示终极美学版（「温润极光玻璃风」、4 层克制指针特效与全栈实跑封板）**（2026-12-18，feature 分支，实施蓝图见 [docs/v1.6开发与优化计划.md](docs/v1.6开发与优化计划.md)）：
- **温润极光玻璃视觉体系与新品牌标识**：采用「方案 C · 温润极光玻璃风（晨屿·柔光玻璃 light 默认 × 夜屿·深海极光玻璃 dark）」，清理点阵噪点与重外框套娃（页面层级 ≤ 2 层）；确立「叠影琉璃书屿」全新 SVG 品牌 Logo（`favicon.svg` + `client/assets/icon.ico` + 8 款琉璃岛屿头像 `island-[1-8].svg`）；全站 83 枚 UI 图标经 Lucide 官方矢量包统一为 `1.75px` 细线体系并重塑极简玻璃微章空态。
- **全本地化构建、4 层指针特效与平滑滚动**：Docker 多阶段（`node:22-alpine` + `esbuild` + `postcss`）产出双静态产物——`app/web/static/dist/app.css`（85,653 字节，SHA-256 `032de8a5f754dc083b0fa03b3fa61aef544e71906eca6c368c6df2269db03e0e`）与 `app/web/static/dist/fx.min.js`（37,340 字节，SHA-256 `7068406977e0eed6aa5acce58be9d74fedd56499e18778e1c8f1494b7240c26e`）；按需加载并锁仓 8 大前端库（GSAP 3.12.7 + ScrollTrigger + Flip、Lenis 1.1.20、Floating UI 1.6.13、canvas-confetti 1.9.3、KaTeX 0.16.47、Outfit 5.2.5 + Plus Jakarta Sans + JetBrains Mono）；桌面端落地 L1 极光流体阻尼画布 `#zy-aurora-canvas` + L2 玻璃高光边界折射 + L3 控件微磁吸 `±4px` + L4 展台轻 3D 倾角 `±2.2°`，严格配合 `prefers-reduced-motion` 跳过重脚本与 `data-lenis-prevent` 内部滚动隔离。
- **架构 1 首页重构与全站 26 模板深度焕新**：废除首页右侧星座图谱与多网格堆砌，升级为「居中高定 Hero + ⌘K 玻璃搜索舱 + 同色系无缝 3-Tab 产品能力实时体验台（AI 溯源问答 / 考前智能自测 / 课程共建沉淀）+ 真实 `featured_courses` SSR 精选课程岛屿 + 4 格入口条 + 8:4 黄金比例热帖动态区」；课程空间支持章节知识树独立滚动 + `Flip` 网格/列表平滑重排；帖子采纳/悬赏结算触发 `canvas-confetti` 礼花动效；管理后台「运营看板」打破三层套娃，直铺 6 枚玻璃 KPI 卡与双主题毛玻璃提示框 ECharts 7 天趋势图（配套 `seed_demo.py` 近 7 天平滑曲线分布）。全站 26 模板严格维持 0 内联脚本/事件/`style=`/外链、0 硬编码色板与 Nginx CSP 合规。
- **全量质量门禁与真实 LLM 实跑**：镜像升级为 `knowisle-app:1.6.0`（7 容器运行、`/healthz` 返回 `{"status":"ok"}`，零数据库迁移、API 契约零破坏）；容器内 Ruff 全绿；`pytest --cov=app` **688 passed, 4 skipped**（行覆盖率 **88%**）；隔离真实 PG 并发集成 **1 passed（3.24s）**；离线 RAG 黄金集评测 **8/8 门槛全 true**（frozen Recall@5 = 0.8125 / optimized `chunk_recall@5` = 0.8646、`hit@1` = 0.875、`mrr` = 0.8854、`ndcg@5` = 0.8640、权限泄漏 0、拒答率 1.0）；Node 前端与动效契约 **34 passed, 0 failed**；Playwright + axe-core 容器内全量验证 **4 passed（585.81s）**——覆盖 19 页面 × 5 视口（360/390/768/1280/1440px）× 5 角色 × 浅/深双主题（axe 0 critical/serious、CSP 正常）、键盘/200% 缩放/forced-colors/reduced-motion、Aurora 画布与三 Tab 展台交互、课程网格/列表 Flip 切换以及**真实 DeepSeek API 全链路**（LaTeX 流式问答 + `.katex` DOM + 原文溯源 + 历史回放 + 复习大纲/习题 + 投稿协审终审 + 发帖 AI 首答/摘要 + 双主题 ECharts 看板）；桌面客户端同步升级打包至 **1.6.0**。演示数据库已恢复 `seed_demo.py --reset --with-materials` 干净满血状态。

### 视觉预览（v1.6 精选实机截图）

| 场景 | 预览图 | 说明 |
| --- | --- | --- |
| 首页 · 晨屿浅色 / 夜屿深色 | [home-light-desktop.png](docs/images/v16/home-light-desktop.png) · [home-dark-desktop.png](docs/images/v16/home-dark-desktop.png) | 温润极光流体背景、叠影琉璃书屿 Logo、居中 Hero 舱与 3-Tab 实时体验台 |
| 登录页 · 极光玻璃分屏 | [login-light-desktop.png](docs/images/v16/login-light-desktop.png) | 双栏毛玻璃认证卡、三步进度指示与零噪点极光视觉 |
| 课程空间 | [course-light-desktop.png](docs/images/v16/course-light-desktop.png) | 左树 `data-lenis-prevent` + 琉璃胶囊 Tab + 网格/列表 Flip 切换 |
| AI 问答 · 浅色 / 深色 / 移动端 | [chat-light-desktop.png](docs/images/v16/chat-light-desktop.png) · [chat-dark-desktop.png](docs/images/v16/chat-dark-desktop.png) · [chat-mobile.png](docs/images/v16/chat-mobile.png) | Studio 玻璃控制条、历史抽屉、真实 DeepSeek + KaTeX 公式渲染与 390px 响应式 |
| 审核工作台与双主题运营看板 | [review-desktop.png](docs/images/v16/review-desktop.png) · [admin-light-desktop.png](docs/images/v16/admin-light-desktop.png) · [admin-dark-desktop.png](docs/images/v16/admin-dark-desktop.png) | 终审工作台与去套娃 6 KPI 玻璃卡 + 双主题 ECharts 近 7 天趋势图 |

**v1.5 结项终极版**（2026-12-14，feature 分支，[docs/v1.5开发与优化计划.md](docs/v1.5开发与优化计划.md)）：完成「晨屿」浅色 ×「夜屿」深色双主题体系、Tailwind CSS Docker 多阶段预编译取代 Play CDN（`app.css` 77,183 字节）、本地化 GSAP/KaTeX/自托管字体、全站 26 模板重写、⌘K 全局命令面板、问答历史抽屉、交互式复习单选判分、个人头像与资料编辑及 `seed_demo.py --with-materials`；Ruff 全绿、pytest 681 passed + 3 skipped（88%）、PG 并发 1/1、RAG 8/8 gates、Node 30/30、Playwright 3/3（546.77s）、客户端 1.5.0；git tag `v1.5`。

**v1.4 交互与显示复核**（2026-11-19，feature 分支，重点检查交互逻辑与页面显示）：在 v1.4 视觉/交互基座上完成第三轮全量复核，**不新增 API 路径**，仅给 `GET /api/posts/{id}` 增加可选 `count_view=false` 查询参数。修复：①**浏览量被轮询刷高**——AI 首答/经验摘要状态轮询改为 `count_view=false`，轮询不再重复计入 `view_count`；②**悬赏徽章重复**——求援帖采纳后同时显示“悬赏 N 分”与“已结算”，现只保留“已结算”；③**局部计数不刷新**——个人库上传资料后课程卡“份资料”、新建课程后学期“门课程”即时同步；④**发帖页返回链过期**——切换板块或恢复草稿后页头返回链/板块名同步更新；⑤**后台过滤残留**——课程审批/停用后按当前状态过滤重新拉取，不再留下过期行；⑥**可访问性与显示**——经验长廊 AI 摘要折叠标题对比度（axe serious）、个人中心自定义 Key 首屏表单闪现、课程申请/标签/克隆课程/经验模板字段缺失 label；⑦**关帖交互**——已关闭帖子隐藏评论回复入口，服务端仍保留最终校验。验收：容器内 Ruff 全绿；pytest **662 passed + 2 skipped**（覆盖率 87%）；Node 前端契约 **15/15**；Playwright 非 AI 门槛 **2/2**（全页面/axe/控制台/外联/横向溢出 + 键盘/200% 缩放/forced-colors/reduced-motion；19 页面 × 5 视口 × 5 类角色，axe 0 critical/serious、控制台 0 错误、0 外联），另人工走查登录/建课/上传/投稿/协审/终审/发帖/采纳/收藏/关注/搜索/管理后台/移动端；真实 DeepSeek Key 仍 401，AI 相关功能按 Owner 要求跳过验收。版本仍为 v1.4；数据库保留 `seed_demo.py` 演示数据（管理员 `20230001` + 4 个演示账号 + 5 个专业 + 3 门公共课程 + 9 篇演示帖），本轮临时账号/课程/文档/资源/帖子已清理；镜像 `knowisle-app:1.4.0` 重建后同步，`v1.4` tag 重指最终提交（不推送远程）；服务器仍为可选增补，不在本次目标内。

**v1.4 现代知识平台前端全面升级**（2026-10-26，feature 分支，前端与质量门槛为主，未新增/删改 API 路径与请求响应结构）：**语义设计令牌 v4**（surface/text/border/status 与 CSS 变量统一映射，全站 slate/red 等色板工具类清零，正文/辅助文字/焦点达到 WCAG AA，翡翠绿 favicon）· **全站页面骨架**（19 个页面统一内容宽度/Tab/筛选/空错态；16 个内容页接入共享页头，首页/登录/404 使用专用页头）· **组件体系与去重**（`_components.html` 8 个宏 + `render.js` 模板克隆渲染，课程卡/章节节点/评论节点/个人库课程卡消灭 JS 字符串 DOM，管理后台改为同一份响应式数据结构）· **内容优先排版**（display/title/card-title/body/caption/num/code 字级，46rem 阅读宽度、数字表格对齐、代码与长 URL 防溢出）· **Motion One 10.18.0 本地按需动效**（150~250ms，页头/卡片/Tab/弹窗/引用高亮，reduced-motion 全降级）· **按需加载与无障碍**（marked/DOMPurify/highlight 仅 5 个 Markdown 页面加载、ECharts 仅运营看板 Tab 动态加载、44px 目标、360~1440px、200% 缩放、forced-colors、键盘 Tab、axe 无 critical/serious）· **容器化浏览器质量门槛**（Playwright + axe-core 覆盖 19 页面 × 5 视口（匿名/学生/协审/共建/管理员 5 类角色），控制台/外联/CSP/截图）· 修复草稿双实现、聊天异常引用空数组、新课程共享卡片初始化、个人中心未配置 Key 空值、首次问答额度预检唯一键锁，以及 Gunicorn SSE 默认 30 秒超时问题；验收 Ruff 全绿 + pytest **660 passed + 2 skipped**（覆盖率 87%）+ Node 前端契约 13/13 + 浏览器测试 3/3（AI 步骤本地 mock；真实 DeepSeek Key 本次 401）；镜像 knowisle-app:1.4.0；git tag v1.4

**v1.4 全量复核与纠错**（2026-10-26，feature 分支）：项目文档修订至 v3.11.1，接口归并尾斜杠后明确为 87 个操作 / 75 个资源路径；严格区分已实现能力与后续演进。修复首次建档唯一约束并发冲突、信用裁决行锁、QA 自问自答与新评论即时采纳资格、免费下载奖励异常误吞、每日榜单空键残留，以及停用公共课程在资源列表/详情/预览/下载/评分/克隆/投票/收藏/举报/搜索/动态流/原文溯源中的越权可见问题；移除未使用的 Python Markdown 依赖。常规 pytest 658 passed + 2 skipped（覆盖率 87%），真实 PostgreSQL 并发集成 1/1，Node 前端契约 13/13，离线 RAG 八项发布门槛全通过；`mixed` 双来源受课程 scope 限制，按实际能力记录而不伪造演示承诺。

**v1.4 发版前二次复核**（2026-10-26，feature 分支）：项目文档修订至 v3.11.2；按文档、代码、迁移、配置、测试与容器现状二次核对，并彻底清理全部演示/测试数据与账号，当前数据库仅保留管理员 1 个账号（`scripts/seed_demo.py` 可按需重建演示数据）。修复：终审派生 public 副本的 embedding 未回查挂载章节标题（结构路径丢失）、课程贡献榜付费下载支出与每日 SQL 对账口径不一致、帖子详情 SSR 引用快照未绑定当前帖子（相同 AI 正文可能歧义）、协审改派/超时扫描在已有部分意见但无新协审员时任务可能永久停在协审阶段、终审阶段冲突误返回 404、举报处理缺少行锁、首次登录 need_profile 将选填年级/专业误列为必填、上传者下载自己的付费资源仍被扣分。最终验收：Ruff 全绿；pytest **660 passed + 2 skipped**（覆盖率 87%），真实 PostgreSQL 并发集成 1/1，Node 前端契约 13/13，离线 RAG 八项 gate 全 true；浏览器门槛 **3/3**（本地 OpenAI 兼容 mock 验证 UI/SSE/引用链路；`.env` 中真实 DeepSeek Key 本次返回 401，需 Owner 更新后复跑真实模型验收）；容器 7 服务运行，postgres/redis/seaweedfs 容器级健康检查通过，app `/healthz` 正常，迁移 head 仍 `c7e91a4f2b63`。桌面客户端已在 Docker+Wine 内构建 one-folder exe 并完成 `--check`，产物见 `client/dist/知屿/`。

**v1.3 交互可用性与评测驱动 RAG 优化**（2026-10-25，feature 分支）：**全站交互可达性**（统一 idle/loading/success/empty/error 与 `aria-busy`/`role=alert`、可关闭 toast、跳正文与 `aria-current`；登录/发码原生 form + 安全站内 `next` 回跳；课程资源搜索分页与 URL 可恢复 Tab/章节、付费下载余额确认、原文返回/块内搜索；个人库拖拽上传 + 真实进度 + 轮询恢复 + 失败重传 + 投稿阶段/驳回理由；问答 SSE 停止/重试/保留问题/额度范围、复习防旧响应与证据跳转；发帖 Markdown 预览/计数/课程预选/`ZY.drafts` 本地草稿与离开保护、QA 改采/自响应禁采纳、资源/帖子/评论举报入口、通知锚点；个人中心中文原因与加载更多；协审 409 退避/裁决确认/改派保留、终审懒加载与管理 Tab URL 化）· **后端配套**（Office 投稿阶段预览 + 幂等重试、终审/直审副作用可恢复、审核/社交行锁与唯一冲突幂等、`documents.parse_error` 安全文案、个人库审核上下文、经验帖背景服务端校验、AI 首答/摘要重试、检索 trace）· **评测驱动 RAG**（72 条黄金集 3 课程/4 格式/三 scope/tune-frozen；`章节 > 小节 > 正文` 进入 embedding/Prompt、`TARGET_MIN` 生效、长文二级切分与硬上限；粗召回全局补充与可解释 fallback、单路降级；unigram/bigram 对照 + RRF 网格；低词面覆盖语义证据更高相似度门槛、无答案拒答、AI 首答证据快照、复习本章约束与习题校验；`retrieval_metrics` 观测与 Bad Case 分类）· 迁移⑨（解析错误/AI 证据/检索指标，正反向验证）· 容器内 Ruff 全绿 + pytest **630 passed**（覆盖率 86%）+ Node 前端契约 12 项；真实 PG 并发集成与 Chroma 全量重建（23 文档/82 chunks/58+24 向量）通过；离线评测 frozen Recall@5 0.8125、nDCG@5 0.811（基线 0.542/0.496），不可回答拒答率 1.0、权限泄漏 0；镜像 knowisle-app:1.3.0；git tag v1.3
**v1.2 前端视觉精致化**（2026-10-11，feature 分支，纯模板/静态资源层、不动后端）：**设计体系 v3**（设计令牌 v3——text-title/text-card-title 字级阶梯 + gap-section 间距令牌；main.css 新增 .card-tinted 渐变重点卡 / .card-accent-left 精华边条 / .btn 按下压缩 / .btn-loading 内置 spinner / .d-80·150·300 延迟工具类）· **图标与插画体系**（`_icons.html` 图标字典宏 64 枚集中管理，▲▼★☆✓ Unicode 图标全站清零、投票/收藏/评分改 SVG pill；`_illustrations.html` 四个岛屿系空状态插画；`_page_header.html` 页头宏替换全站 9 处复制粘贴页头）· **全站 24 模板逐页精雕**（专业/课程卡图标徽标化、个人中心成长看板渐变头卡、帖子卡元信息图标化、评论树降噪、管理后台中文表头去 uppercase + 指标卡品牌色分层 + 窄屏卡片降级、搜索结果卡类型图标、个人库文件类型图标、登录页移动端品牌头条）· **微交互**（列表 stagger 入场、toast 进度条 + 滑出退场、confirmModal danger 变体）· **一致性清账**（emerald-/amber- 硬编码清零、内联 style 属性清零、评分星星 aria 语义修正、标签云频次 aria-label）· 容器内 ruff + pytest 538 例全绿，镜像 knowisle-app:1.2.0，git tag v1.2
**v1.1 优化版本**（2026-10-10，feature 分支）：**前端全面升级「翡翠绿·海岛」设计语言**（设计令牌 v2：brand 翡翠绿十档 + accent 暖沙十档 + 卡片阴影/圆角/动效令牌；main.css 公共组件类 .btn/.badge/.card/.input-base/.empty-state/.skeleton；全站 24 模板改版——导航药丸高亮、首页 Hero 海浪 + 数字滚动、登录/404 重设计、列表卡片化 + 相对时间 ZY.relTime、消灭整页 reload 与"加载中…"文字态改骨架屏）· **交互统一与可访问性**（全站 fetch 收口 ZY.api 统一错误透传带状态码、confirmModal 替代原生 confirm/prompt、ZY.bindModalA11y 模态框焦点圈定/Esc/焦点还原、:focus-visible 品牌色焦点环、prefers-reduced-motion 降级）· **后端逻辑完善**（AI 额度原子扣减行锁、个人库上传 MD5 部分唯一索引幂等、投票/评分/下载计数竞态收口、RRF 显式权重 0.65/0.35 + mixed 双路粗召回 + BM25 Redis 版本戳跨进程失效、feed 按 approved_at 上架时间排序、AI 首答 HTTPException 早退、上传 chapter_id 显式 422）· 新增迁移⑦⑧（uq_documents_owner_md5_personal、resources.approved_at 回填）· 修复两处真实 bug（ZY.api 401 误跳登录页清空表单、时间炸弹测试）· 测试 519→538 例全绿，镜像 knowisle-app:1.1.0，git tag v1.1
**v1.0 答辩演示定稿**（2026-10-02，M3 里程碑达成）：**前端体系 v1.0**（设计令牌统一 tailwind.config + main.css、全站 17 模板零内联脚本——页面 JS 外置 `static/js/pages/*.js`、vendor 新增 highlight.js 代码高亮、全局 toast、毛玻璃导航与页脚改版、列表摘要剥离 Markdown 标记）· **安全收尾**（nginx CSP 正式启用——script-src 含 'unsafe-eval' 为 Alpine 标准构建必需、logout 改 POST、Dockerfile 非 root 运行 uid=999）· seed_demo 扩展（9 篇演示帖：预填 AI 首答 + 采纳计分 / 结构化经验帖 + 预填 AI 摘要 + 精华 / 悬赏托管，积分双写配平）· 客户端打包资产完善（NSIS 修复 + 版本 1.0.0 + 一键打包清单，实际打包按 Owner 决定不执行）· 云端部署按 Owner 决定搁置（标注后期增补，v1.0 以本地可交付演示为目标）· 新增 [docs/接口契约.md](docs/接口契约.md)（82 接口逐条契约，代码为准）与 [docs/演示剧本与检查清单.md](docs/演示剧本与检查清单.md)（四幕剧本 + 断网兜底）· 演示主线 E2E 19 项真实环境实跑通过，测试 503→519 例全绿，镜像 knowisle-app:1.0.0
（此前 v0.9 交付完善，2026-10-02）：复习工具落地（`POST /api/review/outline` 复习大纲 + `POST /api/review/quiz` 考点习题，复用问答双通道/额度/落库口径，新页面 `/library/review`；期末串讲留二期）· 章节树 AI 校验落地（解析后附加层，结论写 worker 日志、异常降级不阻塞主流程）· 协审口径修正（多数决只计当前有效指派人、预览授权收紧 co_review 单阶段）· seed_demo.py 演示种子脚本（4 演示账号 + 3 门公共课程章节树，幂等 + --reset 保护）· 前端体系化改版（CDN 全部本地化钉版本断网可演示、Markdown 渲染统一 + DOMPurify 白名单、移动端汉堡导航与响应式补齐、首页改版 + GET /api/feed）· 合规修复（悬挂 tag 重打、SQLAlchemy `.any()`→`any_()`、死代码/死依赖清理），测试 469→503 例全绿，镜像 knowisle-app:0.9.1
（此前 v0.9，2026-10-01）：测试加固（pytest-cov 入工具链，测试 189→469 例全绿；核心模块检索/审核/积分行覆盖率 100%，整体 43%→83%，超额达成 §18.1「核心 ≥80%、整体 ≥60%」）✅ · 安全审计（SECRET_KEY 弱默认值拒绝启动、验证码回显默认关闭 + 日志脱敏 + 连续 5 次错码作废 + 发码 IP 限流、自定义 Key base_url SSRF 防护、Session Cookie Secure 配置项、JWT TTL 默认收紧 7 天→2 小时、兑换/下载积分加行锁、ILIKE 通配符转义、nginx 安全响应头 + /api/auth 与 /api/chat 限流）✅ · 性能优化（第 6 个迁移 e5f2b8c41d09 补 8 个索引、BM25 索引按课程缓存 + 打分卸载事件循环、platform_config 30s TTL 缓存、Chroma 集合 ID 缓存 + 连接复用、预览/下载改真流式 StreamingResponse、帖子列表聚合限定本页、会话续期 GETEX 单往返）✅ · 桌面客户端打包资产就绪（PyInstaller spec + NSIS 完整脚本 + 打包文档，实际打包留 v1.0）
（此前 v0.8：全站搜索（帖子/资源 ILIKE、标题命中优先于正文再按时间排序、板块/课程/专业过滤、/search 页 + 导航搜索框）· 信用阶梯处罚自动执行（<80 行为冷却 429 含剩余秒数 / <60 禁言 403 含截止时间 / <40 冻结 401，回升自动解除 + 禁言到期惰性解除，users.muted_until 新列迁移 d1e5f7a29c03）· 举报处理（四类目标幂等举报 + 管理端 open→processing→resolved/dismissed 状态机 + report_result 通知 + report_handle 审计）· 运营看板（/api/admin/dashboard 四分组 + ECharts 7 天趋势））
（此前 v0.7：经验长廊（结构化模板发帖 + AI 摘要异步生成、标签云/届别过滤/精华区、精华标记作者 +30 每帖一次）· 资料求援（悬赏托管/评论响应/采纳结算，禁自采纳与结算后改采）· 四板块全部开放、posts.ai_summary 新列 · 检查加固：采纳/精华/悬赏三处读-判-写加行锁封堵并发透支与重复结算）
（此前 v0.6：收藏/关注（资源/帖子收藏含 fav_count 同步、课程/用户关注，幂等开关语义）· 订阅类通知（终审上架自动通知课程关注者 new_resource）· 管理后台完整版 `/admin`（用户治理：角色任命/信用裁决限幅 0~100 + credit_logs 留痕；空间管理：专业导入/课程审批停用；平台配置：新增第 26 表 platform_config，AI 日额度/兑换汇率/协审时限在线调整 + 审计）· 个人中心新增「我的收藏/我的关注」卡片、课程页关注按钮、资源/帖子页收藏按钮）
（此前 v0.5：问答贴 + AI 首答（异步生成、带引用溯源）· 评论/点赞/采纳（自问自答不计分）· 成长体系完整版（等级升级 + Redis 实时贡献榜 + 每日对账 + 下载积分 80% 上传者分成）· AI 额度贡献分兑换 + 用户自定义 Key（Fernet 加密、qa_logs 双通道溯源）· 协审 48h 超时自动重指派 + 管理员改派/直审 · 公共资源克隆进个人库）
（此前 v0.4：公共库投稿→三级审核→上架全流程 · 自动预检（格式/MD5 查重/敏感词/AI 初评）· 资源预览/下载/评分 · 章节摘要回填启用粗召回）
（此前 v0.3：个人库 RAG 全链路端到端可用（M1 里程碑）——四格式解析 + 语义切块 · 本地 bge 向量化（模型烘焙进镜像）· 双库 RRF 融合检索 · SSE 流式问答 + 引用溯源 · 个人库三页面 · AI 日额度）
（此前 v0.2：邮箱降级认证 · Redis Session + JWT 双通道 · RBAC 四角色门控 · 专业名单导入 · 课程空间结构）
进度详情见 [docs/开发进度与目标.md](docs/开发进度与目标.md)。

## 快速开始（开发 / 演示环境）

前置：已安装并启动 Docker Desktop（Windows 11 + WSL2）。

```bash
# 1. 准备环境变量（首次）
cp .env.example .env   # 然后编辑 .env，至少填入 SECRET_KEY 与 OFFICIAL_LLM_API_KEY

# 2. 一键构建并拉起全部服务（app / worker / postgres / redis / seaweedfs / chroma / nginx）
docker compose -f deploy/docker-compose.yml up -d --build

# 3. 验证
curl http://localhost:8080/healthz        # {"status":"ok"}
# 浏览器访问 http://localhost:8080         # 首页
# SeaweedFS Filer 界面 http://localhost:8888  # 对象存储文件浏览（调试）

# 4. 初始化（首次）：创建管理员 + 导入专业名单（v0.2 起）
docker compose -f deploy/docker-compose.yml exec app python scripts/create_admin.py \
  --student-no 20230001 --nickname 管理员 --email admin@stu.example.edu.cn
docker compose -f deploy/docker-compose.yml exec app python scripts/init_majors.py scripts/majors.example.csv

# 4.5 灌入完整演示数据（推荐，v1.6 满血演示态，含平滑近 7 天活跃曲线）：
#     4 演示账号 + 3 门公共课程章节树 + 9 篇演示帖 + 3 份演示课件/12 切块 + 2 关注 + 2 问答
docker compose -f deploy/docker-compose.yml exec app python scripts/seed_demo.py --with-materials

# 5. 登录：浏览器打开 http://localhost:8080/login ，输入学号 + 上一步绑定的邮箱；
#    开发期为假通道；仅在 .env 显式设置 EMAIL_CODE_ECHO=true 时，验证码才回显在页面
#    并写入 app 日志。默认值为 false，生产环境不得开启回显。

# 6. 个人库体验（v0.3 起）：登录后进入 http://localhost:8080/library
#    新建学期/课程 → 上传课件（pdf/pptx/docx/md）→ 解析完成后点「AI 问答」
#    流式提问，回答中的引用可点击跳转原文溯源页高亮对应文本块

# 7. 公共库体验（v0.4 起）：个人库文档点「投稿到公共库」→ reviewer 账号到
#    http://localhost:8080/review 协审 → admin 到 http://localhost:8080/admin/review 终审
#    → 课程空间「资料库」Tab 查看 / 在线预览 / 下载 / 评分
#    注：reviewer 角色由管理员在管理后台「用户治理」任命（v0.6 起）：
#    http://localhost:8080/admin → 用户治理 → 角色任命

# 8. 社区体验（v0.5 起）：http://localhost:8080/boards/qa 发问答贴 → AI 首答自动生成
#    （带引用溯源）→ 同学评论/点赞 → 帖主采纳；资源详情页可「克隆到个人库」；
#    个人中心 http://localhost:8080/me ：成长看板 / AI 额度兑换 / 自定义 Key / 通知

# 9. 社区闭环体验（v0.6 起）：课程空间页「关注课程」→ 该课程新资料上架时收到
#    站内通知（new_resource）；资源/帖子详情页可收藏；个人中心「我的收藏/我的关注」
#    管理；管理员后台 http://localhost:8080/admin ：用户治理（角色任命/信用裁决）、
#    空间管理（专业导入/课程审批）、平台配置（AI 日额度/兑换汇率/协审时限在线调整）

# 10. 经验长廊与资料求援（v0.7 起）：http://localhost:8080/boards/experience 按结构化模板
#    （背景/时间线/经验要点/避坑提示）发帖，AI 摘要自动生成（真实 DeepSeek，列表折叠卡/
#    详情卡片展示）；管理员/共建者可将经验帖标记为精华（作者 +30 分）；
#    http://localhost:8080/boards/bounty 发布求资料需求并悬赏贡献分，他人评论响应、
#    帖主采纳后赏金自动转给响应者（双方收站内通知）

# 11. 全站搜索与治理（v0.8 起）：导航栏搜索框或 http://localhost:8080/search
#    全站搜索（帖子/资源分组结果，支持板块/课程/专业过滤）；管理后台
#    http://localhost:8080/admin 新增「举报处理」「运营看板」（ECharts 7 天趋势）两 Tab；
#    信用低于阈值自动阶梯处罚（<80 行为冷却 / <60 禁言 / <40 冻结，信用回升自动解除）

# 12. v1.3 交互与可恢复性体验：任意列表失败可重试、上传刷新后继续轮询、
#    投稿页显示预检/协审/终审阶段与驳回理由、Office 审核前可预览、
#    发帖草稿刷新不丢、问答失败保留问题可重试、资源/帖子/评论可举报

# 13. RAG 离线评测 / 索引重建（容器内执行，不调用外部 LLM）
docker compose -f deploy/docker-compose.yml exec app python scripts/evaluate_rag.py --grid \
  --output tests/fixtures/rag_eval/report.json
docker compose -f deploy/docker-compose.yml exec app python scripts/rebuild_rag_index.py --dry-run
# 真实重建（先备份、失败自动恢复）：
docker compose -f deploy/docker-compose.yml exec app \
  python scripts/rebuild_rag_index.py --yes --backup backups/rag/latest.json

# 13.5 v1.6 双主题浏览器与特效质量门槛（仅在测试容器安装依赖，不进生产镜像）
docker run --rm --add-host=host.docker.internal:host-gateway \
  -v "D:/desktop/ZhiYu:/srv/knowisle" -w /srv/knowisle \
  mcr.microsoft.com/playwright/python:v1.55.0-noble \
  sh -c "pip install -q -r requirements-dev.txt -r requirements-browser.txt && BASE_URL=http://host.docker.internal:8080 pytest -q tests/test_v16_browser.py -o cache_dir=/tmp/pytest_cache"
# 精选双主题截图保存于：docs/images/v16/（共 10 张，已取代并清理 docs/images/v15/）

# 14. 停止 / 清理
docker compose -f deploy/docker-compose.yml down          # 停止
docker compose -f deploy/docker-compose.yml down -v       # 停止并删除数据卷（慎用）
```

## 桌面客户端（v1.6，可选）

- 产物：`client/dist/知屿/知屿.exe`（PE32+ x86-64 GUI，4,433,574 字节）与同级 `settings.json`（整包 `23,644,994` 字节）；压缩包 `client/dist/知屿-1.6.0-win64.zip`（11,388,748 字节）。
- 校验：`知屿.exe --version` 输出 `知屿 KnowIsle 1.6.0`；`知屿.exe --check` 输出 `{"version":"1.6.0",...,"pywebview":"ok"}`。
- SHA-256：exe `c960815cd34549ab45d708c2f467a6c91c11b1caf27fd0cf18818cc0e099188b`；zip `0e3cca8856e53a80ad6e67a7783fc6f31247ee237b3dc01ad52027b82dc3212a`。
- 运行：先启动 Docker Compose 服务端，再双击 `知屿.exe`；客户端是联网薄壳，不是自带服务端的单文件程序。
- 构建/复现：`bash client/build_windows_in_docker.sh`（Docker + Wine + Windows Python，不写宿主机全局环境）；详见 [client/README.md](client/README.md)。

## 目录结构

```
app/            FastAPI 应用（api/ web/ core/ community/ identity/ moderation/ workers/ storage/）
frontend/       Tailwind CSS 3 + esbuild 源码与主题令牌（仅在 Docker node:22-alpine 阶段编译，宿主机不保留 node_modules）
client/         桌面客户端（pywebview 1.6.0；build_windows_in_docker.sh + version_info.txt + NSIS 脚本；dist/ 为构建产物）
alembic/        数据库迁移
deploy/         docker-compose.yml / nginx.conf / backup.sh / seaweedfs-s3.json
docs/           开发进度与目标.md / v1.6开发与优化计划.md / 接口契约.md / 演示剧本与检查清单.md / images/v16/
scripts/        init_majors.py / create_admin.py / seed_demo.py / evaluate_rag.py / rebuild_rag_index.py
tests/          pytest（含 test_v16_frontend.py / test_v16_browser.py）+ frontend_v13_pages.test.js / frontend_v15_core.test.js / frontend_v15_pages.test.js / frontend_v16_fx.test.js
```

## 开发约定

- Git 工作流：`main` 保护分支 + `feature/xxx` + PR（≥1 人 review，CI 通过才可合并）
- Commit 规范：Conventional Commits（`feat:` / `fix:` / `refactor:` / `test:` / `docs:`）
- 本地检查（均在容器内执行）：`ruff check app tests scripts && pytest -q`；前端页面脚本：`node --test tests/frontend_v13_pages.test.js tests/frontend_v15_core.test.js tests/frontend_v15_pages.test.js tests/frontend_v16_fx.test.js`
- 依赖分层：`requirements.txt` 为应用与 CI 共用；`requirements-ml.txt`（torch CPU + sentence-transformers）仅由 Dockerfile 装入镜像，应用代码对其一律惰性导入；`requirements-browser.txt`（Playwright 固定版本）仅供浏览器测试容器，不进生产镜像或 CI 默认依赖
- 镜像引用固定：自建镜像按版本号命名（当前 `knowisle-app:1.6.0`，发版时手动递增，禁止 latest）；五个第三方镜像与 Dockerfile 基础镜像均以 `@sha256` digest 固定。pip/apt 依赖尚未完全锁定，不承诺异地重建逐字节一致
- 前端资产与安全策略：Docker 多阶段（`node:22-alpine`）预编译 Tailwind CSS 至 `app/web/static/dist/app.css` 并通过 `esbuild` 打包互动/极光/滚动引擎至 `app/web/static/dist/fx.min.js`；前端依赖全部本地化于 `app/web/static/vendor/`（8 库：htmx/alpine/echarts/marked/purify/highlight.js/GSAP 3.12.7 + ScrollTrigger + Flip/Lenis 1.1.20/Floating UI 1.6.13/canvas-confetti 1.9.3/KaTeX 0.16.47 含字体）与 `app/web/static/fonts/`（当前排版：Fraunces、Noto Serif SC、Manrope、Noto Sans SC、霞鹜文楷子集、JetBrains Mono；旧版 Outfit、Plus Jakarta Sans 文件保留用于历史清单校验）、`app/web/static/avatars/island-[1-8].svg`；`theme-init.js` 置于 `<head>` 首位负责「晨屿」浅色（默认）×「夜屿」深色零闪烁初始化；**页面 JS 一律外置为 `static/js/pages/*.js` 并在 `{% block head %}` 内同步加载**（模板内禁止内联脚本、内联事件处理器、`style=` 属性及外部 URL，Jinja 注入走 x-data 单引号/双引号安全属性或 `<script type="application/json" id="page-data">` 惰性块）——严格满足 Nginx CSP
- 容器内跑测试务必以 root + 隔离缓存目录执行（`docker run --user root -e RUFF_CACHE_DIR=/tmp/ruff_cache -e COVERAGE_FILE=/tmp/.coverage ... -o cache_dir=/tmp/pytest_cache`），避免污染工作区
- Embedding 模型 bge-small-zh-v1.5 在镜像构建时预下载（经 hf-mirror），运行时 `HF_HUB_OFFLINE=1` 离线加载
- 数据库迁移：`alembic revision --autogenerate -m "..."`，迁移随 app 容器启动自动执行

## 演示数据（当前已灌入 seed_demo --with-materials）

当前数据库除管理员 `20230001`（`admin@stu.example.edu.cn`）外，已灌入 `scripts/seed_demo.py --with-materials` 生成的 4 个演示账号（学生 `20260001`、协审员 `20260101`/`20260102`、共建者 `20260201`）、5 个专业、3 门公共课程（含章节树）、3 份演示公共课件（12 个已索引切块）、9 篇演示帖、2 条课程关注与 2 条问答历史（可在 `/library/chat` 历史抽屉直接回放）。

重跑种子脚本是幂等的（已存在项全部 skip）；需要精确重建时：

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/seed_demo.py --with-materials
# 精确删除 seed 演示数据后重建（需显式确认）：
docker compose -f deploy/docker-compose.yml exec -e ALLOW_SEED_RESET=1 app sh -c \
  "python scripts/seed_demo.py --reset --with-materials"
```

完整账号与流程见 [docs/演示剧本与检查清单.md](docs/演示剧本与检查清单.md)。

## 许可

MIT
