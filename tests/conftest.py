"""pytest configuration: force tests to use a separate DB so they do not pollute dev data.

The DATABASE_URL env var must be set before importing app.
"""
import os

os.environ["DATABASE_URL"] = "sqlite:///./data/test_qa.db"
