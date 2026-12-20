from fastapi.testclient import TestClient

from src.api.main import app

CASES = [
    "张三，5年 Python 后端经验，熟悉 FastAPI、Docker。",
    "李四，应届生，会 Java 和 MySQL。",
    "王五 | 8年 | Python, Go, K8s | 北京",
    "赵六，三年半前端，React/Vue，也写一点 Node。",
    "这是一段完全没有个人信息的文本，用来测试模型会不会胡编。",
]

with TestClient(app) as c:
    ok = 0
    for i, text in enumerate(CASES, 1):
        r = c.post("/extract", json={"text": text})
        print(i, r.status_code, r.json())
        ok += r.status_code == 200
    print(f"成功 {ok}/5")