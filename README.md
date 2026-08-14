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
cron(UTC 01:00 = 北京 09:00)
  → checkout 代码
  → setup-python + pip install
  → python digest.py
       1. 采集：GitHub Search + Hacker News(Algolia) + RSS + Reddit + arXiv
       2. 打分：相关(关键词命中数) + 最新(7天线性衰减) + 权威(来源权重) + 热度
       3. 去重：对比 seen.json（规范化 URL 作键，已成功推送的不再推）
       4. 摘要：配了 LLM_API_KEY 走大模型，统一中文、按「是什么/能做什么/怎么做到」三点精炼
       5. 组装飞书 interactive 卡片
  → POST 到飞书群机器人 webhook（仅推送成功才写回 seen.json）
  → 把 seen.json 存进 artifact（下次去重用）
```

失败兜底：任一步报错脚本即 `exit(1)`，当天**不推送任何垃圾文本**；可在 Actions 页面手动 `workflow_dispatch` 重跑。

---

## 二、文件结构

```
feishu-digest/
├── digest.py                 # 主脚本（采集+打分+摘要+推送）
├── digest_keywords.json      # 关键词表（按你的行业维护）
├── requirements.txt          # 仅 requests
├── .github/workflows/daily.yml  # 定时任务定义
├── .gitignore
└── seen.json                 # 运行时自动生成（去重记录，已 gitignore）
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

> 不要在 GitHub Actions 日志里 `echo $FEISHU_WEBHOOK`，那会绕过打码把密钥暴露给任何能看日志的人。仓库 `.gitignore` 已排除 `seen.json` / `.venv/` / `.idea/` / `run.log`，提交前请确认这些不会被带上去。

---

## 四、部署到 GitHub（一次性）

1. 在 GitHub 新建一个**私有仓库**（如 `feishu-digest`）。
2. 把本目录内容 push 上去（`seen.json` 已被 `.gitignore` 排除）。
3. 仓库 **Settings → Secrets and variables → Actions → New repository secret**，按需填：
   - `FEISHU_WEBHOOK`（必填）：你的飞书群机器人地址
   - `FEISHU_SECRET`（建议）：飞书机器人「签名校验」密钥，开启签名校验后必填（防 URL 泄露被滥用）
   - `GITHUB_TOKEN`：不用手动建，GitHub 自动提供（Actions 内可用）
   - `LLM_API_KEY`（可选）：智谱 / OpenAI 兼容 key
   - `LLM_BASE_URL`（可选）：默认智谱；用 OpenAI 填 `https://api.openai.com/v1`
   - `LLM_MODEL`（可选）：默认 `glm-4.7-flash`
4. 打开仓库 **Actions** 页，启用 workflow。首次可点 **Run workflow** 手动触发验证。
5. 之后每天北京 09:00 自动跑。

---

## 五、调度时间说明

GitHub cron 用 **UTC**。`0 1 * * *` = UTC 01:00 = 北京 09:00。
注意 GitHub 定时任务有「最多延迟 15 分钟」的已知行为，介意的话可改 `0 0 * * *`（北京 08:00）留余量。

---

## 六、自定义关键词

编辑 `digest_keywords.json`：
- `topics[].keywords` / `brands`：命中即加分，`weight` 调重要性（增程器/CAD 设 1.0，工程软件 0.8）。
- `track_projects`：固定盯一批项目（zoo / CADmium / build123d …），命中权重 1.0。
- `rss_feeds`：RSS 源列表，每项含 `url` / `lang`(en|zh) / `weight` / `keywords`（按站点语言配，中文站用中文词、英文站用英文词）。
- `reddit_subreddits`：Reddit 板块列表，每项含 `name`(r/xxx) / `weight` / `keywords`（英文）。
- `arxiv_categories`：arXiv 分类列表，每项含 `category`(如 cs.CG) / `weight` / `keywords`（英文，贴合论文方向）。
- `deprioritize`：目前仅作记录，未参与降权（如需可在 `score_item` 里加逻辑）。

---

## 七、已知局限

- 中文行业新闻现由 RSS 源（36氪/虎嗅/掘金 RSSHub）覆盖，不再只依赖 HN 英文源；GitHub 纯中文仓库搜索命中仍偏低，无影响。
- Reddit 有公开 `.json` 但偶发限流（429），脚本自动跳过该 subreddit 当次查询，次日重试。
- arXiv 不支持服务端时间过滤，脚本拉取近期列表后在本地按 `LOOKBACK_DAYS` 过滤，命中关键词才入池。
- 视觉类 text-to-3D（Meshy 等）已降权，默认不入 Top 5。
- 打分是启发式，初期建议手动看几天再放开全自动。
