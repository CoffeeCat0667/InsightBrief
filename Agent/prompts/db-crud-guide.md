# 数据库命令行 CRUD 指南

InsightBrief 文章与简报的纯命令行增删改查操作手册。

## 连接数据库

### 方式一：psql 命令行

```bash
# DSN 由用户提供, 格式: postgresql://user:password@host:port/dbname
# 密码中的 @ 须 URL 编码为 %40
psql "<user-provided-dsn>"
```

### 方式二：项目内 Python 脚本

```bash
# 在项目根目录执行
python -c "
from Services.App.db import SessionLocal
from Services.App.models import *
with SessionLocal() as s:
    print('连接成功')
"
```

---

## 查 (Read)

### psql 常用查询

```sql
-- 列出所有表
\dt

-- 查看表结构
\d articles
\d briefs
\d brief_items

-- 文章总数
SELECT count(*) FROM articles;

-- 最新 10 篇文章
SELECT id, source_id, left(title, 50) as title, category, created_at
FROM articles ORDER BY created_at DESC LIMIT 10;

-- 按来源统计文章数
SELECT source_id, count(*) as cnt FROM articles GROUP BY source_id ORDER BY cnt DESC;

-- 按分类统计
SELECT category, count(*) as cnt FROM articles GROUP BY category ORDER BY cnt DESC;

-- 查看某篇文章详情
SELECT * FROM articles WHERE id = 1;

-- 查看文章段落
SELECT seq, type, left(content, 80) as content
FROM article_contents WHERE article_id = 1 ORDER BY seq;

-- 查看文章媒体
SELECT kind, url, caption FROM article_media WHERE article_id = 1;

-- 搜索标题含关键词的文章
SELECT id, source_id, title, category FROM articles
WHERE title ILIKE '%china%' ORDER BY created_at DESC LIMIT 20;

-- 查看有翻译的文章
SELECT id, left(title, 40) as title, left(translated_title, 40) as translated_title
FROM articles WHERE translated_title IS NOT NULL LIMIT 10;

-- 简报任务列表
SELECT id, status, progress, stage, created_at
FROM brief_tasks ORDER BY created_at DESC LIMIT 10;

-- 简报列表 (含任务状态)
SELECT b.id, b.category, b.title, bt.status, b.created_at
FROM briefs b JOIN brief_tasks bt ON b.task_id = bt.id
ORDER BY b.created_at DESC LIMIT 10;

-- 某条简报的条目
SELECT bi.seq, bi.title_cn, bi.source_name, bi.url
FROM brief_items bi WHERE bi.brief_id = 1 ORDER BY bi.seq;

-- 简报条目关联原文
SELECT bi.seq, bi.title_cn, a.title as original_title, a.url
FROM brief_items bi
JOIN articles a ON bi.article_id = a.id
WHERE bi.brief_id = 1 ORDER BY bi.seq;

-- 抓取任务统计
SELECT ct.id, ct.status, ct.progress,
       (SELECT count(*) FROM crawl_runs WHERE task_id = ct.id) as run_count
FROM crawl_tasks ct ORDER BY ct.created_at DESC LIMIT 10;
```

### Python 脚本查询

```python
# query_articles.py — 放在项目根目录执行
from Services.App.db import SessionLocal
from Services.App.models import Article, Brief, BriefItem, BriefTask
from sqlalchemy import func

with SessionLocal() as s:
    # 文章总数
    total = s.scalar(select(func.count()).select_from(Article))
    print(f"文章总数: {total}")

    # 最新 5 篇
    for a in s.query(Article).order_by(Article.created_at.desc()).limit(5).all():
        print(f"  [{a.source_id}] {a.title[:50]}  分类={a.category}")

    # 简报条目
    for bi in s.query(BriefItem).filter_by(brief_id=1).order_by(BriefItem.seq).all():
        print(f"  {bi.seq}. {bi.title_cn or '(无中文标题)'}")
```

---

## 增 (Create)

### 插入文章 (psql)

```sql
-- 插入一篇文章 (需先有对应的 source_id)
INSERT INTO articles (source_id, external_id, url, title, content, language, category)
VALUES ('bbc', 'test-001', 'https://example.com/article/1', 'Test Article', 'Full text here.', 'en', 'politics')
RETURNING id;

-- 插入文章段落
INSERT INTO article_contents (article_id, seq, type, content)
VALUES (1, 0, 'text', '第一段内容'),
       (1, 1, 'heading', '第二段标题'),
       (1, 2, 'text', '第三段内容');

-- 插入媒体
INSERT INTO article_media (article_id, kind, url, caption)
VALUES (1, 'image', 'https://example.com/img.jpg', '图片说明');
```

### 插入文章 (Python)

```python
from Services.App.db import SessionLocal
from Services.App.models import Article, ArticleContent

with SessionLocal() as s:
    art = Article(
        source_id="bbc",
        external_id="manual-001",
        url="https://example.com/article",
        title="手动插入的文章",
        content="全文内容",
        language="en",
        category="technology",
    )
    s.add(art)
    s.flush()  # 获取 art.id

    s.add(ArticleContent(article_id=art.id, seq=0, type="text", content="段落一"))
    s.add(ArticleContent(article_id=art.id, seq=1, type="text", content="段落二"))
    s.commit()
    print(f"插入成功, id={art.id}")
```

### 创建简报任务 (psql)

```sql
-- 创建简报任务 (user_id=1 为 admin)
INSERT INTO brief_tasks (user_id, status, params)
VALUES (1, 'pending', '{"source_ids": ["bbc"], "max_items": 30}')
RETURNING id;
```

---

## 改 (Update)

### 更新文章 (psql)

```sql
-- 更新分类
UPDATE articles SET category = 'economy' WHERE id = 1;

-- 填写翻译
UPDATE articles
SET translated_title = '中文标题', translated_content = '中文全文内容'
WHERE id = 1;

-- 填写摘要
UPDATE articles SET summary = '这是一篇关于...' WHERE id = 1;

-- 批量更新: 将某来源所有未分类文章标为 politics
UPDATE articles SET category = 'politics'
WHERE source_id = 'bbc' AND category IS NULL;

-- 更新简报任务状态
UPDATE brief_tasks SET status = 'completed', progress = 100, stage = '完成'
WHERE id = 1;
```

### 更新文章 (Python)

```python
from Services.App.db import SessionLocal
from Services.App.models import Article

with SessionLocal() as s:
    art = s.get(Article, 1)
    if art:
        art.category = "culture"
        art.translated_title = "中文标题"
        art.translated_content = "中文全文"
        s.commit()
        print("更新成功")
```

---

## 删 (Delete)

### 删除文章 (psql)

```sql
-- 删除单篇文章 (会级联删除 article_contents 和 article_media)
-- 注意: 如果文章被 brief_items 引用, 会因 RESTRICT 约束失败
DELETE FROM articles WHERE id = 1;

-- 先解除简报引用再删除
DELETE FROM brief_items WHERE article_id = 1;
DELETE FROM articles WHERE id = 1;

-- 删除某来源所有文章
DELETE FROM articles WHERE source_id = 'bbc';

-- 清空所有文章 (危险!)
DELETE FROM articles;
```

### 删除简报 (psql)

```sql
-- 删除简报条目
DELETE FROM brief_items WHERE brief_id = 1;

-- 删除简报 (会级联删除 brief_items)
DELETE FROM briefs WHERE id = 1;

-- 删除简报任务 (会级联删除 briefs 和 brief_items)
DELETE FROM brief_tasks WHERE id = 1;
```

### 删除文章 (Python)

```python
from Services.App.db import SessionLocal
from Services.App.models import Article

with SessionLocal() as s:
    art = s.get(Article, 1)
    if art:
        s.delete(art)
        s.commit()
        print("删除成功")
```

---

## 表结构速查

```
articles
├── id (PK)
├── source_id (FK → sources)
├── external_id, url, title, subtitle
├── author_name, author_url, publish_time, language
├── content (全文), translated_title, translated_content, summary
├── category (politics/economy/culture/technology)
├── crawled_at, created_at, updated_at
├── contents → article_contents (段落)
└── media → article_media (图片/视频)

brief_tasks
├── id (PK), user_id (FK → users)
├── origin_crawl_task_id (FK → crawl_tasks, nullable)
├── status, progress, stage, message
├── params, error, stats (JSONB)
└── briefs → briefs (简报)

briefs
├── id (PK), task_id (FK → brief_tasks)
├── category, title, summary, stats (JSONB)
└── items → brief_items (条目)

brief_items
├── id (PK), brief_id (FK → briefs)
├── article_id (FK → articles, RESTRICT)
├── seq, title_cn, summary, category
├── source_name, url, meta (JSONB)
```

---

## 常见问题

**Q: 删除文章报错 `foreign key constraint`？**
A: 文章被 `brief_items` 或 `article_contents` 引用。先删引用记录：
```sql
DELETE FROM brief_items WHERE article_id = <id>;
DELETE FROM article_contents WHERE article_id = <id>;
DELETE FROM article_media WHERE article_id = <id>;
DELETE FROM articles WHERE id = <id>;
```

**Q: 密码含特殊字符连不上 psql？**
A: 用单引号包裹整个连接串，特殊字符 URL 编码：
```bash
psql 'postgresql://user:%40password@host:5432/db'
```

**Q: 查看某篇文章被哪些简报引用？**
```sql
SELECT bi.brief_id, b.title, bt.status
FROM brief_items bi
JOIN briefs b ON bi.brief_id = b.id
JOIN brief_tasks bt ON b.task_id = bt.id
WHERE bi.article_id = 1;
```

---

## 事件链 (event_chains) CRUD

### 查 (Read)

```sql
-- 事件链列表
SELECT id, title, status,
       (SELECT count(*) FROM event_chain_articles WHERE chain_id = event_chains.id) as article_count,
       created_at
FROM event_chains ORDER BY created_at DESC;

-- 某条事件链详情
SELECT * FROM event_chains WHERE id = 1;

-- 事件链包含的文章 (按时间排序)
SELECT eca.seq, eca.note, a.id as article_id, a.title, a.source_id, a.created_at, a.url
FROM event_chain_articles eca
JOIN articles a ON eca.article_id = a.id
WHERE eca.chain_id = 1
ORDER BY eca.seq;

-- 按状态筛选
SELECT id, title, status, created_at FROM event_chains WHERE status = 'active';

-- 按标签筛选
SELECT id, title, tags FROM event_chains WHERE tags @> '["军事"]';

-- 查看某篇文章被哪些事件链引用
SELECT ec.id, ec.title, ec.status
FROM event_chain_articles eca
JOIN event_chains ec ON eca.chain_id = ec.id
WHERE eca.article_id = 1;
```

### 增 (Create)

```sql
-- 创建事件链
INSERT INTO event_chains (user_id, title, description, status, tags)
VALUES (1, '2024台湾海峡军事演习', '跟踪解放军环台军演后续发展', 'active', '["军事", "两岸"]')
RETURNING id;

-- 添加文章到事件链 (seq 按时间递增)
INSERT INTO event_chain_articles (chain_id, article_id, note, seq)
VALUES (1, 42, '首次报道 — 事件起因', 1);

-- 批量添加
INSERT INTO event_chain_articles (chain_id, article_id, note, seq)
VALUES
  (1, 58, '后续: 国防部回应', 2),
  (1, 73, '转折: 美方表态', 3),
  (1, 89, '最新: 演习结束总结', 4);
```

### 改 (Update)

```sql
-- 更新事件链状态
UPDATE event_chains SET status = 'tracking' WHERE id = 1;
UPDATE event_chains SET status = 'archived' WHERE id = 1;

-- 更新事件链描述
UPDATE event_chains SET description = '新的关注点说明' WHERE id = 1;

-- 更新标签
UPDATE event_chains SET tags = '["军事", "两岸", "国际"]' WHERE id = 1;

-- 更新文章注释
UPDATE event_chain_articles SET note = '补充说明: 此篇为关键转折' WHERE id = 1;
```

### 删 (Delete)

```sql
-- 从事件链移除单篇文章
DELETE FROM event_chain_articles WHERE chain_id = 1 AND article_id = 42;

-- 删除整个事件链 (级联删除关联记录)
DELETE FROM event_chain_articles WHERE chain_id = 1;
DELETE FROM event_chains WHERE id = 1;

-- 或直接删事件链 (CASCADE 自动清理)
DELETE FROM event_chains WHERE id = 1;
```

### Python 脚本

```python
from Services.App.db import SessionLocal
from Services.App.models import EventChain, EventChainArticle, Article

with SessionLocal() as s:
    # 创建事件链
    chain = EventChain(user_id=1, title="测试事件", description="跟踪说明", status="active")
    s.add(chain)
    s.flush()

    # 添加文章
    s.add(EventChainArticle(chain_id=chain.id, article_id=1, note="起因报道", seq=1))
    s.commit()
    print(f"事件链 id={chain.id}")

    # 查看事件链
    for eca in s.query(EventChainArticle).filter_by(chain_id=chain.id).order_by(EventChainArticle.seq).all():
        art = s.get(Article, eca.article_id)
        print(f"  {eca.seq}. [{art.source_id}] {art.title[:40]}  注释: {eca.note}")
```
