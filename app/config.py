from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = "sqlite:///./data/agent_qa.db"
    api_prefix: str = "/api/v1"

    # ---- LLM Judge (LLM-as-a-Judge) ----
    # 默认走云模型（复用 LLM_BASE_URL/LLM_API_KEY/LLM_MODEL env，客户零配置）。
    # 只有显式设 JUDGE_BASE_URL 才切本地 ollama。
    judge_base_url: str = "http://localhost:11434/v1"
    judge_api_key: str = "ollama"
    judge_model: str = "changfu-qwen14-v8"
    judge_temperature: float = 0.0
    judge_max_tokens: int = 512
    judge_timeout_seconds: float = 30.0
    judge_enabled: bool = True  # false 时 semantic_judge 指标自动跳过，不阻塞 CI

    # 云模型网关（与 ai_engineering 同一套 env，SaaS 客户无需额外配置 judge）
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    @property
    def effective_judge_base_url(self) -> str:
        """配了云网关就用云，否则回本地 ollama。"""
        return self.llm_base_url or self.judge_base_url

    @property
    def effective_judge_api_key(self) -> str:
        return self.llm_api_key or self.judge_api_key

    @property
    def effective_judge_model(self) -> str:
        return self.llm_model or self.judge_model

    # ---- Langfuse connector (P0-2) ----
    langfuse_host: str = "https://cloud.langfuse.com"
    # 租户级凭证存在 DB，这里只放默认 host

    # ---- 飞书机器人（门禁 fail 自动推群） ----
    # 不配则不推；配了之后 gate/run go=false 时自动发卡片到群
    feishu_webhook_url: str = ""
    feishu_enabled: bool = True

    # ---- 企业微信机器人（同上，二选一或都配） ----
    wecom_webhook_url: str = ""

    # ---- Slack incoming webhook（海外默认，同上） ----
    # https://api.slack.com/messaging/webhooks
    slack_webhook_url: str = ""


settings = Settings()
