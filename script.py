#!/usr/bin/env python3
# coding: utf-8
"""
crawler.py
功能：
1) 从 cls.cn (财联社) 抓取最新文章 id 列表
2) 通过 nodeapi 拉取文章 detail（JSON），获取 title + html content
3) Deep rewrite 成英文（调用 OpenAI）
4) 发布到 WordPress（REST API）
5) 使用 sqlite 去重记录已经发布的文章 id
6) 可定时运行 (cron)
"""

import os
import time
import json
import sqlite3
import logging
from typing import List, Tuple, Optional

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
import openai
from requests.auth import HTTPBasicAuth
from tqdm import tqdm

# ---- load config -----------------------------------------------------------
load_dotenv()

WP_URL = os.getenv("WP_URL")  # e.g. https://yourdomain.com/wp-json/wp/v2/posts
WP_USER = os.getenv("WP_USER")
WP_APP_PASSWORD = os.getenv("WP_APP_PASSWORD")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
SITE_BASE = os.getenv("SITE_BASE_URL", "")
DEFAULT_CATEGORY_ID = int(os.getenv("DEFAULT_CATEGORY_ID", "4"))
USER_AGENT = os.getenv("USER_AGENT", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
MAX_POSTS_PER_RUN = int(os.getenv("MAX_POSTS_PER_RUN", "15"))

if not (WP_URL and WP_USER and WP_APP_PASSWORD and OPENAI_API_KEY):
    raise SystemExit("Please configure WP_URL, WP_USER, WP_APP_PASSWORD, OPENAI_API_KEY in .env")

openai.api_key = OPENAI_API_KEY

HEADERS = {"User-Agent": USER_AGENT}
REQUEST_TIMEOUT = 15
LOG_FILE = "crawler.log"

# ---- logging ---------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ---- sqlite for dedupe -----------------------------------------------------
DB = "db.sqlite"

def init_db():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS processed (
        source TEXT,
        article_id TEXT,
        title TEXT,
        published_at TEXT,
        wp_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(source, article_id)
    )
    """)
    conn.commit()
    conn.close()

def is_processed(source: str, article_id: str) -> bool:
    conn = sqlite3.connect(DB)
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM processed WHERE source=? AND article_id=?", (source, article_id))
    r = cur.fetchone()
    conn.close()
    return bool(r)

def mark_processed(source: str, article_id: str, title: str, published_at: str, wp_id: Optional[int]):
    conn = sqlite3.connect(DB)
    cur = conn.cursor()
    cur.execute(
        "INSERT OR REPLACE INTO processed(source, article_id, title, published_at, wp_id) VALUES(?,?,?,?,?)",
        (source, article_id, title, published_at, wp_id)
    )
    conn.commit()
    conn.close()

# ---- Utility: requests with retries ----------------------------------------
def http_get(url, headers=None, params=None, max_retries=3, timeout=REQUEST_TIMEOUT):
    headers = headers or HEADERS
    last_exc = None
    for attempt in range(max_retries):
        try:
            r = requests.get(url, headers=headers, params=params, timeout=timeout)
            r.raise_for_status()
            return r
        except Exception as e:
            last_exc = e
            logger.warning(f"GET {url} failed (attempt {attempt+1}/{max_retries}): {e}")
            time.sleep(1 + attempt * 1.5)
    logger.error(f"GET {url} failed after {max_retries} attempts: {last_exc}")
    return None

# ---- Source: cls.cn (财联社) ------------------------------------------------
# 获取最新 id 列表（nodeapi）
def get_latest_ids_cls(page=0) -> List[str]:
    """
    返回最新文章 id 列表（字符串形式）
    """
    url = f"https://www.cls.cn/nodeapi/news/lists?page={page}&refresh=1"
    r = http_get(url)
    if not r:
        return []
    try:
        data = r.json()
        # nodeapi 返回结构可能含 roll_data / data 字段 - 以实际为准
        items = data.get("data", {}).get("roll_data") or data.get("data", {}).get("list") or []
        ids = []
        for it in items:
            _id = it.get("id") or it.get("news_id") or it.get("nid")
            if _id:
                ids.append(str(_id))
        return ids
    except Exception as e:
        logger.exception("Failed parse cls.cn list JSON: %s", e)
        return []

def fetch_article_cls(article_id: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    通过 nodeapi 获取文章 detail
    返回 (title, html_content, ctime)
    """
    url = f"https://www.cls.cn/nodeapi/news/detail?id={article_id}"
    r = http_get(url)
    if not r:
        return None, None, None
    try:
        j = r.json()
        if j.get("code") != 0:
            logger.warning("cls detail api returned code != 0 for id=%s: %s", article_id, j)
            return None, None, None
        data = j.get("data", {})
        title = data.get("title") or ""
        html = data.get("content") or ""
        ctime = data.get("ctime") or data.get("publish_time") or ""
        # html might contain relative img src - consider fixing if needed
        return title, html, ctime
    except Exception as e:
        logger.exception("Failed parse cls detail JSON: %s", e)
        return None, None, None

# ---- Deep Rewrite: OpenAI wrapper ------------------------------------------
def deep_rewrite_openai_cn_to_en(title_cn: str, html_cn: str, max_tokens=1200) -> str:
    """
    使用 OpenAI 将中文文章 deep rewrite 成英文（HTML 段落）
    返回 HTML 内容字符串
    """
    # 尽量只传要点以节省 tokens —— 这里先做简单处理：提取文本
    soup = BeautifulSoup(html_cn, "html.parser")
    text = soup.get_text("\n", strip=True)
    # 封装 prompt
    prompt = f"""
You are a professional financial journalist and editor for an English-language market newswire.
Task: Deep-rewrite the following CHINESE financial news article into a concise, fluent, and original ENGLISH news piece for global investors.
Requirements:
- Preserve all key facts, numbers, company names and timings.
- Make the style concise like a market news brief (80-220 words for short flash, 250-600 words for longer article).
- Output HTML content in <p>...</p> paragraphs only (no markdown, no extra commentary).
- Add 1 short "Market impact" sentence at the end linking the story to investor implications (if applicable).
- Keep originality high; avoid direct translation; ensure it reads naturally for western readers.
- Use American English.

Chinese Title:
{title_cn}

Chinese Content (extracted plain text):
{text}

Please produce ONLY the HTML body content (no title).
"""
    try:
        resp = openai.ChatCompletion.create(
            model="gpt-4",
            messages=[{"role":"user","content":prompt}],
            temperature=0.3,
            max_tokens=max_tokens
        )
        out = resp["choices"][0]["message"]["content"].strip()
        # Basic sanitize: ensure it contains <p>
        if not out.startswith("<p"):
            out = "<p>" + out + "</p>"
        return out
    except Exception as e:
        logger.exception("OpenAI rewrite failed: %s", e)
        return "<p>Content rewrite failed.</p>"

# ---- WordPress publish ----------------------------------------------------
def publish_to_wordpress(title: str, html_content: str, categories: List[int] = None, tags: List[str] = None):
    data = {
        "title": title,
        "content": html_content,
        "status": "publish",
        "categories": categories or [DEFAULT_CATEGORY_ID]
    }
    if tags:
        # WP expects tag ids; using simple approach: omit tags or implement create-tag endpoint
        data["tags"] = []
    try:
        resp = requests.post(WP_URL, auth=HTTPBasicAuth(WP_USER, WP_APP_PASSWORD), json=data, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        logger.exception("Failed to publish to WordPress: %s", e)
        return None

# ---- main orchestrator ----------------------------------------------------
def run_once(max_posts=MAX_POSTS_PER_RUN):
    source = "cls.cn"
    logger.info("Starting crawl for %s", source)
    init_db()
    posted = 0

    # 先抓第一页 id 列表（可扩展抓多页）
    ids = get_latest_ids_cls(page=0)
    if not ids:
        logger.warning("No ids fetched from cls.cn")
        return

    # 按时间或顺序处理
    for article_id in ids:
        if posted >= max_posts:
            break
        try:
            if is_processed(source, article_id):
                logger.info("Already processed %s:%s", source, article_id)
                continue

            # 拉取详情
            title_cn, html_cn, ctime = fetch_article_cls(article_id)
            if not title_cn or not html_cn:
                logger.warning("Empty content for id %s", article_id)
                mark_processed(source, article_id, "NO_CONTENT", "")
                continue

            logger.info("Rewriting article id=%s title=%s", article_id, title_cn[:60])
            # rewrite
            html_en = deep_rewrite_openai_cn_to_en(title_cn, html_cn)
            # optionally generate SEO title / slug here (we'll reuse title_cn translated as WP title)
            # publish
            logger.info("Publishing to WordPress...")
            wp_res = publish_to_wordpress(title_cn, html_en, categories=[DEFAULT_CATEGORY_ID])
            if wp_res and isinstance(wp_res, dict):
                wp_id = wp_res.get("id")
                logger.info("Published article as WP id=%s", wp_id)
                mark_processed(source, article_id, title_cn, ctime or "", wp_id)
                posted += 1
            else:
                logger.error("Publish failed for article %s", article_id)
                # Do not mark processed to allow retry next run
            time.sleep(1.2)  # 避免过快
        except Exception as e:
            logger.exception("Processing failed for id %s: %s", article_id, e)
            time.sleep(2)

    logger.info("Run finished, posted %d articles.", posted)


if __name__ == "__main__":
    init_db()
    run_once()
