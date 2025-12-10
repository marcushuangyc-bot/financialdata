import pymysql

# MySQL 数据库连接配置
db_config = {
    "host": "207.148.127.78",
    "user": "haawjkxnuy",
    "password": "QbeufDdc59",
    "database": "haawjkxnuy",
    "charset": "utf8mb4"  # 支持中文和特殊字符
}

connection = None
cursor = None

# 示例爬取的数据
articles = [
    {"title": "文章1","url": "url1", "content": "<p>这是文章1内容</p>"},
    {"title": "文章2", "url": "url2","content": "<p>这是文章2内容</p>"},
]

try:
    # 连接数据库
    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()


    # 插入数据
    insert_sql = "INSERT INTO sf_article (source, url,content) VALUES (%s, %s,%s)"
    for article in articles:
        cursor.execute(insert_sql, (article["title"],article["url"], article["content"]))

    # 提交事务
    connection.commit()
    print("数据插入成功！")






except Exception as e:
    print("错误：", e)

finally:
    if cursor is not None:
        cursor.close()
    if connection is not None:
        connection.close()
