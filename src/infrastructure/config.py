import os

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
os.environ["LITELLM_MODE"] = "DEV"
os.environ["LITELLM_TELEMETRY"] = "False"
import json
from pathlib import Path

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.domain.enums import LLMProvider


class ModelPricing(BaseModel):
    prompt_cost_per_1k: float = Field(ge=0.0)
    completion_cost_per_1k: float = Field(ge=0.0)


class ProviderConfig(BaseModel):
    default_model: str = Field(min_length=1)
    fallback_model: str | None = None
    available_models: list[str] = Field(default_factory=list)
    pricing: dict[str, ModelPricing] = Field(default_factory=dict)


class TokenLimitsConfig(BaseModel):
    default_max_tokens: int = Field(default=16000, ge=1)
    spec_critic_max_tokens: int = Field(default=8192, ge=1)
    gemini3_min_output_tokens: int = Field(default=65536, ge=1)
    gemini3_reasoning_effort: str = Field(default="low")
    project_max_tokens: int = Field(default=1_000_000_000, ge=1)
    request_timeout_seconds: float = Field(default=120.0, ge=10.0)


class AgentModelAssignment(BaseModel):
    provider: LLMProvider
    model: str
    fallback_provider: LLMProvider | None = None
    fallback_model: str | None = None
    max_tokens: int | None = Field(default=None, ge=1)


class LLMConfigFile(BaseModel):
    version: str = "1.0.0"
    providers: dict[LLMProvider, ProviderConfig]
    token_limits: TokenLimitsConfig = Field(default_factory=TokenLimitsConfig)
    agent_assignments: dict[str, AgentModelAssignment] = Field(default_factory=dict)

    def get_agent_max_tokens(self, agent_key: str | None) -> int:
        if agent_key:
            assignment = self.agent_assignments.get(agent_key)
            if assignment and assignment.max_tokens is not None:
                return assignment.max_tokens
        return self.token_limits.default_max_tokens


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = "sqlite:///./data/aaise.db"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_RECYCLE: int = 1800

    GEMINI_API_KEY: SecretStr | None = None
    GROQ_API_KEY: SecretStr | None = None
    OPENROUTER_API_KEY: SecretStr | None = None
    ANTHROPIC_API_KEY: SecretStr | None = None
    AWS_BEARER_TOKEN_BEDROCK: SecretStr | None = None
    AWS_REGION_NAME: str = "ap-southeast-5"
    OPENAI_API_KEY: SecretStr | None = None
    DEEPSEEK_API_KEY: SecretStr | None = None
    CUSTOM_LLM_API_KEY: SecretStr | None = None
    CUSTOM_LLM_API_BASE: str | None = None
    OLLAMA_BASE_URL: str = "http://localhost:11434"

    LLM_CONFIG_PATH: str = "config/llm_config.json"

    AAISE_EXECUTION_MODE: str = "local"
    AAISE_SANDBOX_ALLOWED_REGISTRIES: list[str] = [
        "mcr.microsoft.com",
        "docker.io/library",
    ]
    AAISE_SANDBOX_IMAGE_DOTNET: str = (
        "mcr.microsoft.com/dotnet/sdk@sha256:1b955f179b02df4f0eb5fadedaa898cbe44d620a64aab52eec72c8e91d1355b5"
    )
    AAISE_SANDBOX_IMAGE_PYTHON: str = (
        "docker.io/library/python@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf"
    )
    AAISE_SANDBOX_IMAGE_NODE: str = (
        "docker.io/library/node@sha256:fb4cd12c85ee03686f6af5362a0b0d56d50c58a04632e6c0fb8363f609372293"
    )
    AAISE_SANDBOX_CPUS: str = "1.0"
    AAISE_SANDBOX_MEMORY: str = "1g"
    AAISE_SANDBOX_PIDS_LIMIT: int = 256
    AAISE_SANDBOX_MAX_WORKSPACE_MB: int = 512
    AAISE_SANDBOX_TMPFS_SIZE_MB: int = 256
    AAISE_SANDBOX_CACHE_TMPFS_SIZE_MB: int = 512
    AAISE_SANDBOX_USER: str = "10001:10001"
    AAISE_SANDBOX_RESTORE_NETWORK: str = "bridge"

    AAISE_INJECTION_JUDGE_ENABLED: bool = False
    AAISE_INJECTION_JUDGE_TIMEOUT_SECONDS: float = 20.0
    AAISE_INJECTION_JUDGE_MAX_TOKENS: int = 256
    AAISE_INJECTION_JUDGE_MIN_CONFIDENCE: float = 0.75

    AAISE_APPROVAL_SPEC_TIMEOUT_HOURS: float = 24.0
    AAISE_APPROVAL_DEFAULT_TIMEOUT_HOURS: float = 4.0
    AAISE_APPROVAL_WARNING_RATIO: float = 0.75

    AAISE_LLM_RATE_LIMIT_RPM: int = 60
    AAISE_LLM_RATE_LIMIT_MAX_WAIT_SECONDS: float = 5.0
    AAISE_LLM_CB_FAILURE_THRESHOLD: int = 3
    AAISE_LLM_CB_WINDOW_SECONDS: float = 60.0
    AAISE_LLM_CB_RECOVERY_SECONDS: float = 300.0
    AAISE_MAX_GLOBAL_TOKENS: int = 0
    AAISE_BUDGET_APPROVAL_GRANT_TOKENS: int = 500_000

    AAISE_ENV: str = "development"
    AAISE_AUTH_ENABLED: bool = True
    AAISE_JWT_SECRET: SecretStr | None = None
    AAISE_JWT_EXPIRE_MINUTES: int = 60
    AAISE_JWT_MAX_TTL_SECONDS: int = 86400
    AAISE_JWT_ISSUER: str = "aaise-platform"
    AAISE_JWT_AUDIENCE: str = "aaise-api"
    AAISE_BOOTSTRAP_SECRET: SecretStr | None = None
    AAISE_SSE_TICKET_TTL_SECONDS: int = 60

    API_TITLE: str = "AAISE Platform API"
    API_VERSION: str = "0.1.0"
    DEBUG: bool = False
    CORS_ALLOWED_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
    ]

    _llm_config: LLMConfigFile | None = None

    def get_secret(self, field_name: str) -> str | None:
        val = getattr(self, field_name, None)
        if val is None:
            return None
        if isinstance(val, SecretStr):
            return val.get_secret_value()
        return str(val)

    def iter_secret_values(self) -> list[str]:
        secret_fields = (
            "GEMINI_API_KEY",
            "GROQ_API_KEY",
            "OPENROUTER_API_KEY",
            "ANTHROPIC_API_KEY",
            "AWS_BEARER_TOKEN_BEDROCK",
            "OPENAI_API_KEY",
            "DEEPSEEK_API_KEY",
            "CUSTOM_LLM_API_KEY",
            "AAISE_JWT_SECRET",
            "AAISE_BOOTSTRAP_SECRET",
        )
        out: list[str] = []
        for fname in secret_fields:
            v = self.get_secret(fname)
            if v and len(v) > 4:
                out.append(v)
        return out

    def ensure_data_dir(self) -> None:
        if self.DATABASE_URL.startswith("sqlite:///"):
            raw_path = self.DATABASE_URL.replace("sqlite:///", "")
            path = Path(raw_path)
            if not path.is_absolute():
                path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def llm_config(self) -> LLMConfigFile:
        if self._llm_config is None:
            self._llm_config = self.load_llm_config()
        return self._llm_config

    def load_llm_config(self) -> LLMConfigFile:
        path = Path(self.LLM_CONFIG_PATH)
        if not path.exists():
            raise FileNotFoundError(f"LLM configuration file not found at: {path.resolve()}")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return LLMConfigFile.model_validate(data)
        except Exception as e:
            raise ValueError(f"Invalid LLM configuration in {path}: {e}") from e


settings = Settings()
settings.ensure_data_dir()
