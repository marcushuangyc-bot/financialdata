from openpyxl.worksheet.print_settings import PRINT_AREA_RE
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
from openrouter import OpenRouter
import os
from openai import OpenAI
from typing import List, Tuple, Optional
import requests
import logging
from requests.auth import HTTPBasicAuth

WP_URL = "https://chinamarketsnow.com/wp-json/wp/v2/posts"  # e.g. https://yourdomain.com/wp-json/wp/v2/posts


WP_USER = "writedatauser"
WP_APP_PASSWORD = "sVec PTjy FsGY Tk7E uwMs 5ISh"
DEFAULT_CATEGORY_ID = "2"

REQUEST_TIMEOUT = 15
LOG_FILE = "crawler.log"

openrouter = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key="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",
)


def fetch_article_html(url):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, timeout=60000)
        page.wait_for_timeout(3000)  # 等 3 秒，让 JS 渲染完成
        html = page.content()
        browser.close()
    return html

def parse_article(html):
    soup = BeautifulSoup(html, "html.parser")
    # 2. 获取摘要
    summary = soup.find('pre', class_='detail-brief').text.strip()
    #print("摘要:", summary)
    #print("--------------------------")
    title = soup.find("title").text.strip()
    #print("标题:", title)
    #print("--------------------------")
    # 3. 获取正文
    content_div = soup.find('div', class_='detail-content')
    paragraphs = content_div.find_all('p')
    content = '\n'.join(p.text.strip() for p in paragraphs)
    #print("正文:", content)


    if not title or not content:
        return None, None
    return title, "\n".join([p.get_text(strip=True) for p in content_div.find_all("p")])

def rewrite_to_english(title, content):
    prompt = f"""
Rewrite the following Chinese financial news into fluent, professional English suitable for global investors.  
Keep key facts, data, and context intact. Make it SEO-friendly.  
Return output in HTML with paragraphs.  
Original Title: {title}  
Original Content:
{content}
"""
    #model = "deepseek - r1t2 - chimera: free"
    #model = "google/gemini-2.5-flash",
    resp = openrouter.chat.completions.create(
        model="tngtech/deepseek-r1t2-chimera:free",
        messages=[{"role":"user","content":prompt}],
        temperature=0.7,
        n=1,
        max_tokens=3000
    )
    print("original title is:",title)
    print("original content is:", content)
    print("translate is:",resp)
    print("Reply is:", resp.choices[0].message.content)
    print("Finish reason:", resp.choices[0].finish_reason)
    print("Total tokens:", resp.usage.total_tokens)
    #print("translate11 is:", resp.choices[0].message.content)
    return resp.choices[0].message.content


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
        print("start to write to website")
        print("user", WP_USER)
        print("password", WP_APP_PASSWORD)
        print("URL", WP_URL)
        resp = requests.post(WP_URL, auth=HTTPBasicAuth(WP_USER, WP_APP_PASSWORD), json=data, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        print("finish writing to website",resp.json)
        return resp.json()
    except Exception as e:
        print("Failed to publish to WordPress: %s", e)
        return None



if __name__ == "__main__":
    url = "https://www.cls.cn/detail/2224222"  # 示例文章 URL
    #https://www.cls.cn/detail/2216806/2222324/2216806
    #https://www.cls.cn/detail/2223769
    #https://www.cls.cn/detail/2224222

    html = fetch_article_html(url)
    title, content = parse_article(html)
    if title:
        print("success")
        #print("Content:", content[:500])
        #print("title is:",title)
        #print("content is:", content[:50])
        en_content = rewrite_to_english(title, content)
        wp_res = publish_to_wordpress(title, en_content, categories=[DEFAULT_CATEGORY_ID])
    else:
        print("Parse failed")
