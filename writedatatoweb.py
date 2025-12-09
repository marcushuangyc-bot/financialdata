import requests
from requests.auth import HTTPBasicAuth

url = "https://chinamarketsnow.com/wp-json/wp/v2/posts"

auth = HTTPBasicAuth("writedatauser", "sVec PTjy FsGY Tk7E uwMs 5ISh")

post = {
    "title": "测试标题",
    "content": "测试内容",
    "status": "publish"
}

r = requests.post(url, json=post, auth=auth)
print(r.status_code, r.text)