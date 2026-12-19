"""种子 / 演示数据（§20.4）：演示账号、专业名单、示例课程章节树 + 演示社区内容。

社区内容（帖子/评论/点赞/采纳/精华/悬赏托管）为静态定义的演示文案，
面向计算机专业学生，保证首页动态流、四板块、搜索、标签云/精华区开箱即有内容；
判重键为「标题 + 作者」，计分全部 users.score 与 score_logs 双写，账实一致。

注意：冷启动资料内容为团队真实课件/笔记（W3 起成员各自上传），
本脚本不得用于生成伪装的"用户资料"（不创建 documents/resources）。

用法（容器内）：
  docker compose -f deploy/docker-compose.yml exec app python scripts/seed_demo.py
  # 精确删除本脚本创建的演示数据后重建（需显式确认）：
  ALLOW_SEED_RESET=1 python scripts/seed_demo.py --reset

幂等：不加 --reset 时纯追加，账号/专业/课程/章节/帖子已存在则跳过，可反复执行。
管理员账号由 scripts/create_admin.py 负责，本脚本不创建 admin。
"""

import argparse
import asyncio
import hashlib
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.engine.url import make_url

from app.community.bounty import SCORE_BOUNTY_ESCROW
from app.community.comments import SCORE_ANSWER_ACCEPTED, decide_accept_score
from app.community.experience import SCORE_POST_FEATURED, build_experience_content
from app.config import get_settings
from app.core.chunking import semantic_splitter
from app.core.embeddings import get_embedding
from app.core.indexing import EMBED_BATCH, index_document_chunks, invalidate_document_index
from app.core.parser import parse_by_file_type
from app.core.retrieval.coarse import COLLECTION_SUMMARIES
from app.core.retrieval.fine import invalidate_bm25
from app.core.structure import tree_builder
from app.identity.growth import level_for_score
from app.storage import object_store
from app.storage.db import SessionLocal
from app.storage.models import (
    AiQuota,
    AuthIdentity,
    Chapter,
    Chunk,
    Comment,
    Course,
    CreditLog,
    Document,
    Favorite,
    Follow,
    Major,
    Notification,
    Post,
    QaLog,
    Report,
    Resource,
    ResourceRating,
    ReviewRecord,
    ScoreLog,
    Semester,
    User,
    Vote,
)
from app.storage.vector_store import COLLECTION_PUBLIC, get_vector_store
from scripts.init_majors import import_majors, parse_csv

MAJORS_CSV = Path(__file__).resolve().parent / "majors.example.csv"

# 仅允许指向本地 / 容器内数据库，防止误操作生产库
ALLOWED_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres"}

DEMO_EMAIL_DOMAIN = "demo.stu.example.edu.cn"

# 演示账号：学号 2026xxxx 段 + @demo.stu.example.edu.cn 邮箱 + 「演示-」昵称前缀，
# 与真实用户及 E2E 临时账号（99000xxx / 202699xx 段）明显区隔。
# 年级各异是经验长廊「届别过滤」演示的需要（真实感优先于学号段与年级的一致性）。
DEMO_USERS = [
    {"student_no": "20260001", "nickname": "演示-张三", "real_name": "张三（演示）",
     "role": "student", "grade": "2023级", "email": f"zhangsan@{DEMO_EMAIL_DOMAIN}"},
    {"student_no": "20260101", "nickname": "演示-李四", "real_name": "李四（演示）",
     "role": "reviewer", "grade": "2024级", "email": f"lisi@{DEMO_EMAIL_DOMAIN}"},
    {"student_no": "20260102", "nickname": "演示-王五", "real_name": "王五（演示）",
     "role": "reviewer", "grade": "2025级", "email": f"wangwu@{DEMO_EMAIL_DOMAIN}"},
    {"student_no": "20260201", "nickname": "演示-赵六", "real_name": "赵六（演示）",
     "role": "builder", "grade": "2026级", "email": f"zhaoliu@{DEMO_EMAIL_DOMAIN}"},
]

# 示例公共课程（scope=public / status=active）+ 章节树（每门 3~5 章）
DEMO_COURSES = [
    {"name": "数据结构", "major": "计算机科学与技术",
     "description": "演示课程：数据结构基础章节树",
     "chapters": ["绪论与复杂度分析", "线性表", "栈与队列", "树与二叉树", "图"]},
    {"name": "计算机网络", "major": "网络工程",
     "description": "演示课程：计算机网络分层章节树",
     "chapters": ["物理层与数据链路层", "网络层", "传输层", "应用层"]},
    {"name": "机器学习导论", "major": "人工智能",
     "description": "演示课程：机器学习入门章节树",
     "chapters": ["监督学习基础", "线性模型", "神经网络入门"]},
]


def seed_timestamp(
    days_ago: int,
    *,
    hour: int = 12,
    minutes_ago: int = 60,
    now: datetime | None = None,
) -> datetime:
    """生成落在最近 7 天窗口内（UTC T-days_ago）的确定性演示时间戳。

    - days_ago == 0：保证落在 UTC 今日 [today_start, now] 内，避免凌晨跨日落入昨日；
    - days_ago in 1..6：落在 UTC (today_start - days_ago) 当天的指定小时（默认 12:00 UTC），
      保证管理后台 date_trunc('day', created_at) 稳定命中对应日期且全部处于 7 天热帖窗口内。
    """
    if days_ago < 0 or days_ago > 6:
        raise ValueError(f"days_ago 必须在 0..6 之间，收到 {days_ago}")
    current = (now or datetime.now(UTC)).astimezone(UTC)
    today_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    if days_ago == 0:
        candidate = current - timedelta(minutes=minutes_ago)
        floor = min(current, today_start + timedelta(seconds=60))
        return max(floor, min(candidate, current))
    target_day = today_start - timedelta(days=days_ago)
    return target_day + timedelta(hours=max(1, min(hour, 22)))

# ---------------------------------------------------------------------------
# 演示社区内容：帖子 / 评论 / 点赞 / 采纳 / 精华 / 悬赏托管
#
# 全部静态定义（离线可演示、结果确定），判重键为「标题 + 作者」。
# AI 首答/AI 摘要直接预填 DB 字段：状态推导（community.posts.derive_*）以
# DB 字段非空为 done，与 Redis 键无关，故无需写 knowisle:ai_answer:* 等键。
# 计分口径与线上一致：悬赏托管 -N（bounty_escrow）、问答采纳 +15（answer_accepted，
# 自问自答不计分）、精华 +30（post_featured），users.score 与 score_logs 同事务双写，
# 保证 settle_scores 每日以 score_logs 重建榜单时账实一致（Redis 榜不落种子，
# 由每日对账以 SQL 为权威重建）。
# ---------------------------------------------------------------------------

AI_ANSWER_DISCLAIMER = "以下为 AI 基于社区资料的参考回答，欢迎同学补充纠正。"

# 帖子：board / 关联课程（示例公共课程名）/ 作者（演示学号）/ 标签 / 预填 AI 内容 / 点赞
DEMO_POSTS = [
    {
        "board": "qa", "course": "数据结构", "author": "20260201",
        "days_ago": 5, "hour": 10,
        "title": "二叉树遍历的递归与非递归写法哪个好？考试会考哪种",
        "content": (
            "复习到「树与二叉树」一章，书上先序/中序/后序遍历给的都是递归写法，课件里又补充了"
            "用栈实现的非递归版本。想请教大家：\n"
            "1. 实际写代码和期末考试中更推荐哪种写法？\n"
            "2. 非递归的后序遍历总是写错，有没有好记的思路？\n"
            "3. 两种写法在时间/空间复杂度上有区别吗？"
        ),
        "tags": ["数据结构", "二叉树", "递归", "期末复习"],
        "view_count": 156,
        "ai_first_answer": (
            f"{AI_ANSWER_DISCLAIMER}\n\n"
            "**复杂度对比**：两种写法时间复杂度都是 O(n)（每个节点访问一次），空间复杂度都是 O(h)，"
            "h 为树高——递归用的是调用栈（隐式），非递归用的是自己维护的栈（显式）。"
            "最坏情况（树退化成链）空间都是 O(n)，平衡树时是 O(log n)。\n\n"
            "**怎么选**：日常写代码优先递归，可读性好、不易出错；非递归的价值在于遍历深度很大时"
            "避免栈溢出（如 DOM 树、文件目录树），以及面试/考试中对栈结构的考察。\n\n"
            "**备考建议**：递归三种序必须达到默写熟练度；非递归先序和中序各背一个栈模板即可；"
            "后序推荐「按 根-右-左 遍历再反转结果」的技巧，等价于先序的镜像，比双栈法好记。\n\n"
            "（本课程公共库资料尚在建设中，以上结合课程大纲给出通用参考。）"
            "欢迎同学补充自己的刷题和考试经验！"
        ),
        "votes": [("20260001", 1), ("20260101", 1), ("20260102", 1)],
    },
    {
        "board": "qa", "course": "计算机网络", "author": "20260101",
        "days_ago": 4, "hour": 11,
        "title": "TCP 三次握手为什么不能是两次？",
        "content": (
            "传输层一章讲到 TCP 连接建立，为什么是三次握手而不是两次？"
            "老师课上提到一句「防止已失效的连接请求突然又传送到服务端」，没太听懂，"
            "能不能结合具体例子解释一下？另外 SYN 泛洪攻击和握手次数有关系吗？"
        ),
        "tags": ["计算机网络", "TCP", "传输层"],
        "view_count": 203,
        "ai_first_answer": (
            f"{AI_ANSWER_DISCLAIMER}\n\n"
            "**两次握手的问题**：无法完成「双向确认」。TCP 是全双工的，双方都要确认对方的"
            "初始序列号（ISN）和收发能力。两次握手只能让服务端确认客户端的 ISN，"
            "客户端无法确认服务端的 ISN。\n\n"
            "**历史失效连接的经典例子**：客户端发出的某个 SYN 因网络拥塞迟到，"
            "若两次握手即建立连接，服务端收到这个「幽灵 SYN」会直接分配资源等待数据，"
            "而客户端早已不认这个连接，资源被白白占用；三次握手中客户端可以用 RST "
            "拒绝这种失效连接，服务端随即释放资源。\n\n"
            "**与 SYN Flood 的关系**：攻击者大量发送 SYN 却不回应第三次握手的 ACK，"
            "使服务端的半连接队列被占满。常见防御有 SYN Cookie、调大 backlog、缩短超时重传。"
            "握手次数本身不是漏洞根源，而是「先分配资源再确认」的设计代价。\n\n"
            "（本课程公共库资料尚在建设中，以上结合课程大纲给出通用参考。）"
            "欢迎同学补充实验抓包观察到的情况！"
        ),
        "votes": [("20260001", 1), ("20260102", 1), ("20260201", 1)],
    },
    {
        "board": "qa", "course": "机器学习导论", "author": "20260102",
        "days_ago": 3, "hour": 14,
        "title": "过拟合怎么判断和处理？训练集准确率很高但测试集很差怎么办",
        "content": (
            "做课程实验时发现模型在训练集上准确率 99%，测试集只有 70% 左右，这应该是过拟合吧？"
            "想请教：\n"
            "1. 除了看训练/测试误差的差距，还有什么判断方法？\n"
            "2. 常用的处理手段有哪些，各自适合什么场景？\n"
            "3. 正则化系数一般怎么调？"
        ),
        "tags": ["机器学习", "过拟合", "正则化"],
        "view_count": 128,
        "ai_first_answer": (
            f"{AI_ANSWER_DISCLAIMER}\n\n"
            "**判断方法**：最直观的是画学习曲线——训练误差与验证误差之间存在明显 gap "
            "即过拟合；也可以做 k 折交叉验证，各折分数方差大也提示过拟合。"
            "你描述的「训练 99% / 测试 70%」是典型过拟合现象（也请先确认训练/测试集同分布、"
            "划分时做了分层抽样）。\n\n"
            "**处理手段（按尝试成本排序）**：① 更多数据或数据增强；② 正则化（L2 最常用，"
            "L1 可带来稀疏性）；③ 早停（early stopping，验证集指标连续多轮不涨就停）；"
            "④ 降低模型复杂度（更少的层/参数、更浅的树）；神经网络场景还常用 dropout。\n\n"
            "**调参建议**：正则化系数按对数尺度搜索（如 1e-4 到 1e1），以验证集指标为准，"
            "不要在测试集上调参。\n\n"
            "（本课程公共库资料尚在建设中，以上结合课程大纲给出通用参考。）"
            "欢迎同学补充实验里的实际调参经验！"
        ),
        "votes": [("20260001", 1), ("20260101", 1)],
    },
    {
        "board": "discuss", "course": "数据结构", "author": "20260201",
        "days_ago": 4, "hour": 16,
        "title": "期末复习：数据结构各章的时间分配怎么安排比较合理？",
        "content": (
            "还有三周期末考试，树和图感觉内容最多，线性表和栈队列相对简单。"
            "大家复习时是怎么分配时间的？有没有过来人分享一下各章的重点和常考题型？"
            "目前计划：绪论复杂度 1 天、线性表+栈队列 2 天、树与二叉树 4 天、图 4 天、"
            "剩下时间刷历年题，求拍砖。"
        ),
        "tags": ["期末复习", "数据结构", "学习方法"],
        "view_count": 87,
        "votes": [("20260001", 1), ("20260102", 1)],
    },
    {
        "board": "discuss", "course": "计算机网络", "author": "20260101",
        "days_ago": 2, "hour": 15,
        "title": "计网实验抓包作业，大家都用什么工具？Wireshark 过滤表达式求分享",
        "content": (
            "传输层实验要求抓 TCP 三次握手的包并截图分析。Wireshark 装好了一抓一大把包，"
            "看得眼花。求几个常用过滤表达式（比如只看 TCP、只看指定端口/指定主机的），"
            "或者有更轻量的替代工具也行。"
        ),
        "tags": ["实验", "Wireshark", "抓包"],
        "view_count": 64,
        "votes": [("20260001", 1), ("20260201", 1), ("20260102", -1)],
    },
    {
        "board": "experience", "course": None, "author": "20260001",
        "days_ago": 3, "hour": 10,
        "title": "从专业前 10% 到夏令营优秀营员：我的保研时间线与踩坑记录",
        "content": build_experience_content({
            "背景": (
                "2023 级计算机科学与技术专业，前六学期排名 9/102，无论文，"
                "有一段校级大创和蓝桥杯省二。最终拿到两所 985 夏令营优秀营员，预推免上岸。"
            ),
            "时间线": (
                "大三上 9-12 月：稳住 GPA，刷六级到 550+；\n"
                "1-2 月寒假：整理项目经历，准备简历和个人陈述初稿；\n"
                "3-4 月：关注目标院校通知，联系导师（邮件附成绩单和简历）；\n"
                "5-6 月：投递夏令营，建议 8-12 所分梯队；\n"
                "7 月：参营（机试 + 面试）；\n"
                "8-9 月：预推免与补录。"
            ),
            "经验要点": (
                "GPA 是硬门槛，大三上绝不能掉；简历只写能讲清楚的项目，面试官一定会深挖；"
                "机试刷 LeetCode 热题 100 足以覆盖大部分院校；联系导师宜早不宜迟，"
                "邮件要具体到导师近两年的论文方向；「为什么选我们学校」几乎必问，提前准备。"
            ),
            "避坑提示": (
                "不要等到 5 月才准备材料，成绩单盖章和推荐信都要提前；海投但不乱投，"
                "入营时间冲突时优先 tier 匹配的；面试不会的问题坦诚说不会，硬编会被追问到崩；"
                "优秀营员≠拟录取，务必看清目标院校政策是否还要走预推免。"
            ),
        }),
        "tags": ["保研", "夏令营", "经验"],
        "view_count": 312,
        "status": "featured",
        "ai_summary": (
            "2023 级计科学生（排名 9/102）保研复盘：大三上稳 GPA、寒假备材料、"
            "5-6 月分梯队投递夏令营、7 月参营。关键结论：GPA 是硬门槛，简历项目必须经得起"
            "深挖，联系导师要早且邮件具体到研究方向。核心避坑：优秀营员不等于拟录取，"
            "需确认院校预推免政策。"
        ),
        "votes": [("20260101", 1), ("20260102", 1), ("20260201", 1)],
    },
    {
        "board": "experience", "course": None, "author": "20260101",
        "days_ago": 1, "hour": 11,
        "title": "六级 425 到 580：三个月备考复盘（听力是性价比最高的提分点）",
        "content": build_experience_content({
            "背景": (
                "2024 级，首考 425 飘过，三个月后排位 580（听力 210、阅读 200、写译 170）。"
                "英语基础一般，词汇量起步约 4000。"
            ),
            "时间线": (
                "第 1-4 周：每天 50 个新词 + 精听 1 篇真题听力（听写 + 跟读）；\n"
                "第 5-8 周：真题分模块突破，阅读每两天一套、听力每天一套；\n"
                "第 9-12 周：每周两套完整模拟，严格计时，作文每周写两篇并找人互改。"
            ),
            "经验要点": (
                "听力提分性价比最高：精听比泛听有效得多，一篇听写到全对再换下一篇；"
                "阅读先看题干再定位原文，不要通读全文；写作背框架和句型，不要背全文模板；"
                "翻译积累中国文化类高频表达。"
            ),
            "避坑提示": (
                "不要只刷题不复盘，错题不总结等于白做；听力必须每天保持，断一周就回退；"
                "考前一周按正式考试时间做模拟，调整生物钟；单词 app 的「认识」标准太松，"
                "以真题中能否反应出词义为准。"
            ),
        }),
        "tags": ["六级", "英语", "备考"],
        "view_count": 178,
        "ai_summary": (
            "2024 级学生六级三个月 425→580 复盘：前四周打词汇和精听基础，中期分模块刷真题，"
            "最后整套模拟。关键结论：听力精听（听写+跟读）是最高性价比提分点，阅读先题后文，"
            "写作背框架不背全文。核心避坑：只刷题不复盘等于白做。"
        ),
        "votes": [("20260001", 1), ("20260201", 1)],
    },
    {
        "board": "experience", "course": None, "author": "20260102",
        "days_ago": 1, "hour": 17,
        "title": "后端开发实习面试复盘：四轮技术面我都踩了哪些坑",
        "content": build_experience_content({
            "背景": (
                "2025 级，大三下投递日常实习，某互联网中厂 Java 后端岗，"
                "四轮技术面 + HR 面，最终拿到 offer。项目只有一个课程设计魔改的秒杀系统。"
            ),
            "时间线": (
                "3 月初：改简历、把项目重新部署跑通并整理难点；\n"
                "3 月中：投递 20 余家，笔试 6 场；\n"
                "3 月底-4 月：密集面试，每次面完当晚复盘记录；\n"
                "4 月底：收到 2 个 offer，对比后入职。"
            ),
            "经验要点": (
                "计网/操作系统八股要结合项目讲，单背概念会被追问穿；Redis 和 MySQL 几乎每轮必问"
                "（缓存穿透/雪崩、索引和事务隔离级别）；算法题多是 LeetCode 中等难度，"
                "热题 100 + 剑指 Offer 够用；项目讲清「为什么这么设计」比「用了什么技术」重要。"
            ),
            "避坑提示": (
                "不要夸大项目，面试官会顺着你的描述往深挖；答不上来的题先讲思路，"
                "沉默是大忌；反问环节准备 1-2 个有质量的问题（团队技术栈、实习生培养）；"
                "面试录音复盘非常有效，能发现很多表达问题。"
            ),
        }),
        "tags": ["实习", "面试", "后端"],
        "view_count": 145,
        "ai_summary": (
            "2025 级学生后端实习求职复盘：3 月备简历投递，4 月四轮技术面后拿 offer。"
            "关键结论：八股要结合项目讲，Redis/MySQL 高频必问，项目设计动机比技术堆砌重要。"
            "核心避坑：不夸大项目、答不上来先讲思路、坚持当晚复盘。"
        ),
        "votes": [("20260001", 1), ("20260201", 1)],
    },
    {
        "board": "bounty", "course": "机器学习导论", "author": "20260001",
        "days_ago": 0, "minutes_ago": 90,
        "title": "求一份机器学习导论实验报告模板（含数据预处理与结果分析章节）",
        "content": (
            "课程实验二要交实验报告，老师只给了评分点没有模板。求一份结构完整的实验报告模板，"
            "最好包含：实验目的、环境与数据、数据预处理、模型与参数、结果分析、心得。"
            "采纳即结算 30 贡献分，谢谢！"
        ),
        "tags": ["实验报告", "机器学习", "求资料"],
        "bounty_score": 30,
        "view_count": 52,
        "votes": [("20260102", 1), ("20260201", 1)],
    },
]

# 评论：键为帖子标题；parent 为同帖评论列表下标（楼中楼）；accepted 为帖主采纳；
# votes 为给该评论点赞的演示学号（+1）。bounty 帖的评论为求援响应（未采纳不结算）。
DEMO_COMMENTS = {
    "二叉树遍历的递归与非递归写法哪个好？考试会考哪种": [
        {"author": "20260101", "accepted": True, "votes": ["20260001", "20260102"],
         "content": (
             "考试角度说两句：递归写法是送分题，必考，要练到默写级别的熟练度；"
             "非递归里先序和中序的栈模板各背一个就够，后序推荐「根-右-左再反转」的技巧，"
             "比双栈法好记。工程上只有遍历深度可能很大时（比如 DOM 树）才需要非递归，"
             "平时递归完全够用。"
         )},
        {"author": "20260102",
         "content": (
             "补充一个复杂度结论：两种写法时间都是 O(n)，空间都是 O(h)，h 是树高。"
             "最坏情况（树退化成链）都是 O(n)，平衡树时是 O(log n)。考试如果让分析复杂度，"
             "把「隐式栈 vs 显式栈」说清楚会有加分。"
         )},
        {"author": "20260201", "parent": 0,
         "content": "后序反转法确实好记！顺便确认下，非递归中序遍历是在「出栈」时访问节点对吧？"},
    ],
    "TCP 三次握手为什么不能是两次？": [
        {"author": "20260102", "accepted": True, "votes": ["20260001", "20260201"],
         "content": (
             "关键在「防止历史连接请求造成错误」：想象一个旧 SYN 因网络拥塞迟到，"
             "如果两次握手就建立连接，服务端会直接分配资源等数据，而客户端早就不认了，"
             "资源白白挂着。三次握手让客户端有机会用 RST 拒绝这种幽灵连接。"
             "另外两次握手无法让双方确认彼此的初始序列号（ISN），三次是最少的双向确认次数。"
         )},
        {"author": "20260001",
         "content": (
             "SYN Flood 就是钻半连接的空子：攻击者发大量 SYN 但不回 ACK，"
             "服务端半连接队列被占满就拒绝正常连接了。防御手段有 SYN Cookie、"
             "调大 backlog、缩短超时重传时间。"
         )},
        {"author": "20260101", "parent": 0,
         "content": "懂了！所以第三次握手在 TFO（快速打开）里还能顺带携带数据，这块考试会涉及吗？"},
    ],
    "过拟合怎么判断和处理？训练集准确率很高但测试集很差怎么办": [
        {"author": "20260001", "accepted": True, "votes": ["20260101", "20260201"],
         "content": (
             "判断：画学习曲线最直观——训练误差和验证误差之间 gap 很大就是过拟合；"
             "也可以看 k 折交叉验证的方差。处理按成本排序：先加数据/数据增强，"
             "再正则化（L2 最常用），再早停，最后考虑换更小的模型。"
             "调正则系数用对数尺度搜（1e-4 到 1e1），盯验证集指标，别在测试集上调。"
         )},
        {"author": "20260201",
         "content": "神经网络场景还可以用 dropout，实验里 p=0.5 起步很常见。BatchNorm 也有一定正则效果。"},
        {"author": "20260101",
         "content": (
             "训练 99% 测试 70% 是典型的过拟合没跑了。顺便确认下训练集和测试集是不是同分布，"
             "划分时有没有分层抽样？数据集类别不均衡的话 99% 也可能是假象。"
         )},
        {"author": "20260102", "parent": 0,
         "content": "谢谢！确实 gap 很大。早停的话一般看连续多少轮验证集不涨就停比较合适？"},
    ],
    "求一份机器学习导论实验报告模板（含数据预处理与结果分析章节）": [
        {"author": "20260102",
         "content": (
             "我这有去年实验一的报告结构，评分点和今年实验二差不多，章节是：实验目的 / "
             "环境与数据 / 预处理（缺失值处理 + 归一化）/ 模型与超参 / 结果与可视化 / 心得。"
             "需要的话我整理成 Markdown 传公共库。"
         )},
        {"author": "20260201",
         "content": "同求。预处理那一节最好带上 train/test 划分比例的说明，去年助教的扣分点就扣在这。"},
    ],
}


def plan_score_effects() -> list[dict]:
    """从种子内容定义推导全部计分事件（纯函数）：{student_no, delta, reason, ref_type, ref_key}。

    与 seed_posts 写库共用同一口径，供单元测试做账实配平校验（bounty_escrow /
    answer_accepted / post_featured 的金额、归属、防自问自答）。
    """
    posts_by_title = {p["title"]: p for p in DEMO_POSTS}
    effects: list[dict] = []
    for spec in DEMO_POSTS:
        if spec["board"] == "bounty" and spec.get("bounty_score"):
            effects.append({
                "student_no": spec["author"], "delta": -spec["bounty_score"],
                "reason": SCORE_BOUNTY_ESCROW, "ref_type": "post", "ref_key": spec["title"],
            })
        if spec.get("status") == "featured":
            effects.append({
                "student_no": spec["author"], "delta": SCORE_POST_FEATURED,
                "reason": "post_featured", "ref_type": "post", "ref_key": spec["title"],
            })
    for title, comments in DEMO_COMMENTS.items():
        post = posts_by_title[title]
        for idx, cspec in enumerate(comments):
            # 自问自答不计分（与 community.comments.decide_accept_score 同口径）
            if post["board"] == "qa" and cspec.get("accepted") and cspec["author"] != post["author"]:
                effects.append({
                    "student_no": cspec["author"], "delta": SCORE_ANSWER_ACCEPTED,
                    "reason": "answer_accepted", "ref_type": "comment", "ref_key": (title, idx),
                })
    return effects


# ---------------------------------------------------------------------------
# --with-materials 演示公共课件、关注与示例问答历史（仅显式传入时写入）
# ---------------------------------------------------------------------------

DEMO_MATERIAL_PREFIX = "demo-seed/"

DEMO_MATERIALS = [
    {
        "course": "数据结构",
        "chapter": "树与二叉树",
        "uploader": "20260201",
        "days_ago": 4,
        "hour": 13,
        "title": "数据结构 · 二叉树遍历与线索化精讲",
        "description": "系统梳理递归/非递归遍历、中序线索化改造、渐近复杂度分析与核心代码模板。",
        "file_name": "demo-ds-binary-tree.md",
        "storage_key": f"{DEMO_MATERIAL_PREFIX}demo-ds-binary-tree.md",
        "download_count": 42,
        "ratings": [("20260001", 5), ("20260101", 5)],
        "chapter_summary": (
            "本讲围绕树与二叉树展开，对比递归遍历与基于显式栈的非递归先序/中序/后序遍历，"
            "阐述中序线索化指针重利用方法，并推导 O(n) 时间与 O(h) 空间复杂度公式。"
        ),
        "content": (
            "# 树与二叉树\n\n"
            "## 二叉树遍历的统一框架\n\n"
            "二叉树是递归定义的非线性结构，每个结点至多包含左右两棵子树。先序遍历按「根-左-右」"
            "访问，中序按「左-根-右」访问（对二叉搜索树输出有序序列），后序按「左-右-根」访问"
            "（适合子树汇总与析构回收）。对含 $n$ 个结点的非空二叉树，共有 $2n$ 个指针域，"
            "其中恰好 $n-1$ 个用于连接子结点，其余 $n+1$ 个为空链域。\n\n"
            "$$T(n) = T(k) + T(n - k - 1) + \\Theta(1) = \\Theta(n)$$\n\n"
            "设二叉树高度为 $h$，递归遍历依赖系统调用栈，额外空间复杂度为 $O(h)$。"
            "在平衡二叉树上 $h = \\lfloor \\log_2 n \\rfloor + 1$，故空间复杂度为 $O(\\log n)$；"
            "当树退化为单支链时 $h = n$，最坏空间复杂度上升至 $O(n)$，此时往往需要改为显式栈或线索化。\n\n"
            "## 非递归栈实现与后序反转技巧\n\n"
            "非递归实现的核心是用用户态显式栈模拟系统函数栈帧的压栈与回溯时机。"
            "先序与中序均只需一次顺左链下潜循环：先序在入栈时输出结点，中序在出栈回溯时输出结点。"
            "后序遍历若直接用单栈需记录上一次访问的右子结点 `prev`；考场中更稳妥的做法是"
            "按「根-右-左」镜像先序遍历后再反转结果列表。\n\n"
            "```python\n"
            "def postorder_iterative(root):\n"
            "    if root is None:\n"
            "        return []\n"
            "    stack, output = [root], []\n"
            "    while stack:\n"
            "        node = stack.pop()\n"
            "        output.append(node.val)\n"
            "        if node.left is not None:\n"
            "            stack.append(node.left)\n"
            "        if node.right is not None:\n"
            "            stack.append(node.right)\n"
            "    return output[::-1]\n"
            "```\n\n"
            "## 线索二叉树与卡特兰计数分析\n\n"
            "线索二叉树利用前文提到的 $n+1$ 个空链域存放特定遍历次序下的前驱或后继指针，"
            "从而消除栈开销并实现 $O(1)$ 空间线索遍历。为区分孩子指针与线索指针，"
            "结点中需增设布尔标志位 `ltag` 与 `rtag`：当标志为 0 时指向左/右孩子，为 1 时指向前驱/后继。\n\n"
            r"$$C_n = \frac{1}{n+1}\binom{2n}{n}$$" + "\n\n"
            "具有 $n$ 个不同结点的二叉树共有卡特兰数 $C_n$ 种形态；给定先序与中序序列（或后序与中序序列）"
            "可以唯一重构整棵二叉树，但仅给定先序与后序序列无法在一般情形下区分单支左子树与单支右子树。\n\n"
            "```cpp\n"
            "struct ThreadNode {\n"
            "    int val;\n"
            "    ThreadNode *left, *right;\n"
            "    int ltag, rtag;\n"
            "};\n"
            "// Morris traversal keeps auxiliary space strictly O(1)\n"
            "void inthread(ThreadNode* p, ThreadNode*& pre) {\n"
            "    if (!p) return;\n"
            "    inthread(p->left, pre);\n"
            "    if (!p->left) { p->left = pre; p->ltag = 1; }\n"
            "    if (pre && !pre->right) { pre->right = p; pre->rtag = 1; }\n"
            "    pre = p;\n"
            "    inthread(p->right, pre);\n"
            "}\n"
            "```\n"
        ),
    },
    {
        "course": "计算机网络",
        "chapter": "传输层",
        "uploader": "20260101",
        "days_ago": 2,
        "hour": 11,
        "title": "计算机网络 · TCP 拥塞控制与三次握手",
        "description": "精讲 TCP 三次握手 ISN 协商、历史失效连接拒止、四阶段拥塞控制及 BDP 吞吐率分析。",
        "file_name": "demo-cn-tcp-congestion.md",
        "storage_key": f"{DEMO_MATERIAL_PREFIX}demo-cn-tcp-congestion.md",
        "download_count": 58,
        "ratings": [("20260001", 5), ("20260102", 4)],
        "chapter_summary": (
            "本讲解析传输层 TCP 协议关键机制，涵盖三次握手双向确认 ISN 与防御失效连接原因、"
            "慢开始/拥塞避免/快重传/快恢复窗口演化规律，以及时延带宽积与丢包吞吐量模型。"
        ),
        "content": (
            "# 传输层\n\n"
            "## TCP 三次握手与初始序列号协商\n\n"
            "TCP 提供面向连接、全双工、可靠有序的字节流传输服务。三次握手的本质是完成双方初始序列号 "
            "`ISN` 与收发能力的**双向确认**：第一次握手（`SYN=1, seq=x`）表明客户端发送正常；"
            "第二次握手（`SYN=1, ACK=1, seq=y, ack=x+1`）同时确认客户端序列号并通告服务端 `ISN`；"
            "第三次握手（`ACK=1, seq=x+1, ack=y+1`）让服务端确信客户端已收到 `y`。\n\n"
            "若退化为两次握手，当客户端早先发出的滞留旧 `SYN` 突然到达服务端时，服务端会误以为"
            "发起新连接并立即分配缓存资源进入 `ESTABLISHED` 状态；而第三次握手使客户端能发送 `RST` "
            "主动拒绝幽灵连接，避免服务端资源长期空耗。\n\n"
            "## 拥塞窗口演化与四阶段控制策略\n\n"
            "发送方维护拥塞窗口 $cwnd$ 与慢开始门限 $ssthresh$，实际发送窗口取流量控制窗口 $rwnd$ "
            "与 $cwnd$ 较小者。连接初期执行慢开始：每收到一个正常 `ACK` 确认便增长 1 个 `MSS`，"
            "使 $cwnd$ 按轮次从 $1, 2, 4, 8$ 呈指数增长；一旦达到 $ssthresh$ 即切入拥塞避免，"
            "每个往返时延 $RTT$ 内仅线性增加约 1 个 `MSS`。\n\n"
            "当连续收到 3 个冗余重复 `ACK` 时判定为轻度拥塞，触发快重传并进入快恢复："
            "$ssthresh$ 减半为当前 $cwnd / 2$，新 $cwnd$ 直接从新门限起步继续线性探测；"
            "若发生重传计时器超时（`RTO`），则判定为重度拥塞，将 $ssthresh$ 减半后把 $cwnd$ 重置为 1。\n\n"
            "## 吞吐量模型与窗口模拟器实现\n\n"
            "要打满带宽为 $B$、往返时延为 $RTT$ 的链路，窗口规模至少需达到时延带宽积 `BDP`；"
            "在随机丢包率 $p$ 下的稳态 TCP 吞吐率近似遵循平方根反比定律：\n\n"
            r"$$BDP = B \times RTT, \qquad \overline{T} \approx \frac{1.22 \cdot MSS}{RTT \sqrt{p}}$$"
            + "\n\n"
            "```python\n"
            "def simulate_tcp(rounds, timeout_rounds=None, dup_ack_rounds=None):\n"
            "    timeout_rounds = set(timeout_rounds or [])\n"
            "    dup_ack_rounds = set(dup_ack_rounds or [])\n"
            "    cwnd, ssthresh, trace = 1, 16, []\n"
            "    for r in range(1, rounds + 1):\n"
            "        trace.append((r, cwnd, ssthresh))\n"
            "        if r in timeout_rounds:\n"
            "            ssthresh = max(cwnd // 2, 2)\n"
            "            cwnd = 1\n"
            "        elif r in dup_ack_rounds:\n"
            "            ssthresh = max(cwnd // 2, 2)\n"
            "            cwnd = ssthresh\n"
            "        elif cwnd < ssthresh:\n"
            "            cwnd = min(cwnd * 2, ssthresh)\n"
            "        else:\n"
            "            cwnd += 1\n"
            "    return trace\n"
            "```\n"
        ),
    },
    {
        "course": "机器学习导论",
        "chapter": "神经网络入门",
        "uploader": "20260102",
        "days_ago": 0,
        "minutes_ago": 45,
        "title": "机器学习导论 · 梯度下降与反向传播推导",
        "description": "从梯度更新与链式法则推导多层感知机反向传播公式，并附 L2 正则化与代码实现。",
        "file_name": "demo-ml-gd-backprop.md",
        "storage_key": f"{DEMO_MATERIAL_PREFIX}demo-ml-gd-backprop.md",
        "download_count": 51,
        "ratings": [("20260001", 5), ("20260201", 5)],
        "chapter_summary": (
            "本讲系统推导梯度下降与误差反向传播算法，给出均方/交叉熵损失更新方程、逐层梯度"
            "链式法则递推关系，以及 L2 权重衰减正则化与两层神经网络最小训练代码实现。"
        ),
        "content": (
            "# 神经网络入门\n\n"
            "## 梯度下降与学习率稳定性\n\n"
            "神经网络通过最小化参数空间 $\\theta$ 上的经验风险 $\\mathcal{L}(\\theta)$ 来拟合复杂映射。"
            "沿负梯度方向迭代更新参数可使可微目标函数值在局部最速下降，设步长为学习率 $\\eta > 0$：\n\n"
            r"$$\theta_{t+1} = \theta_t - \eta \nabla_\theta \mathcal{L}(\theta_t)$$" + "\n\n"
            "批量梯度下降（BGD）每步遍历全部样本，方向稳定但计算开销高；小批量随机梯度下降（Mini-batch SGD）"
            "在每个批大小 $B$ 上估计无偏梯度，兼顾硬件矩阵并行与逃离局部鞍点的噪声优势。"
            "若学习率过大，参数会在山谷陡壁间剧烈震荡甚至发散；工程上常辅以余弦退火与梯度裁剪。\n\n"
            "## 反向传播链式法则逐层推导\n\n"
            "设第 $l$ 层线性变换为 $z^{(l)} = W^{(l)} a^{(l-1)} + b^{(l)}$，激活输出为 "
            "$a^{(l)} = \\sigma(z^{(l)})$。令逐层误差敏感项定义为 "
            "$\\delta^{(l)} = \\frac{\\partial \\mathcal{L}}{\\partial z^{(l)}}$，"
            "由多元复合函数链式法则可得从输出层逐层向左回传的递推公式：\n\n"
            r"$$\delta^{(l)} = \left((W^{(l+1)})^\top \delta^{(l+1)}\right) \odot \sigma'(z^{(l)})$$"
            + "\n\n"
            "得到每一层的误差敏感项后，权重矩阵与偏置向量的梯度即可直接由前一层激活值外积给出：\n\n"
            r"$$\frac{\partial \mathcal{L}}{\partial W^{(l)}} = \delta^{(l)} (a^{(l-1)})^\top, \qquad "
            r"\frac{\partial \mathcal{L}}{\partial b^{(l)}} = \delta^{(l)}$$" + "\n\n"
            "## L2 正则化与两层网络训练实现\n\n"
            "为防止深层网络在有限训练样本上产生过拟合，常在损失函数中加入 L2 权重衰减项 "
            "$\\frac{\\lambda}{2} \\sum_l \\|W^{(l)}\\|_F^2$，使梯度更新等效为在梯度步前对参数按比例衰减。"
            "同时搭配 `Early Stopping`（观察验证集损失连续多轮不再下降即终止）与 `Dropout`，"
            "可显著提升模型在未知测试集上的泛化能力。\n\n"
            "```python\n"
            "import math\n\n"
            "def sigmoid(x):\n"
            "    return 1.0 / (1.0 + math.exp(-x))\n\n"
            "def train_step(x, y, w1, w2, lr=0.1, weight_decay=1e-4):\n"
            "    z1 = w1 * x\n"
            "    a1 = sigmoid(z1)\n"
            "    y_hat = sigmoid(w2 * a1)\n"
            "    loss = 0.5 * (y_hat - y) ** 2\n"
            "    delta2 = (y_hat - y) * y_hat * (1.0 - y_hat)\n"
            "    delta1 = (delta2 * w2) * a1 * (1.0 - a1)\n"
            "    w2 -= lr * (delta2 * a1 + weight_decay * w2)\n"
            "    w1 -= lr * (delta1 * x + weight_decay * w1)\n"
            "    return w1, w2, loss\n"
            "```\n"
        ),
    },
]

DEMO_FOLLOWS = [
    {"student_no": "20260001", "course": "数据结构"},
    {"student_no": "20260001", "course": "计算机网络"},
]

DEMO_QA_LOGS = [
    {
        "student_no": "20260001",
        "course": "数据结构",
        "search_scope": "public",
        "days_ago": 3,
        "hour": 16,
        "question": "二叉树非递归遍历的时间和空间复杂度怎么推导？",
        "answer_template": (
            "根据课程资料 [{citation}]，二叉树非递归遍历使用显式栈模拟函数调用栈回溯：\n\n"
            "### 1. 复杂度分析\n"
            "- **时间复杂度**：每个结点最多入栈一次、出栈一次，总操作次数满足递推式\n\n"
            "$$T(n) = T(k) + T(n - k - 1) + \\Theta(1) = \\Theta(n)$$\n\n"
            "- **空间复杂度**：栈中最多同时保留从根到当前结点的一条路径，因此额外空间为 $O(h)$"
            "（平衡树为 $O(\\log n)$，退化成单链时为 $O(n)$）。\n\n"
            "### 2. 后序非递归实用写法\n"
            "推荐采用「根-右-左」镜像先序遍历后再反转列表：\n\n"
            "```python\n"
            "return output[::-1]\n"
            "```\n"
        ),
        "token_usage": 486,
        "latency_ms": 1420,
    },
    {
        "student_no": "20260001",
        "course": "计算机网络",
        "search_scope": "public",
        "days_ago": 0,
        "minutes_ago": 20,
        "question": "TCP 拥塞控制中慢开始和拥塞避免阶段窗口是怎么变化的？",
        "answer_template": (
            "根据传输层课件 [{citation}]，TCP 拥塞窗口 $cwnd$ 与门限 $ssthresh$ 按以下规则协同演化：\n\n"
            "1. **慢开始阶段**（$cwnd < ssthresh$）：每收到 1 个正常 `ACK` 增加 1 个 `MSS`，"
            "每经过 1 个 $RTT$ 窗口翻倍（指数增长）。\n"
            "2. **拥塞避免阶段**（$cwnd \\ge ssthresh$）："
            "每经过 1 个 $RTT$ 线性递增约 1 个 `MSS`（加法增大）。\n"
            "3. **链路容量与稳态吞吐率公式**：\n\n"
            r"$$BDP = B \times RTT, \qquad \overline{T} \approx \frac{1.22 \cdot MSS}{RTT \sqrt{p}}$$"
            + "\n"
        ),
        "token_usage": 512,
        "latency_ms": 1560,
    },
]

# --reset 删除演示账号前的依赖检查：任一表存在引用则跳过删除并告警（绝不强删业务数据）
_USER_DEPENDENCIES = [
    (Post, Post.author_id, "posts"),
    (Comment, Comment.author_id, "comments"),
    (Document, Document.owner_id, "documents"),
    (Resource, Resource.uploader_id, "resources"),
    (ReviewRecord, ReviewRecord.reviewer_id, "review_records"),
    (Vote, Vote.user_id, "votes"),
    (Favorite, Favorite.user_id, "favorites"),
    (Follow, Follow.user_id, "follows"),
    (Report, Report.reporter_id, "reports"),
    (Notification, Notification.user_id, "notifications"),
    (ScoreLog, ScoreLog.user_id, "score_logs"),
    (CreditLog, CreditLog.user_id, "credit_logs"),
    (QaLog, QaLog.user_id, "qa_logs"),
    (AiQuota, AiQuota.user_id, "ai_quotas"),
    (Semester, Semester.owner_id, "semesters"),
    (Course, Course.owner_id, "courses(owner)"),
]

# --reset 删除演示课程前的依赖检查
_COURSE_DEPENDENCIES = [
    (Document, Document.course_id, "documents"),
    (Resource, Resource.course_id, "resources"),
    (Post, Post.course_id, "posts"),
]


def check_db_target() -> None:
    """安全检查：DATABASE_URL 必须指向本地/容器库，否则拒绝执行。"""
    host = make_url(get_settings().database_url).host
    if host not in ALLOWED_DB_HOSTS:
        sys.exit(f"拒绝执行：DATABASE_URL 主机「{host}」不在本地/容器白名单 {sorted(ALLOWED_DB_HOSTS)}")


def confirm_reset() -> None:
    """--reset 二次确认：ALLOW_SEED_RESET=1 或交互输入 RESET。"""
    if os.environ.get("ALLOW_SEED_RESET") == "1":
        return
    if sys.stdin.isatty():
        answer = input("即将删除全部演示数据（演示账号 + 示例课程章节树）后重建，输入 RESET 确认: ")
        if answer.strip() == "RESET":
            return
    sys.exit("已取消：--reset 需要设置 ALLOW_SEED_RESET=1（或交互终端输入 RESET）")


async def _dependency_count(db, user_id: int) -> dict[str, int]:
    refs = {}
    for model, col, label in _USER_DEPENDENCIES:
        count = (await db.execute(select(func.count()).select_from(model).where(col == user_id))).scalar_one()
        if count:
            refs[label] = count
    return refs


async def seed_users(db, majors: dict[str, int]) -> tuple[int, int, list[str]]:
    """创建演示账号（含 email_fallback 身份绑定），返回 (新增, 跳过, 警告)。

    既有账号同步年级：届别过滤演示要求作者年级各异，旧版种子创建的账号
    （统一 2026 级）在重跑时按 DEMO_USERS 口径更新 grade。
    """
    provider = get_settings().auth_provider
    default_major_id = majors.get(DEMO_COURSES[0]["major"])
    created = skipped = 0
    warnings: list[str] = []
    for spec in DEMO_USERS:
        user = (
            await db.execute(select(User).where(User.student_no == spec["student_no"]))
        ).scalar_one_or_none()
        if user is not None:
            skipped += 1
            if user.grade != spec["grade"]:
                user.grade = spec["grade"]
            continue
        nickname_taken = (
            await db.execute(select(User.id).where(User.nickname == spec["nickname"]))
        ).scalar_one_or_none()
        if nickname_taken is not None:
            warnings.append(f"昵称「{spec['nickname']}」已被占用，跳过学号 {spec['student_no']}")
            continue
        user = User(
            student_no=spec["student_no"], real_name=spec["real_name"],
            nickname=spec["nickname"], role=spec["role"],
            major_id=default_major_id, grade=spec["grade"],
        )
        db.add(user)
        await db.flush()
        db.add(AuthIdentity(
            user_id=user.id, provider=provider, external_id=spec["student_no"],
            raw_profile={"email": spec["email"], "registered_via": "seed_demo"},
        ))
        created += 1
    return created, skipped, warnings


async def seed_courses(db, majors: dict[str, int]) -> tuple[int, int, int, int, list[str]]:
    """创建示例公共课程与章节树，返回 (课程新增, 课程跳过, 章节新增, 章节跳过, 警告)。"""
    c_created = c_skipped = ch_created = ch_skipped = 0
    warnings: list[str] = []
    for spec in DEMO_COURSES:
        major_id = majors.get(spec["major"])
        if major_id is None:
            warnings.append(f"专业「{spec['major']}」不存在，跳过课程「{spec['name']}」")
            continue
        course = (
            await db.execute(
                select(Course).where(
                    Course.scope == "public", Course.name == spec["name"],
                    Course.major_id == major_id,
                )
            )
        ).scalar_one_or_none()
        if course is None:
            course = Course(
                scope="public", status="active", name=spec["name"],
                description=spec["description"], major_id=major_id,
            )
            db.add(course)
            await db.flush()
            c_created += 1
        else:
            c_skipped += 1
        existing_titles = set(
            (await db.execute(
                select(Chapter.title).where(
                    Chapter.course_id == course.id, Chapter.parent_id.is_(None))
            )).scalars().all()
        )
        for idx, title in enumerate(spec["chapters"], start=1):
            if title in existing_titles:
                ch_skipped += 1
                continue
            db.add(Chapter(course_id=course.id, title=title, order_idx=idx))
            existing_titles.add(title)
            ch_created += 1
    return c_created, c_skipped, ch_created, ch_skipped, warnings


def _apply_seed_score(
    db,
    user: User,
    delta: int,
    reason: str,
    ref_type: str,
    ref_id: int,
    *,
    created_at: datetime | None = None,
) -> None:
    """种子计分（与 identity.growth.grant_score 同口径）：score_logs 明细 + users.score
    同事务双写 + 等级阈值检查（只升不降），调用方负责 commit。
    不写 Redis 榜与站内通知：settle_scores 每日以 SQL 为权威重建榜单，
    演示数据落 SQL 即可保证对账一致，避免演示环境产生额外副作用。"""
    db.add(
        ScoreLog(
            user_id=user.id,
            delta=delta,
            reason=reason,
            ref_type=ref_type,
            ref_id=ref_id,
            created_at=created_at or datetime.now(UTC),
        )
    )
    user.score += delta
    if (new_level := level_for_score(user.score)) > user.level:
        user.level = new_level


async def seed_posts(db) -> tuple[int, int, int, int, list[str]]:
    """灌入演示社区内容（判重键：标题 + 作者），返回 (帖子新增, 帖子跳过, 评论新增, 点赞新增, 警告)。

    帖子已存在则整帖跳过（其评论/点赞/计分随之跳过），保证重复执行全部 skip；
    计分事件与帖子同事务写入，与 plan_score_effects() 的纯函数口径一致。
    """
    demo_nos = [u["student_no"] for u in DEMO_USERS]
    users = {
        u.student_no: u
        for u in (await db.execute(select(User).where(User.student_no.in_(demo_nos)))).scalars().all()
    }
    if len(users) < len(demo_nos):
        return 0, 0, 0, 0, ["演示账号不完整，跳过社区内容种子"]
    demo_names = [c["name"] for c in DEMO_COURSES]
    courses = {
        c.name: c
        for c in (await db.execute(
            select(Course).where(Course.scope == "public", Course.name.in_(demo_names))
        )).scalars().all()
    }
    p_created = p_skipped = cm_created = v_created = 0
    warnings: list[str] = []
    now = datetime.now(UTC)
    for spec in DEMO_POSTS:
        author = users[spec["author"]]
        exists = (
            await db.execute(
                select(Post.id).where(Post.title == spec["title"], Post.author_id == author.id)
            )
        ).scalar_one_or_none()
        if exists is not None:
            p_skipped += 1
            continue
        course = courses.get(spec["course"]) if spec.get("course") else None
        if spec["board"] == "qa" and course is None:
            warnings.append(f"课程「{spec['course']}」不存在，跳过帖子「{spec['title']}」")
            continue
        post_created_at = seed_timestamp(
            spec.get("days_ago", 0),
            hour=spec.get("hour", 12),
            minutes_ago=spec.get("minutes_ago", 90),
            now=now,
        )
        post = Post(
            author_id=author.id, board=spec["board"],
            major_id=course.major_id if course else author.major_id,
            course_id=course.id if course else None,
            title=spec["title"], content=spec["content"],
            tags=spec.get("tags") or None,
            bounty_score=spec.get("bounty_score", 0),
            ai_first_answer=spec.get("ai_first_answer"),
            ai_summary=spec.get("ai_summary"),
            view_count=spec.get("view_count", 0),
            status=spec.get("status", "normal"),
            created_at=post_created_at,
        )
        db.add(post)
        await db.flush()
        p_created += 1
        if post.board == "bounty" and post.bounty_score:
            # 悬赏托管：与 api/posts.create_post 同口径，发帖即扣帖主贡献分
            _apply_seed_score(
                db,
                author,
                -post.bounty_score,
                SCORE_BOUNTY_ESCROW,
                "post",
                post.id,
                created_at=post_created_at,
            )
        if post.status == "featured":
            # 精华标记：与 api/admin.set_featured 同口径（管理员/共建者标记语义，
            # 种子里无操作者账号，按「管理员标记」只留 score_logs 明细，不写 audit_logs）
            _apply_seed_score(
                db,
                author,
                SCORE_POST_FEATURED,
                "post_featured",
                "post",
                post.id,
                created_at=post_created_at,
            )
        created_comments: list[Comment] = []
        for c_idx, cspec in enumerate(DEMO_COMMENTS.get(post.title, [])):
            comment_created_at = min(now, post_created_at + timedelta(minutes=25 * (c_idx + 1)))
            comment = Comment(
                post_id=post.id,
                author_id=users[cspec["author"]].id,
                parent_id=(
                    created_comments[cspec["parent"]].id if cspec.get("parent") is not None else None
                ),
                content=cspec["content"],
                is_accepted=bool(cspec.get("accepted")),
                created_at=comment_created_at,
            )
            db.add(comment)
            await db.flush()
            created_comments.append(comment)
            cm_created += 1
            if cspec.get("accepted"):
                # 采纳：与 api/posts.accept_comment 同口径（自问自答 0 分）
                post.accepted_comment_id = comment.id
                granted = decide_accept_score(post.author_id, comment.author_id)
                if granted:
                    _apply_seed_score(
                        db,
                        users[cspec["author"]],
                        granted,
                        "answer_accepted",
                        "comment",
                        comment.id,
                        created_at=comment_created_at,
                    )
            for voter_no in cspec.get("votes", []):
                db.add(Vote(user_id=users[voter_no].id, target_type="comment",
                            target_id=comment.id, value=1))
                v_created += 1
        for voter_no, value in spec.get("votes", []):
            db.add(Vote(user_id=users[voter_no].id, target_type="post",
                        target_id=post.id, value=value))
            v_created += 1
    return p_created, p_skipped, cm_created, v_created, warnings


async def reset_demo_content(db, demo_user_ids: list[int]) -> dict[str, int]:
    """精确删除种子社区内容：votes → score_logs（先回滚 users.score）→ comments → posts。

    判据与 seed_posts 判重键一致（演示作者 + 种子标题）。计分先按明细反向冲正
    users.score 再删 score_logs，删行后账实依然一致；种子帖下若有非种子评论/
    点赞（真实用户互动），随帖一并清除并冲正其计分明细，避免残留悬挂引用。
    """
    stats = {"posts": 0, "comments": 0, "votes": 0, "score_logs": 0}
    titles = [p["title"] for p in DEMO_POSTS]
    post_ids = list(
        (await db.execute(
            select(Post.id).where(Post.author_id.in_(demo_user_ids), Post.title.in_(titles))
        )).scalars().all()
    )
    if not post_ids:
        return stats
    comment_ids = list(
        (await db.execute(select(Comment.id).where(Comment.post_id.in_(post_ids)))).scalars().all()
    )
    stats["votes"] = (
        await db.execute(
            delete(Vote).where(or_(
                and_(Vote.target_type == "post", Vote.target_id.in_(post_ids)),
                and_(Vote.target_type == "comment", Vote.target_id.in_(comment_ids or [-1])),
            ))
        )
    ).rowcount
    score_rows = (
        await db.execute(
            select(ScoreLog).where(or_(
                and_(ScoreLog.ref_type == "post", ScoreLog.ref_id.in_(post_ids)),
                and_(ScoreLog.ref_type == "comment", ScoreLog.ref_id.in_(comment_ids or [-1])),
            ))
        )
    ).scalars().all()
    for row in score_rows:
        user = await db.get(User, row.user_id)
        if user is not None:
            user.score -= row.delta
            user.level = level_for_score(user.score)
    if score_rows:
        stats["score_logs"] = (
            await db.execute(delete(ScoreLog).where(ScoreLog.id.in_([r.id for r in score_rows])))
        ).rowcount
    if comment_ids:
        stats["comments"] = (
            await db.execute(delete(Comment).where(Comment.id.in_(comment_ids)))
        ).rowcount
    stats["posts"] = (
        await db.execute(delete(Post).where(Post.id.in_(post_ids)))
    ).rowcount
    return stats


async def _seed_single_material(
    db,
    spec: dict,
    *,
    uploader: User,
    course: Course,
    users: dict[str, User],
    embedding,
    store,
    warnings: list[str],
    now: datetime | None = None,
) -> tuple[bool, list[str]]:
    """幂等写入单份演示课件（S3 + Document/Chunk + Chroma + ChapterSummary + Resource/Rating）。"""
    existing_doc = (
        await db.execute(
            select(Document).where(
                Document.scope == "public",
                Document.course_id == course.id,
                Document.storage_key == spec["storage_key"],
            )
        )
    ).scalar_one_or_none()
    if existing_doc is not None:
        chunk_ids = list(
            (
                await db.execute(
                    select(Chunk.chunk_id)
                    .where(Chunk.document_id == existing_doc.id)
                    .order_by(Chunk.id)
                )
            )
            .scalars()
            .all()
        )
        return False, chunk_ids

    current = now or datetime.now(UTC)
    material_ts = seed_timestamp(
        spec.get("days_ago", 0),
        hour=spec.get("hour", 12),
        minutes_ago=spec.get("minutes_ago", 45),
        now=current,
    )
    approved_ts = min(current, material_ts + timedelta(minutes=20))

    data = spec["content"].encode("utf-8")
    md5 = hashlib.md5(data).hexdigest()
    await object_store.put_object(
        data, spec["storage_key"], content_type="text/markdown; charset=utf-8"
    )
    doc = Document(
        course_id=course.id,
        owner_id=uploader.id,
        scope="public",
        file_name=spec["file_name"],
        file_type="markdown",
        storage_key=spec["storage_key"],
        md5=md5,
        status="parsed",
        created_at=material_ts,
    )
    db.add(doc)
    await db.flush()

    blocks = parse_by_file_type("markdown", data, spec["file_name"])
    chapter_ids = await tree_builder.build_tree(db, blocks, course.id)
    chunks = semantic_splitter.split_blocks(blocks, doc.id, "public", chapter_ids)
    await index_document_chunks(
        doc, chunks, embedding=embedding, store=store, batch_size=EMBED_BATCH
    )
    db.add_all(
        Chunk(
            chunk_id=c["chunk_id"],
            document_id=doc.id,
            course_id=doc.course_id,
            chapter_id=c["chapter_id"],
            owner_id=doc.owner_id,
            scope="public",
            section=c["section"],
            page_num=c["page_num"],
            file_type=doc.file_type,
            content=c["content"],
            embedding_id=c["chunk_id"],
        )
        for c in chunks
    )

    chapter_id = next((cid for cid in chapter_ids if cid is not None), None)
    chapter = await db.get(Chapter, chapter_id) if chapter_id is not None else None
    if chapter is not None and spec.get("chapter_summary"):
        summary_collection = await store.get_or_create_collection(COLLECTION_SUMMARIES)
        vector_id = f"ch_{chapter.id}"
        [summary_vec] = await embedding.embed([spec["chapter_summary"]])
        await store.upsert(
            summary_collection,
            ids=[vector_id],
            embeddings=[summary_vec],
            metadatas=[{"course_id": course.id}],
            documents=[spec["chapter_summary"]],
        )
        chapter.summary_vector_id = vector_id

    valid_ratings = [(users[sno].id, stars) for sno, stars in spec.get("ratings", []) if sno in users]
    avg_rating = (
        round(sum(stars for _, stars in valid_ratings) / len(valid_ratings), 2)
        if valid_ratings
        else None
    )
    resource = Resource(
        document_id=doc.id,
        course_id=course.id,
        uploader_id=uploader.id,
        title=spec["title"],
        description=spec.get("description"),
        chapter_id=chapter_id,
        review_status="approved",
        download_count=spec.get("download_count", 0),
        rating=avg_rating,
        rating_count=len(valid_ratings),
        approved_at=approved_ts,
        created_at=material_ts,
    )
    db.add(resource)
    await db.flush()
    for rater_id, stars in valid_ratings:
        db.add(ResourceRating(user_id=rater_id, resource_id=resource.id, stars=stars))

    try:
        await invalidate_document_index(doc)
    except Exception as exc:
        warnings.append(f"BM25 缓存失效跳过（{spec['title']}）：{exc}")

    return True, [c["chunk_id"] for c in chunks]


async def seed_materials(db) -> tuple[dict[str, int], list[str]]:
    """灌入 --with-materials 演示课件、关注与示例问答历史（幂等，不写积分明细）。"""
    stats = {
        "materials_created": 0,
        "materials_skipped": 0,
        "chunks": 0,
        "follows_created": 0,
        "follows_skipped": 0,
        "qa_created": 0,
        "qa_skipped": 0,
    }
    warnings: list[str] = []
    demo_nos = [u["student_no"] for u in DEMO_USERS]
    users = {
        u.student_no: u
        for u in (await db.execute(select(User).where(User.student_no.in_(demo_nos)))).scalars().all()
    }
    if len(users) < len(demo_nos):
        return stats, ["演示账号不完整，跳过演示课件与问答历史种子"]

    demo_names = [c["name"] for c in DEMO_COURSES]
    courses = {
        c.name: c
        for c in (
            await db.execute(
                select(Course).where(Course.scope == "public", Course.name.in_(demo_names))
            )
        )
        .scalars()
        .all()
    }

    await object_store.ensure_bucket()
    embedding = get_embedding()
    store = get_vector_store()
    doc_chunks: dict[str, list[str]] = {}
    now = datetime.now(UTC)

    for spec in DEMO_MATERIALS:
        course = courses.get(spec["course"])
        uploader = users.get(spec["uploader"])
        if course is None or uploader is None:
            warnings.append(f"缺少课程或上传者，跳过课件「{spec['title']}」")
            continue
        created, chunk_ids = await _seed_single_material(
            db,
            spec,
            uploader=uploader,
            course=course,
            users=users,
            embedding=embedding,
            store=store,
            warnings=warnings,
            now=now,
        )
        doc_chunks[spec["course"]] = chunk_ids
        if created:
            stats["materials_created"] += 1
            stats["chunks"] += len(chunk_ids)
        else:
            stats["materials_skipped"] += 1

    for follow_spec in DEMO_FOLLOWS:
        user = users.get(follow_spec["student_no"])
        course = courses.get(follow_spec["course"])
        if user is None or course is None:
            continue
        exists = (
            await db.execute(
                select(Follow.id).where(
                    Follow.user_id == user.id,
                    Follow.target_type == "course",
                    Follow.target_id == course.id,
                )
            )
        ).scalar_one_or_none()
        if exists is None:
            db.add(Follow(user_id=user.id, target_type="course", target_id=course.id))
            stats["follows_created"] += 1
        else:
            stats["follows_skipped"] += 1

    for qa_spec in DEMO_QA_LOGS:
        user = users.get(qa_spec["student_no"])
        course = courses.get(qa_spec["course"])
        if user is None or course is None:
            continue
        exists = (
            await db.execute(
                select(QaLog.id).where(
                    QaLog.user_id == user.id,
                    QaLog.course_id == course.id,
                    QaLog.question == qa_spec["question"],
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            stats["qa_skipped"] += 1
            continue
        chunk_ids = doc_chunks.get(qa_spec["course"], [])
        if chunk_ids:
            answer = qa_spec["answer_template"].replace("{citation}", chunk_ids[0])
        else:
            answer = qa_spec["answer_template"].replace(" [{citation}]", "").replace("[{citation}]", "")
        qa_ts = seed_timestamp(
            qa_spec.get("days_ago", 0),
            hour=qa_spec.get("hour", 15),
            minutes_ago=qa_spec.get("minutes_ago", 20),
            now=now,
        )
        db.add(
            QaLog(
                user_id=user.id,
                question=qa_spec["question"],
                course_id=course.id,
                search_scope=qa_spec["search_scope"],
                top_chunks=chunk_ids[:4],
                answer=answer,
                model_provider="official",
                token_usage=qa_spec["token_usage"],
                latency_ms=qa_spec["latency_ms"],
                retrieval_metrics={"seeded": True, "returned_candidates": len(chunk_ids[:4])},
                created_at=qa_ts,
            )
        )
        stats["qa_created"] += 1

    return stats, warnings


async def reset_demo_materials(
    db, demo_users: list[User], demo_courses: list[Course]
) -> tuple[dict[str, int], list[str]]:
    """精确清理 --with-materials 创建的 QA 历史、课程关注、资源/切块/文档及外部存储与向量。"""
    stats = {"qa_logs": 0, "follows": 0, "resources": 0, "chunks": 0, "documents": 0}
    warnings: list[str] = []
    users_by_no = {u.student_no: u.id for u in demo_users}
    courses_by_name = {c.name: c.id for c in demo_courses}
    demo_user_ids = [u.id for u in demo_users]

    qa_questions = [q["question"] for q in DEMO_QA_LOGS]
    if demo_user_ids and qa_questions:
        stats["qa_logs"] = (
            await db.execute(
                delete(QaLog).where(
                    QaLog.user_id.in_(demo_user_ids),
                    QaLog.question.in_(qa_questions),
                )
            )
        ).rowcount

    follow_pairs = [
        and_(Follow.user_id == users_by_no[f["student_no"]], Follow.target_id == courses_by_name[f["course"]])
        for f in DEMO_FOLLOWS
        if f["student_no"] in users_by_no and f["course"] in courses_by_name
    ]
    if follow_pairs:
        stats["follows"] = (
            await db.execute(
                delete(Follow).where(Follow.target_type == "course", or_(*follow_pairs))
            )
        ).rowcount

    storage_keys = [m["storage_key"] for m in DEMO_MATERIALS]
    docs = (
        await db.execute(
            select(Document).where(
                Document.scope == "public",
                Document.storage_key.in_(storage_keys),
            )
        )
    ).scalars().all()
    if not docs:
        return stats, warnings

    doc_ids = [d.id for d in docs]
    doc_keys = [d.storage_key for d in docs]
    affected_cache_keys = {(d.course_id, d.scope, d.owner_id) for d in docs}
    chunk_rows = (
        await db.execute(select(Chunk.chunk_id, Chunk.chapter_id).where(Chunk.document_id.in_(doc_ids)))
    ).all()
    chunk_ids = [cid for cid, _ in chunk_rows]
    affected_chapter_ids = sorted({chid for _, chid in chunk_rows if chid is not None})

    resource_ids = list(
        (await db.execute(select(Resource.id).where(Resource.document_id.in_(doc_ids)))).scalars().all()
    )
    if resource_ids:
        await db.execute(
            delete(Favorite).where(
                Favorite.target_type == "resource",
                Favorite.target_id.in_(resource_ids),
            )
        )
        await db.execute(delete(ResourceRating).where(ResourceRating.resource_id.in_(resource_ids)))
        stats["resources"] = (
            await db.execute(delete(Resource).where(Resource.id.in_(resource_ids)))
        ).rowcount

    stats["chunks"] = (
        await db.execute(delete(Chunk).where(Chunk.document_id.in_(doc_ids)))
    ).rowcount

    summary_vec_ids: list[str] = []
    if affected_chapter_ids:
        chapters = (
            await db.execute(select(Chapter).where(Chapter.id.in_(affected_chapter_ids)))
        ).scalars().all()
        for ch in chapters:
            if ch.summary_vector_id:
                summary_vec_ids.append(ch.summary_vector_id)
                ch.summary_vector_id = None

    stats["documents"] = (
        await db.execute(delete(Document).where(Document.id.in_(doc_ids)))
    ).rowcount

    store = get_vector_store()
    try:
        if chunk_ids:
            collection = await store.get_or_create_collection(COLLECTION_PUBLIC)
            await store.delete(collection, chunk_ids)
        if summary_vec_ids:
            collection = await store.get_or_create_collection(COLLECTION_SUMMARIES)
            await store.delete(collection, summary_vec_ids)
    except Exception as exc:
        warnings.append(f"清理 Chroma 演示向量失败：{exc}")

    for key in doc_keys:
        try:
            await object_store.delete_object(key)
        except Exception as exc:
            warnings.append(f"清理 SeaweedFS 对象失败（{key}）：{exc}")

    for course_id, scope, owner_id in sorted(affected_cache_keys):
        try:
            await invalidate_bm25(course_id, scope, owner_id)
        except Exception as exc:
            warnings.append(f"重置 BM25 缓存跳过（course_id={course_id}）：{exc}")

    return stats, warnings


async def reset_demo(db, majors: dict[str, int]) -> tuple[list[str], dict[str, int]]:
    """精确删除本脚本创建的演示数据：种子社区内容 + 演示课件/问答 + 演示账号 + 示例课程。

    专业名单属 init_majors.py 管辖，不在此删除。先清社区内容与 --with-materials 产物，
    再做账号/课程删除；任一演示数据被其余业务数据引用则跳过该项并告警，绝不级联强删。
    返回 (警告, 删除统计)。
    """
    warnings: list[str] = []
    demo_nos = [u["student_no"] for u in DEMO_USERS]
    users = (await db.execute(select(User).where(User.student_no.in_(demo_nos)))).scalars().all()
    demo_names = [c["name"] for c in DEMO_COURSES]
    courses = (
        await db.execute(
            select(Course).where(
                Course.scope == "public", Course.name.in_(demo_names),
                Course.major_id.in_(majors.values()),
            )
        )
    ).scalars().all()
    content_stats = await reset_demo_content(db, [u.id for u in users])
    mat_stats, mat_warnings = await reset_demo_materials(db, list(users), list(courses))
    content_stats.update(mat_stats)
    warnings.extend(mat_warnings)
    for user in users:
        refs = await _dependency_count(db, user.id)
        if refs:
            warnings.append(f"账号 {user.student_no}（{user.nickname}）存在业务引用 {refs}，跳过删除")
            continue
        await db.execute(delete(AuthIdentity).where(AuthIdentity.user_id == user.id))
        await db.delete(user)
    for course in courses:
        refs = {}
        for model, col, label in _COURSE_DEPENDENCIES:
            count = (
                await db.execute(select(func.count()).select_from(model).where(col == course.id))
            ).scalar_one()
            if count:
                refs[label] = count
        if refs:
            warnings.append(f"课程「{course.name}」(id={course.id}) 存在业务引用 {refs}，跳过删除")
            continue
        await db.execute(delete(Chapter).where(Chapter.course_id == course.id))
        await db.delete(course)
    return warnings, content_stats


async def run(reset: bool, with_materials: bool = False) -> None:
    check_db_target()
    if reset:
        confirm_reset()
    items = parse_csv(MAJORS_CSV)
    m_created, m_skipped = await import_majors(items)

    material_stats: dict[str, int] | None = None
    async with SessionLocal() as db:
        majors = dict(
            (await db.execute(select(Major.name, Major.id))).all()
        )
        warnings: list[str] = []
        content_stats: dict[str, int] | None = None
        if reset:
            w, content_stats = await reset_demo(db, majors)
            warnings += w
            await db.commit()
        u_created, u_skipped, w = await seed_users(db, majors)
        warnings += w
        c_created, c_skipped, ch_created, ch_skipped, w = await seed_courses(db, majors)
        warnings += w
        p_created, p_skipped, cm_created, v_created, w = await seed_posts(db)
        warnings += w
        if with_materials:
            material_stats, mw = await seed_materials(db)
            warnings += mw
        await db.commit()

    print(f"专业名单：新增 {m_created}，跳过 {m_skipped}")
    print(f"演示账号：新增 {u_created}，跳过 {u_skipped}")
    print(f"示例课程：新增 {c_created}，跳过 {c_skipped}")
    print(f"课程章节：新增 {ch_created}，跳过 {ch_skipped}")
    print(f"演示帖子：新增 {p_created}，跳过 {p_skipped}")
    print(f"演示评论：新增 {cm_created}")
    print(f"演示点赞：新增 {v_created}")
    if material_stats is not None:
        print(
            f"演示课件：新增 {material_stats['materials_created']}，"
            f"跳过 {material_stats['materials_skipped']}，切块 {material_stats['chunks']}"
        )
        print(
            f"演示关注：新增 {material_stats['follows_created']}，"
            f"跳过 {material_stats['follows_skipped']}"
        )
        print(
            f"演示问答：新增 {material_stats['qa_created']}，"
            f"跳过 {material_stats['qa_skipped']}"
        )
    if content_stats is not None:
        print(
            f"reset 清理：帖子 {content_stats['posts']}，评论 {content_stats['comments']}，"
            f"点赞 {content_stats['votes']}，计分明细 {content_stats['score_logs']}，"
            f"课件文档 {content_stats.get('documents', 0)}，"
            f"资源 {content_stats.get('resources', 0)}，"
            f"切块 {content_stats.get('chunks', 0)}，"
            f"关注 {content_stats.get('follows', 0)}，"
            f"问答 {content_stats.get('qa_logs', 0)}"
        )
    for warning in warnings:
        print(f"警告：{warning}")

    role_names = {"student": "学生", "reviewer": "协审员", "builder": "共建者", "admin": "管理员"}
    print("\n演示账号清单（邮箱验证码通道登录，验证码见 EMAIL_CODE_ECHO / 邮件日志）：")
    print(f"{'学号':<10}{'昵称':<12}{'角色':<8}邮箱")
    for spec in DEMO_USERS:
        print(f"{spec['student_no']:<10}{spec['nickname']:<12}"
              f"{role_names[spec['role']]:<8}{spec['email']}")
    print("\n提示：管理员账号请使用 scripts/create_admin.py 单独创建。")


def main() -> None:
    parser = argparse.ArgumentParser(description="演示数据种子脚本（幂等；--reset 精确删除后重建）")
    parser.add_argument("--reset", action="store_true",
                        help="删除本脚本创建的演示数据后重建（需 ALLOW_SEED_RESET=1 或交互确认）")
    parser.add_argument("--with-materials", action="store_true",
                        help="同时灌入 3 份含公式与代码的演示 Markdown 课件、关注及示例问答")
    args = parser.parse_args()
    asyncio.run(run(args.reset, with_materials=args.with_materials))


if __name__ == "__main__":
    main()
