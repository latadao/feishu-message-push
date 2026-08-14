#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
行业资讯每日摘报 -> 飞书群机器人
=================================
独立可运行的 Python 脚本，配合 GitHub Actions（或任何 cron）每天定时执行：

    1. 从 GitHub Search API / Hacker News(Algolia) 采集行业相关条目
    2. 按「相关 + 最新 + 权威 + 热度」四维打分，取 Top N（默认 5）
    3. 可选调用 LLM 生成中文摘要（默认规则摘要，零外部依赖）
    4. 组装飞书 interactive 卡片，POST 到群机器人 webhook

所有密钥走环境变量（GitHub Secrets / 本地 .env）：
    FEISHU_WEBHOOK  飞书群机器人 webhook 地址（必填，否则仅打印不推送）
    GITHUB_TOKEN    可选，提升 GitHub API 限额（60 -> 5000 次/小时）
    LLM_API_KEY     可选，配置后用 LLM 生成摘要
    LLM_BASE_URL    可选，OpenAI 兼容接口，默认智谱 glm
    LLM_MODEL       可选，默认 glm-4.7-flash
    DIGEST_TOP_N    可选，每日条数，默认 5
    LOOKBACK_DAYS   可选，回看最近几天，默认 1

零重依赖：仅 requests。
"""

import os
import sys
import json
import math
import time
import hmac
import hashlib
import base64
import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

try:
    import requests
except ImportError:
    sys.exit("缺少 requests，请先: pip install requests")

HERE = Path(__file__).resolve().parent
KEYWORDS_FILE = HERE / "digest_keywords.json"
SEEN_FILE = HERE / "seen.json"

# ---------- 配置（来自环境变量） ----------
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK", "")
FEISHU_SECRET = os.environ.get("FEISHU_SECRET", "")   # 飞书机器人签名校验密钥（建议开启）
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://lpai-llm.lixiang.com/inference/qwen/qwen3-next-80b-a3b-instruct/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen__qwen3-next-80b-a3b-instruct")
TOP_N = int(os.environ.get("DIGEST_TOP_N", "5"))
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "1"))

GH_HEADERS = {"Accept": "application/vnd.github+json"}
if GITHUB_TOKEN:
    GH_HEADERS["Authorization"] = f"Bearer {GITHUB_TOKEN}"


def log(*a):
    print("[digest]", *a, flush=True)


# ---------- 关键词 ----------
def load_keywords():
    if not KEYWORDS_FILE.exists():
        log("未找到 digest_keywords.json，使用内置最小关键词")
        return {"topics": [{"name": "CAD", "weight": 1.0,
                             "keywords": ["build123d", "CadQuery", "text-to-CAD"]}]}
    return json.loads(KEYWORDS_FILE.read_text(encoding="utf-8"))


def flatten_kw(kw):
    """展开为 [(关键词小写, 权重), ...]，含 brands 与 track_projects。"""
    flat = []
    for t in kw.get("topics", []):
        w = float(t.get("weight", 1.0))
        for k in t.get("keywords", []):
            flat.append((k.lower(), w))
        for b in t.get("brands", []):
            flat.append((b.lower(), w))
    for p in kw.get("track_projects", []):
        flat.append((p.lower(), 1.0))
    return flat


# ---------- 时间解析 ----------
def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


# ---------- 采集：GitHub ----------
def github_search(query, since_iso):
    url = "https://api.github.com/search/repositories"
    params = {"q": f"{query} created:>{since_iso}",
              "sort": "stars", "order": "desc", "per_page": 10}
    try:
        r = requests.get(url, params=params, headers=GH_HEADERS, timeout=20)
        if r.status_code == 403:
            log("GitHub 限额/限流，跳过该查询")
            return []
        r.raise_for_status()
        return r.json().get("items", [])
    except Exception as e:
        log("GitHub 采集失败:", query, e)
        return []


def collect_github(kw, since_iso):
    items, seen_repo = [], set()
    for (k, w) in flatten_kw(kw):
        # GitHub 对纯中文仓库搜索命中低，仍保留以覆盖中文项目
        for it in github_search(k, since_iso):
            rid = it["html_url"]
            if rid in seen_repo:
                continue
            seen_repo.add(rid)
            items.append({
                "source": "GitHub",
                "title": it["full_name"],
                "url": rid,
                "desc": it.get("description") or "",
                "score_meta": it.get("stargazers_count", 0),
                "created_at": it.get("created_at"),
                "updated_at": it.get("pushed_at") or it.get("updated_at"),
                "kw_hit": k, "kw_weight": w,
            })
    return items


# ---------- 采集：Hacker News (Algolia, 免费无需 key) ----------
def collect_hn(kw, since_ts):
    items, seen_id = [], set()
    for (k, w) in flatten_kw(kw):
        url = "https://hn.algolia.com/api/v1/search_by_date"
        params = {"query": k, "tags": "story",
                  "numericFilters": f"created_at_i>{since_ts}", "hitsPerPage": 20}
        try:
            r = requests.get(url, params=params, timeout=20)
            r.raise_for_status()
            for h in r.json().get("hits", []):
                hid = h.get("objectID")
                if not hid or hid in seen_id:
                    continue
                seen_id.add(hid)
                items.append({
                    "source": "HackerNews",
                    "title": h.get("title") or h.get("story_title") or "",
                    "url": h.get("url") or f"https://news.ycombinator.com/item?id={hid}",
                    "desc": "",
                    "score_meta": h.get("points", 0) or 0,
                    "created_at": h.get("created_at"),
                    "updated_at": h.get("created_at"),
                    "kw_hit": k, "kw_weight": w,
                })
        except Exception as e:
            log("HN 采集失败:", k, e)
    return items


# ---------- 采集：RSS（feedparser，免费无需 key） ----------
def collect_rss(kw, since_ts):
    try:
        import feedparser
    except ImportError:
        log("缺少 feedparser，跳过 RSS 采集（pip install feedparser）")
        return []
    items, seen_url = [], set()
    for feed in kw.get("rss_feeds", []):
        src = feed.get("name", "RSS")
        w = float(feed.get("weight", 1.0))
        kws = [k.lower() for k in feed.get("keywords", [])]
        try:
            d = feedparser.parse(feed["url"])
        except Exception as e:
            log("RSS 解析失败:", src, e)
            continue
        for e in d.entries:
            url = e.get("link") or ""
            if not url or url in seen_url:
                continue
            title = e.get("title", "")
            summary = e.get("summary", "") or e.get("description", "")
            # 关键词命中（标题 + 摘要，按源语言原生匹配）
            hit = ""
            blob = (title + " " + summary).lower()
            for k in kws:
                if k in blob:
                    hit = k
                    break
            if not hit:
                continue
            seen_url.add(url)
            pub = e.get("published") or e.get("updated") or ""
            pub_iso = _rss_to_iso(pub)
            pub_ts = parse_ts(pub_iso)
            if pub_ts and pub_ts < since_ts:
                continue
            items.append({
                "source": f"RSS·{src}",
                "title": title,
                "url": url,
                "desc": _strip_html(summary)[:300],
                "score_meta": 0,                 # RSS 无天然热度，靠权重+新鲜度
                "created_at": _rss_to_iso(pub),
                "updated_at": _rss_to_iso(pub),
                "kw_hit": hit, "kw_weight": w,
            })
    return items


def _strip_html(s):
    import re
    return re.sub(r"<[^>]+>", "", s or "").strip()


def _rss_to_iso(s):
    if not s:
        return None
    try:
        import email.utils as eut
        dt = eut.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.isoformat()
    except Exception:
        return None


# ---------- 采集：Reddit（公开 .json 搜索，免费无需 key） ----------
def collect_reddit(kw, since_ts):
    items, seen_id = [], set()
    for sub in kw.get("reddit_subreddits", []):
        sname = sub.get("name", "reddit")
        w = float(sub.get("weight", 1.0))
        kws = [k.lower() for k in sub.get("keywords", [])]
        subreddit = sname.split("/")[-1]
        for k in kws:
            url = f"https://www.reddit.com/r/{subreddit}/search.json"
            params = {"q": k, "restrict_sr": "1", "sort": "new",
                      "t": "week", "limit": 15}
            headers = {"User-Agent": "feishu-digest/1.0 (daily industry digest)"}
            try:
                r = requests.get(url, params=params, headers=headers, timeout=20)
                if r.status_code == 429:
                    log("Reddit 限流，跳过", sname)
                    break
                r.raise_for_status()
                data = r.json().get("data", {}).get("children", [])
            except Exception as e:
                log("Reddit 采集失败:", sname, k, e)
                continue
            for c in data:
                d = c.get("data", {})
                rid = d.get("id")
                if not rid or rid in seen_id:
                    continue
                created = d.get("created_utc", 0)
                if created and created < since_ts:
                    continue
                seen_id.add(rid)
                items.append({
                    "source": f"Reddit·{sname}",
                    "title": d.get("title", ""),
                    "url": f"https://www.reddit.com{d.get('permalink', '')}",
                    "desc": (d.get("selftext", "") or "")[:300],
                    "score_meta": d.get("score", 0) or d.get("ups", 0) or 0,
                    "created_at": datetime.datetime.fromtimestamp(
                        created, datetime.timezone.utc).isoformat() if created else None,
                    "updated_at": None,
                    "kw_hit": k, "kw_weight": w,
                })
    return items


# ---------- 采集：arXiv（官方 API，免费无需 key） ----------
def collect_arxiv(kw, since_iso):
    items, seen_id = [], set()
    base = "http://export.arxiv.org/api/query"
    for cat in kw.get("arxiv_categories", []):
        cname = cat.get("category", "cs.CG")
        w = float(cat.get("weight", 0.9))
        kws = [k.lower() for k in cat.get("keywords", [])]
        # arXiv 不支持按时间过滤，抓取近期列表后在本地按关键词+时间筛
        params = {"search_query": f"cat:{cname}",
                  "sortBy": "submittedDate", "sortOrder": "descending",
                  "max_results": 50}
        try:
            r = requests.get(base, params=params, timeout=25)
            r.raise_for_status()
            import feedparser
            d = feedparser.parse(r.text)
        except Exception as e:
            log("arXiv 采集失败:", cname, e)
            continue
        for e in d.entries:
            url = e.get("link") or ""
            aid = e.get("id", "")
            if not url or aid in seen_id:
                continue
            title = e.get("title", "").replace("\n", " ").strip()
            summary = e.get("summary", "").replace("\n", " ").strip()
            published = e.get("published", "")
            # 时间过滤
            pts = None
            try:
                import email.utils as eut
                pts = eut.parsedate_to_datetime(published).timestamp()
            except Exception:
                pass
            if pts and pts < parse_ts(since_iso):
                continue
            # 关键词命中（标题 + 摘要）
            hit = ""
            blob = (title + " " + summary).lower()
            for k in kws:
                if k in blob:
                    hit = k
                    break
            if not hit:
                continue
            seen_id.add(aid)
            items.append({
                "source": f"arXiv·{cname}",
                "title": title,
                "url": url,
                "desc": summary[:300],
                "score_meta": 0,
                "created_at": _rss_to_iso(published),
                "updated_at": _rss_to_iso(published),
                "kw_hit": hit, "kw_weight": w,
            })
    return items


# ---------- 评分（相关 / 最新 / 权威 / 热度） ----------
# 来源权威性（0~1）：用于「权威性」排序维度，越权威越高
SOURCE_AUTHORITY = {
    "arXiv": 1.0,        # 学术论文/预印本，研究侧最权威
    "GitHub": 0.9,       # 开源代码，社区 star 背书
    "RSS": 0.85,         # 科技/行业媒体（36氪、CarNewsChina、Engineering.com…）
    "HackerNews": 0.75,  # 技术社区讨论
    "Reddit": 0.6,       # 论坛，权威性最低
}

def source_authority(source):
    for k, v in SOURCE_AUTHORITY.items():
        if source.startswith(k):
            return v
    return 0.7

def relevance_score(it, flat_kw):
    """相关性 = 关键词权重 × (1 + 0.25×额外命中数)，命中越多越相关。"""
    blob = (it.get("title", "") + " " + it.get("desc", "")).lower()
    hits = sum(1 for (k, _w) in flat_kw if k and k in blob)
    w = float(it.get("kw_weight", 1.0))
    return w if hits <= 0 else w * (1.0 + 0.25 * (hits - 1))

def normalize_url(u):
    """去重键：去 query/tracking 参数、去尾斜杠、小写 host，避免同源不同参数算两条。"""
    if not u:
        return u
    p = urlsplit(u)
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", ""))

def score_item(it, now_ts, flat_kw):
    rel = relevance_score(it, flat_kw)                # 相关
    ct = parse_ts(it.get("created_at")) or now_ts
    age_days = max(0.0, (now_ts - ct) / 86400.0)
    fresh = max(0.0, 1.0 - age_days / 7.0)            # 最新：7 天内线性衰减
    auth = source_authority(it.get("source", ""))      # 权威
    heat = math.log1p(it.get("score_meta", 0)) * 0.6   # 热度（stars/points 对数）
    return rel * 3.0 + fresh * 2.5 + auth * 2.0 + heat


# ---------- 摘要（可选 LLM） ----------
def llm_summary(title, desc):
    if not LLM_API_KEY:
        return ""
    prompt = (
        "你是一名资深行业分析师。请将以下资讯用简体中文精炼总结，"
        "不论原文是何种语言都统一翻译成中文。\n"
        "严格按以下三点各写一句（每句不超过 35 字），用换行分隔，"
        "不要标题、不要序号、不要解释、除换行外不要其他符号：\n"
        "是什么：用一句话说清这条资讯的主体/对象是什么。\n"
        "能做什么：它带来什么能力或实际价值。\n"
        "怎么做到：核心技术/方法/实现路径是什么。\n"
        f"标题：{title}\n描述：{desc}"
    )
    try:
        r = requests.post(
            f"{LLM_BASE_URL}/chat/completions",
            headers={"Authorization": f"Bearer {LLM_API_KEY}",
                     "Content-Type": "application/json"},
            json={"model": LLM_MODEL,
                  "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.3, "max_tokens": 240},
            timeout=30,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        log("LLM 摘要失败:", e)
        return ""


# ---------- 去重 ----------
def load_seen():
    if SEEN_FILE.exists():
        try:
            return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
        except Exception:
            return set()
    return set()


def save_seen(seen):
    SEEN_FILE.write_text(json.dumps(sorted(seen), ensure_ascii=False, indent=2),
                         encoding="utf-8")


# ---------- 飞书签名校验（防 URL 泄露后被滥用） ----------
def gen_feishu_sign(secret, timestamp):
    """飞书自定义机器人「签名校验」算法：HMAC-SHA256(Base64)。"""
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(secret.encode("utf-8"),
                         string_to_sign.encode("utf-8"),
                         digestmod=hashlib.sha256).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


# ---------- 飞书卡片 ----------
def build_card(items):
    elements = []
    for it in items:
        md = f"**[{it['title']}]({it['url']})**\n> 来源：{it['source']} · 命中「{it['kw_hit']}」"
        summary = it.get("summary")
        if summary:
            for line in summary.split("\n"):
                line = line.strip()
                if line:
                    md += f"\n> {line}"
        else:
            d = _strip_html(it.get("desc", ""))[:140]
            if d:
                md += f"\n> {d}"
        elements.append({"tag": "markdown", "content": md})
        elements.append({"tag": "hr"})
    if not elements:
        elements = [{"tag": "markdown", "content": "今日无高相关资讯"}]
    return {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text",
                          "content": f"📡 行业资讯每日摘报 · {datetime.date.today().isoformat()}"},
                "template": "blue",
            },
            "elements": elements,
        },
    }


def push_feishu(card):
    if not FEISHU_WEBHOOK:
        log("未配置 FEISHU_WEBHOOK，以打印模式运行（不推送）")
        print(json.dumps(card, ensure_ascii=False, indent=2))
        return False
    # 组装最终 payload；若配置了签名密钥则附加 timestamp + sign
    payload = dict(card)
    if FEISHU_SECRET:
        ts = str(int(time.time()))
        payload["timestamp"] = ts
        payload["sign"] = gen_feishu_sign(FEISHU_SECRET, ts)
    try:
        r = requests.post(FEISHU_WEBHOOK, json=payload, timeout=20)
        r.raise_for_status()
        data = r.json()
        if data.get("code", 0) != 0:
            log("飞书返回错误:", data)
            return False
        log("飞书推送成功")
        return True
    except Exception as e:
        log("飞书推送失败:", e)
        return False


# ---------- 主流程 ----------
def main():
    if not FEISHU_WEBHOOK:
        log("警告：FEISHU_WEBHOOK 未设置，将以打印模式运行")

    now = datetime.datetime.now(datetime.timezone.utc)
    now_ts = now.timestamp()
    since_dt = now - datetime.timedelta(days=LOOKBACK_DAYS)
    since_iso = since_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    since_ts = int(since_dt.timestamp())

    kw = load_keywords()
    flat_kw = flatten_kw(kw)
    log("开始采集，回看 %d 天" % LOOKBACK_DAYS)

    items = []
    items += collect_github(kw, since_iso)
    items += collect_hn(kw, since_ts)
    items += collect_rss(kw, since_ts)
    items += collect_reddit(kw, since_ts)
    items += collect_arxiv(kw, since_iso)
    for it in items:
        it["url_norm"] = normalize_url(it["url"])
    log("原始采集 %d 条" % len(items))

    seen = load_seen()
    items = [it for it in items if it["url_norm"] not in seen]
    log("去重后 %d 条" % len(items))

    for it in items:
        it["_score"] = score_item(it, now_ts, flat_kw)
    items.sort(key=lambda x: x["_score"], reverse=True)
    top = items[:TOP_N]
    log("取 Top %d（按 相关/最新/权威 排序）" % TOP_N)

    for it in top:
        it["summary"] = llm_summary(it["title"], it.get("desc", "")) if LLM_API_KEY else ""

    if not top:
        log("无新条目，今日不推送")
        return

    card = build_card(top)
    ok = push_feishu(card)
    if ok:
        # 仅推送成功才标记为已推荐，避免推送失败当天丢条、次日可重试
        for it in top:
            seen.add(it["url_norm"])
        save_seen(seen)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
