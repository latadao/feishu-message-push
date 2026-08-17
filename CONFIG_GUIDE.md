# Feishu Digest 配置与维护手册

> 用途：当你想**换搜索内容、改摘要/精筛提示词、增删某个搜索源（如不再搜 CAD）、改搜索地址**时，
> 直接按本手册定位要改的地方，不用通读全部代码。

---

## 一、两个核心文件

| 文件 | 作用 | 你平时主要改它 |
|---|---|---|
| `digest_keywords.json` | **搜什么**：关键词、RSS 源、arXiv 分类、Reddit 板块、品牌、跟踪项目、降权规则 | ✅ 最常改 |
| `digest.py` | **怎么搜 / 怎么总结 / 推到哪**：各源采集函数、LLM 提示词、评分、飞书卡片、运行参数 | ⚠️ 改搜索逻辑或提示词时才改 |

> 经验法则：**"搜什么词、搜哪些源" 全在 `digest_keywords.json`；"搜索地址、提示词模板、推送逻辑" 在 `digest.py`。**

---

## 二、场景 1：我想换搜索关键词 / 主题（最常见）

**改文件：`digest_keywords.json`**

结构说明：

```jsonc
{
  "topics": [            // 主题列表：每个主题一组关键词 + 品牌
    {
      "name": "主题名",
      "weight": 1.0,      // 权重，越大越优先（影响打分）
      "keywords": ["关键词1", "关键词2", ...],   // 中英文都写，小写匹配
      "brands": ["品牌1", "品牌2", ...]           // 可选：品牌/公司名
    }
  ],
  "track_projects": ["项目名1", "项目名2"],  // 精确跟踪的仓库/项目名（GitHub 全名或词条）
  "deprioritize": ["降权描述1", "降权描述2"], // 即使命中关键词也判不相关的情形（喂给 LLM 精筛）
  "rss_feeds": [ ... ],        // RSS 源（见场景 3）
  "reddit_subreddits": [ ... ],// Reddit 板块（见场景 4）
  "arxiv_categories": [ ... ]  // arXiv 分类（见场景 5）
}
```

**示例：把"CAD 与 AI 技术"主题删掉、只保留"汽车增程器"**
直接删掉 `digest_keywords.json` 里 `topics` 数组中 `name: "CAD 与 AI 技术"` 的整个 `{...}` 块即可。
其余源（RSS / arXiv / Reddit）里如果还含 CAD 相关关键词，按下面场景 3/4/5 一并清掉。

---

## 三、场景 2：我想彻底**去掉某一类搜索源**（如不再搜 CAD / 不再搜 GitHub）

### 3.1 关掉整个搜索源（最干净）

**改文件：`digest.py` → `main()` 采集段（约 750-762 行）**

```python
items = []
gh = collect_github(kw, since_iso)     # ← GitHub 搜索
hn = collect_hn(kw, since_ts)          # ← HackerNews
rss = collect_rss(kw, since_ts)        # ← RSS
rd = collect_reddit(kw, since_ts)      # ← Reddit
ax = collect_arxiv(kw, since_iso)      # ← arXiv
...
items += gh + hn + rss + rd + ax
```

要停掉某个源，把对应一行改成 `[]` 即可，例如**完全不搜 GitHub**：

```python
gh = []          # collect_github(kw, since_iso)  ← 注释掉，直接给空
```

> 注意：只是不再"收集"该源，函数本身还在，不影响其他源。

### 3.2 只从这个源里去掉某类关键词（而不是关掉整个源）

仍改 `digest_keywords.json` 里对应源的字段（见场景 1 / 3 / 4 / 5），把 CAD 相关词删掉即可，源继续保留。

---

## 四、场景 3：改 RSS 搜索源 / 地址

**改文件：`digest_keywords.json` → `rss_feeds`**

```jsonc
{
  "name": "源名称",
  "url": "https://example.com/feed/",   // ← RSS 地址改这里
  "lang": "en",                          // 语言标记（en/zh）
  "weight": 1.0,                         // 权重
  "keywords": ["只在该源内匹配的关键词"]  // 不写则抓全量
}
```

- **增源**：复制一个 `{...}` 块，改 `url` 和 `keywords`。
- **删源**：删掉整个 `{...}` 块。
- **改采集代码/地址格式**（一般不改）：`digest.py` 的 `collect_rss()`（约 261 行）。

---

## 五、场景 4：改 Reddit 搜索

**改文件：`digest_keywords.json` → `reddit_subreddits`**

```jsonc
"reddit_subreddits": [
  {"name": "subreddit名", "weight": 1.0, "keywords": ["词1", "词2"]}
]
```

- 当前文件里是空数组 `[]`（默认不搜 Reddit）。
- 搜索地址/逻辑在 `digest.py` 的 `collect_reddit()`（约 330 行），一般不用动。

---

## 六、场景 5：改 arXiv 搜索分类 / 地址

**改文件：`digest_keywords.json` → `arxiv_categories`**

```jsonc
{
  "name": "分类说明",
  "category": "cs.CG",     // ← arXiv 分类号改这里
  "weight": 0.9,
  "keywords": ["该分类内匹配的词"]
}
```

- 搜索接口基础地址在 `digest.py` 的 `collect_arxiv()`（约 396 行）：
  `base = "http://export.arxiv.org/api/query"`（一般不用改）。
- 增/删分类：在 `arxiv_categories` 数组里增删 `{...}` 块。

---

## 七、场景 6：改 **GitHub 搜索**

**两类东西要分清楚：**

### 7.1 搜什么词
→ 改 `digest_keywords.json` 的 `topics` / `track_projects`（同场景 1）。

### 7.2 搜索地址 / 参数
→ 改 `digest.py` 的 `github_search()`（约 168 行）：

```python
url = "https://api.github.com/search/repositories"   # ← 搜索端点
params = {"q": f"{query} created:>{since_iso}",       # ← 查询语法
          "sort": "stars", "order": "desc", "per_page": 10}
```

- 想换搜索类型（如搜 code 而非 repositories）：改 `url` 和 `params["q"]` 的语法。
- 限流间隔：`GITHUB_SEARCH_INTERVAL`（见第九节）。

---

## 八、场景 7：改 **摘要提示词**（LLM 总结）

**改文件：`digest.py` → `llm_summary()`（约 526-538 行）**

```python
prompt = (
    "你是一名资深行业分析师。请将以下资讯用简体中文精炼总结，"
    "不论原文是何种语言都统一翻译成中文。\n"
    "严格按以下三点各写一句（每句不超过 35 字）...\n"
    "是什么：...\n能做什么：...\n怎么做到：...\n"
    f"标题：{title}\n描述：{desc}"
)
```

- 改这里就能改**每条资讯的摘要风格/格式/字数**。
- 摘要长度/温度：`_llm_post(prompt, max_tokens=240, temperature=0.3)`（约 540 行）。

---

## 九、场景 8：改 **LLM 语义精筛提示词**（判断相关与否）

**改文件：`digest.py` → `llm_relevant_batch()`（约 568-584 行）**

```python
prompt = (
    "你是行业资讯筛选助手。" + topics_desc +
    "以下是若干资讯，请逐条判断是否与以上主题真正相关；..."
)
```

- `topics_desc` 由 `build_topics_desc()`（约 546 行）从 `digest_keywords.json` 的
  `topics` + `deprioritize` **自动拼出来**，所以"关注哪些主题 / 哪些情况判不相关"
  不用改代码，改 JSON 即可。
- 想改精筛的**语气/严格度/输出格式**，改这里的 `prompt` 模板。

---

## 十、场景 9：改运行参数（回看天数、去重、条数、限流）

全部是 `digest.py` 顶部环境变量（约 57-63 行），可用环境变量覆盖，无需改代码：

| 变量 | 默认                  | 含义 | 代码位置 |
|---|---------------------|---|---|
| `LLM_BASE_URL` | 智谱 glm              | LLM 接口地址（**内网地址别提交到 GitHub**） | 57 行 |
| `LLM_MODEL` | glm-4.7-flash       | 模型名 | 58 行 |
| `LLM_CALL_INTERVAL` | 1.5                 | LLM 调用间隔(秒) | 59 行 |
| `DIGEST_TOP_N` | 10                  | 每日推送条数 | 60 行 |
| `LOOKBACK_DAYS` | 1                   | 日常回看天数 | 61 行 |
| `INIT_LOOKBACK_DAYS` | 90                  | **首次运行**回看天数（seen.json 不存在时） | 62 行 |
| `SEEN_RETENTION_DAYS` | 5                   | 去重记录保留天数（过期可重推） | 63 行 |
| `GITHUB_SEARCH_INTERVAL` | 3.0(有token)/6.2(匿名) | GitHub 搜索间隔(秒) | 72 行 |

**环境变量用法（本地 PowerShell）：**
```powershell
$env:LOOKBACK_DAYS="1"
$env:INIT_LOOKBACK_DAYS="90"
$env:LLM_BASE_URL="https://你的内网或公网/v1"
```

---

## 十一、场景 10：改推送目标（飞书）

**改文件：`digest.py`**
- Webhook / 签名：`FEISHU_WEBHOOK` / `FEISHU_SECRET`（环境变量，约 51 行）。
- 卡片样式：`build_card()`（约 648 行）。
- 真实发送：`push_feishu()`（约 695 行附近）。
- **本地调试模式**（不真推、不写 seen）：`main()` 末尾约 820-825 行，
  `ok = False` 写死即本地模式；切回真实推送改为 `ok = push_feishu(card)`。

---

## 十二、常见组合操作速查

| 我想做的事 | 改哪里 |
|---|---|
| 不再搜 CAD | `digest_keywords.json` 删 `topics` 里 CAD 块 + 清 RSS/arXiv 中 CAD 词；或 `digest.py` 关对应源 |
| 换一批关键词 | `digest_keywords.json` 的 `topics` |
| 加一个 RSS 源 | `digest_keywords.json` 的 `rss_feeds` 加块 |
| 换 LLM 地址 | 环境变量 `LLM_BASE_URL`（别写死进代码） |
| 改摘要风格 | `digest.py` `llm_summary()` 的 `prompt` |
| 改"哪些算相关" | `digest_keywords.json` 的 `topics` + `deprioritize` |
| 首次回填历史 | `INIT_LOOKBACK_DAYS`（默认 90），删掉 `seen.json` 触发首次 |
| 日常只看 1 天 | `LOOKBACK_DAYS`（默认 1） |
| 防止重复推送更久 | 调大 `SEEN_RETENTION_DAYS` |
| 暂停某个搜索平台 | `digest.py` `main()` 采集段把那行改成 `[]` |

---

## 十三、重要提醒

1. **内网 LLM 地址（如 `lpai-llm.lixiang.com`）只能本地/内网访问，GitHub Actions 上访问不到。**
   上 GitHub 时请在 Secrets 里配公网 `LLM_BASE_URL`，不要把内网地址 commit 进仓库。
2. **本地调试模式 `ok=False` 不会写 `seen.json`**，所以每次都被判定为"首次运行"（一直走 `INIT_LOOKBACK_DAYS`）。
   验证无误后切回 `ok = push_feishu(card)` 才会落地去重。
3. `digest_keywords.json` 字段大小写、逗号、引号要合法 JSON，否则 `load_keywords()` 会抛错。
