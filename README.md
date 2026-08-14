# 行业资讯每日摘报（飞书群机器人）

每天北京 09:00 自动从 **GitHub / Hacker News / RSS / Reddit / arXiv** 采集「汽车增程器 / text-to-CAD / CAD 自动化」
相关资讯，打分排序后推送到飞书群。整套流程跑在 GitHub Actions 上，**不需要你开电脑，也不需要 AI 在线**。

资讯源分布（关键词按站点语言/特性区分，中文站用中文词、英文站用英文词）：
- GitHub Search —— 开源项目（偏英文）
- Hacker News (Algolia) —— 技术讨论（偏英文）
- RSS —— CarNewsChina / InsideEVs / Electrek / Engineering.com / 36氪 / 虎嗅 / 掘金(RSSHub)，中英混合
- Reddit —— r/electricvehicles / r/cad / r/MechanicalEngineering / r/3Dprinting
- arXiv —— cs.CG / cs.GR / cs.AI 预印本论文（贴合 AI-CAD / B-rep 生成方向）

---

## 一、它每天做什么（流程）

```
cron(UTC 00:00 = 北京 08:00)
  → checkout 代码
  → setup-python + pip install
  → python digest.py
       1. 采集：GitHub Search + Hacker News(Algolia) + RSS + Reddit + arXiv
          （GitHub 查询按 GitHub Search API 限额强制限速，逐词间隔 2~7 秒）
       2. 打分：相关(关键词命中数) + 最新(7天线性衰减) + 权威(来源权重) + 热度
       3. 去重：对比 seen.json（规范化 URL -> 推送日期，已推送且未过期的不再推）
       4. LLM 语义精筛：主题描述从 digest_keywords.json 的 topics/deprioritize 动态拼接，不写死在代码里
       5. 摘要：配了 LLM_API_KEY 走大模型，统一中文、按「是什么/能做什么/怎么做到」三点精炼
       6. 组装飞书 interactive 卡片
  → POST 到飞书群机器人 webhook（仅推送成功才写回 seen.json，并清理超过 SEEN_RETENTION_DAYS 天的旧记录）
  → git commit + push 回 seen.json（下次运行直接从仓库读，不依赖 artifact）
```

失败兜底：任一步报错脚本即 `exit(1)`，当天**不推送任何垃圾文本**；可在 Actions 页面手动 `workflow_dispatch` 重跑。

> 之所以把定时提前到北京 08:00（比原 09:00 早 1 小时）：GitHub Search 限速后单次运行耗时变长，留出缓冲避免赶不上你期望的推送时间点。

---

## 二、文件结构

```
feishu-digest/
├── digest.py                 # 主脚本（采集+打分+摘要+推送）
├── digest_keywords.json      # 关键词表（按你的行业维护）
├── requirements.txt          # 仅 requests
├── .github/workflows/daily.yml  # 定时任务定义
├── .gitignore
└── seen.json                 # 去重记录（{规范化URL: 推送日期}，默认保留 5 天，由 workflow 自动 commit 回仓库）
```

---

## 三、本地先试跑（不看代码也能跑）

```bash
cd feishu-digest
pip install -r requirements.txt

# 打印模式（不推送，只看采集/打分结果）
python digest.py

# 真实推送：把飞书 webhook 塞进环境变量
export FEISHU_WEBHOOK="https://open.feishu.cn/open-apis/bot/v2/hook/xxxx"
python digest.py

# 可选：让摘要更通顺（走智谱 glm，免费梯队）
export LLM_API_KEY="你的智谱key"
export LLM_BASE_URL="https://open.bigmodel.cn/api/paas/v4"
export LLM_MODEL="glm-4.7-flash"
python digest.py
```

> 飞书 webhook URL 是**密钥**，不要写进代码、不要提交到仓库、不要发到群里。

---

## 三（补）· 密钥安全（务必看）

**飞书 URL 和 API key 只要走 GitHub Secrets，就不会泄露。** 具体三层防护：

1. **存**：所有密钥填在 仓库 `Settings → Secrets and variables → Actions`，绝不写进代码、绝不 `git commit`。本脚本只从环境变量读（`FEISHU_WEBHOOK` / `LLM_API_KEY` / `FEISHU_SECRET`），且运行时**绝不 print 这些值**。
2. **库**：仓库设为 **Private**。公开仓库里 Secrets 也不会显示在 UI 或 `git clone` 中，但私有是最稳妥的底线。
3. **双重保险（强烈建议）**：在**飞书机器人安全设置里开启「签名校验」**，拿到签名密钥后，填进 Secrets 的 `FEISHU_SECRET`。这样即便 webhook URL 哪天意外泄露，别人没有签名密钥也**发不进你的群**。脚本已内置 `HMAC-SHA256` 签名逻辑，配了 `FEISHU_SECRET` 就自动生效，没配则裸发（兼容）。

> 不要在 GitHub Actions 日志里 `echo $FEISHU_WEBHOOK`，那会绕过打码把密钥暴露给任何能看日志的人。仓库 `.gitignore` 已排除 `.venv/` / `.idea/` / `run.log`。`seen.json` 不含密钥，已改为随 workflow 自动 commit 回仓库（用于跨天去重），不再 gitignore。

---

## 四、部署到 GitHub（一次性）

1. 在 GitHub 新建一个**私有仓库**（如 `feishu-digest`）。
2. 把本目录内容 push 上去。
3. 仓库 **Settings → Secrets and variables → Actions → New repository secret**，按需填：
   - `FEISHU_WEBHOOK`（必填）：你的飞书群机器人地址
   - `FEISHU_SECRET`（建议）：飞书机器人「签名校验」密钥，开启签名校验后必填（防 URL 泄露被滥用）
   - `GITHUB_TOKEN`：不用手动建，GitHub 自动提供（Actions 内可用）
   - `LLM_API_KEY`（可选）：智谱 / OpenAI 兼容 key
   - `LLM_BASE_URL`（可选）：默认智谱；用 OpenAI 填 `https://api.openai.com/v1`
   - `LLM_MODEL`（可选）：默认 `glm-4.7-flash`
4. workflow 需要把 `seen.json` commit 回仓库，Settings → Actions → General → Workflow permissions 需设为 **Read and write permissions**（workflow 文件里也已声明 `permissions: contents: write`）。
5. 打开仓库 **Actions** 页，启用 workflow。首次可点 **Run workflow** 手动触发验证。
6. 之后每天北京 08:00 自动跑。

---

## 五、调度时间说明

GitHub cron 用 **UTC**。`0 0 * * *` = UTC 00:00 = 北京 08:00。
比 v1 提前了 1 小时：GitHub Search 关键词数量多（约 70 个），按限额限速后单次运行可能耗时数分钟，提前留出缓冲。
注意 GitHub 定时任务仍有「最多延迟 15 分钟」的已知行为。

---

## 六、自定义关键词

编辑 `digest_keywords.json`：
- `topics[].keywords` / `brands`：命中即加分，`weight` 调重要性（增程器/CAD 设 1.0，工程软件 0.8）。同时会被拼进 LLM 语义精筛的主题描述（见下），改这里即生效，不需要改代码。
- `track_projects`：固定盯一批项目（zoo / CADmium / build123d …），命中权重 1.0。
- `rss_feeds`：RSS 源列表，每项含 `url` / `lang`(en|zh) / `weight` / `keywords`（按站点语言配，中文站用中文词、英文站用英文词）。
- `reddit_subreddits`：Reddit 板块列表，每项含 `name`(r/xxx) / `weight` / `keywords`（英文）。
- `arxiv_categories`：arXiv 分类列表，每项含 `category`(如 cs.CG) / `weight` / `keywords`（英文，贴合论文方向）。
- `deprioritize`：会被拼进 LLM 语义精筛 prompt，让模型把这些情况判为不相关（不参与关键词打分降权）。

---

## 七、已知局限

- 中文行业新闻现由 RSS 源（36氪/虎嗅/掘金 RSSHub）覆盖，不再只依赖 HN 英文源；GitHub 纯中文仓库搜索命中仍偏低，无影响。
- Reddit 有公开 `.json` 但偶发限流（429），脚本自动跳过该 subreddit 当次查询，次日重试。
- arXiv 不支持服务端时间过滤，脚本拉取近期列表后在本地按 `LOOKBACK_DAYS` 过滤，命中关键词才入池。
- 视觉类 text-to-3D（Meshy 等）已降权，默认不入 Top 5。
- GitHub Search 限速已按官方文档设置（未认证 10次/分钟，认证 30次/分钟），约 70 个关键词逐一限速查询，单次运行 GitHub 采集阶段可能耗时数分钟；如遇二级限流（403 带 `retry-after`）脚本会按其要求等待后重试一次，不会跳过。
- 去重记录 `seen.json` 默认只保留最近 `SEEN_RETENTION_DAYS`（默认 5）天的推送记录，过期自动清理，避免文件无限增长；同一条资讯超过保留期后如果仍在候选池，会被重新推送。
- 打分是启发式，初期建议手动看几天再放开全自动。
