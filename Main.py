import requests
from bs4 import BeautifulSoup
import openai

import os
from requests.auth import HTTPBasicAuth
# from dotenv import load_dotenv
import time

#load_dotenv()

WP_URL = os.getenv("WP_URL")
WP_USER = os.getenv("WP_USER")
WP_APP_PASSWORD = os.getenv("WP_APP_PASSWORD")
openai.api_key = os.getenv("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")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
}

def get_article_links_from_homepage():
    url = "https://www.cls.cn/"
    print("execute start")
    print(url)
    r = requests.get(url, headers=HEADERS, timeout=10)
    soup = BeautifulSoup(r.text, "html.parser")
    links = []
    # 查找所有可能的新闻链接 - 依据 cls.cn 当前结构
    for a in soup.select('a[href^="/news/"], a[href^="/subject/"], a[href^="/article/"]'):
        href = a.get('href')
        if href:
            full = href if href.startswith("http") else ("https://www.cls.cn" + href)
            links.append(full)

    return list(set(links))

def fetch_article(url):
    r = requests.get(url, headers=HEADERS, timeout=10)
    soup = BeautifulSoup(r.text, "html.parser")
    # 注意：具体 class/id 根据页面结构调整
    title_tag = soup.find("h1")
    print(soup)
    content_div = soup.find("div", class_="article-body")
    print(content_div)
    if not title_tag or not content_div:
        return None, None
    title = title_tag.get_text(strip=True)
    paragraphs = [p.get_text(strip=True) for p in content_div.find_all("p")]
    content = "\n\n".join(paragraphs)
    print("test.json---------")
    print(title)
    return title, content

def rewrite_to_english(title, content):
    prompt = f"""
Rewrite the following Chinese financial news into fluent, professional English suitable for global investors.  
Keep key facts, data, and context intact. Make it SEO-friendly.  
Return output in HTML with paragraphs.  
Original Title: {title}  
Original Content:
{content}
"""
    resp = openai.ChatCompletion.create(
        model="gpt-4",
        messages=[{"role":"user","content":prompt}],
        temperature=0.7,
        max_tokens=1200
    )
    return resp.choices[0].message.content

def publish_to_wp(title, content, categories=None, tags=None):
    data = {
        "title": title,
        "content": content,
        "status": "publish",
    }
    if categories:
        data["categories"] = categories
    if tags:
        data["tags"] = tags
    resp = requests.post(WP_URL, auth=HTTPBasicAuth(WP_USER, WP_APP_PASSWORD), json=data)
    return resp

if __name__ == "__main__":
    links = get_article_links_from_homepage()
    for url in links[:2]:  # 示例只处理前 5 篇
        title, cn_content = fetch_article(url)
        print(url)
        if not title or not cn_content:
            continue
        #en_content = rewrite_to_english(title, cn_content)
        #res = publish_to_wp(title, en_content, categories=[YOUR_CATEGORY_ID])
        #print("Posted:", url, res.status_code)
        time.sleep(2)
