from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = "sqlite:///./data/agent_qa.db"
    api_prefix: str = "/api/v1"

    # ---- LLM Judge (LLM-as-a-Judge) ----
    # Defaults to the cloud model gateway (reuses LLM_BASE_URL/LLM_API_KEY/LLM_MODEL
    # env vars, zero-config for customers). Only switch to local ollama when
    # JUDGE_BASE_URL is explicitly set.
    judge_base_url: str = "http://localhost:11434/v1"
    judge_api_key: str = "ollama"
    judge_model: str = "changfu-qwen14-v8"
    judge_temperature: float = 0.0
    judge_max_tokens: int = 512
    judge_timeout_seconds: float = 30.0
    judge_enabled: bool = True  # when false, semantic_judge metric is auto-skipped and does not block CI

    # Cloud model gateway (same env vars as ai_engineering; SaaS customers do not
    # need to configure judge separately)
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    @property
    def effective_judge_base_url(self) -> str:
        """Use the cloud gateway when configured, otherwise fall back to local ollama."""
        return self.llm_base_url or self.judge_base_url

    @property
    def effective_judge_api_key(self) -> str:
        return self.llm_api_key or self.judge_api_key

    @property
    def effective_judge_model(self) -> str:
        return self.llm_model or self.judge_model

    # ---- Langfuse connector (P0-2) ----
    langfuse_host: str = "https://cloud.langfuse.com"
    # Tenant-level credentials are stored in the DB; only the default host lives here.

    # ---- Feishu bot (auto-push to group when gate fails) ----
    # Leave unset to disable; once configured, a card is auto-sent to the group
    # whenever gate/run go=false.
    feishu_webhook_url: str = ""
    feishu_enabled: bool = True

    # ---- WeCom bot (same as above; pick one or configure both) ----
    wecom_webhook_url: str = ""

    # ---- Slack incoming webhook (default for overseas, same as above) ----
    # https://api.slack.com/messaging/webhooks
    slack_webhook_url: str = ""


settings = Settings()
