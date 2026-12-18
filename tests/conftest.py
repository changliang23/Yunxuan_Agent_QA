"""pytest 配置：强制测试用独立 DB，不污染开发数据。

必须在 import app 之前设置 DATABASE_URL 环境变量。
"""
import os

os.environ["DATABASE_URL"] = "sqlite:///./data/test_qa.db"
