"""全局配置：唯一入口，所有参数来自 backend/.env。

禁止在业务代码里直接读 `os.environ`；新增开关一律加到 `Settings` 并写进
`.env.example`，否则交付后别人照着 README 启动会缺配置。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> parents[2] = backend/
BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """运行期配置。字段名与 .env 的 KEY 一一对应（大小写不敏感）。"""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- 应用 ----
    app_name: str = "peixun"
    debug: bool = False

    # ---- 数据库 ----
    database_url: str = "sqlite:///./peixun.db"
    db_echo: bool = False

    # ---- 模型接入（OpenAI 兼容）----
    llm_provider: str = "mock"  # openai / mock
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout: float = 120.0
    llm_max_tokens: int = 8192
    llm_temperature: float = 0.1
    llm_top_p: float = 0.9
    llm_thinking: str = "none"
    llm_use_json_schema: bool = False
    llm_log_payloads: bool = False
    llm_log_max_chars: int = 0
    llm_max_retries: int = 2
    llm_fixture_dir: str = "./tests/fixtures"
    llm_fixture_autosave: bool = False  # 录夹具时临时打开：真实调用结果顺手存盘

    # ---- 抽取参数 ----
    chunk_tokens: int = 6000
    chunk_overlap: int = 300
    fuzzy_threshold: float = 0.85
    auto_confirm_confidence: float = 0.8
    min_text_chars: int = 50
    max_text_chars: int = 100_000

    # ---- 结论守卫：证据里找不到"拍板"类表述时，把结论降级为待确认议题 ----
    decision_guard: bool = True

    # ---- 语音转写（T2）----
    # windows：系统自带中文识别器，离线可用；openai：兼容 /audio/transcriptions；mock：离线夹具
    asr_provider: str = "windows"
    asr_model: str = "whisper-1"
    # 云端 ASR 独立配置；留空时回退到 LLM_BASE_URL / LLM_API_KEY（旧行为，便于同网关同时支持 chat 与 audio）
    asr_base_url: str = ""
    asr_api_key: str = ""
    # Whisper 语言提示；留空自动检测。中文会议建议 zh，避免中英混杂时误判成英文
    asr_language: str = ""
    # ---- 阿里云百炼 DashScope 文件转写 ----
    # 与 OpenAI 兼容接口不同：先上传到百炼免费临时存储，再提交异步转写任务
    dashscope_api_key: str = ""
    dashscope_workspace_id: str = ""
    dashscope_base_url: str = ""  # 留空按 workspace_id 拼北京地域，或退回旧版 dashscope.aliyuncs.com
    dashscope_upload_url: str = ""  # 留空用 https://dashscope.aliyuncs.com/api/v1/uploads
    dashscope_asr_model: str = "qwen3-asr-flash-filetrans"
    dashscope_poll_interval: float = 3.0
    asr_audio_dir: str = "./data/audio"
    asr_max_bytes: int = 30 * 1024 * 1024
    asr_windows_script: str = "./scripts/asr_windows.ps1"
    asr_timeout: float = 180.0

    # ---- 项目组织（T2）----
    project_max_proposals: int = 40
    project_analysis_retries: int = 1

    # ---- 导出 ----
    export_dir: str = "./exports"
    export_ttl_hours: int = 24

    @property
    def resolved_database_url(self) -> str:
        """把 `sqlite:///./peixun.db` 解析成 backend 目录下的绝对路径。

        否则数据库落在「启动命令时所在的目录」，从 scripts/ 启动和从 backend/
        启动会得到两个不同的库，演示时最容易踩这个坑。
        """
        url = self.database_url
        prefix = "sqlite:///./"
        if url.startswith(prefix):
            rel = url[len(prefix) :]
            return "sqlite:///" + (BACKEND_DIR / rel).as_posix()
        return url

    @property
    def db_path(self) -> Path | None:
        """SQLite 文件路径；MySQL 返回 None。"""
        if self.database_url.startswith("sqlite"):
            rel = self.database_url.removeprefix("sqlite:///").removeprefix("./")
            if rel.startswith("./"):
                rel = rel[2:]
            return (BACKEND_DIR / rel).resolve()
        return None

    @property
    def export_path(self) -> Path:
        path = Path(self.export_dir)
        if not path.is_absolute():
            path = BACKEND_DIR / path
        return path.resolve()

    @property
    def fixture_path(self) -> Path:
        path = Path(self.llm_fixture_dir)
        return (path if path.is_absolute() else BACKEND_DIR / path).resolve()

    @property
    def audio_path(self) -> Path:
        path = Path(self.asr_audio_dir)
        return (path if path.is_absolute() else BACKEND_DIR / path).resolve()

    @property
    def dashscope_api_base(self) -> str:
        """北京地域优先用业务空间专属域名；老域名仍可用，便于本地先跑通。"""
        if self.dashscope_base_url:
            return self.dashscope_base_url.rstrip("/")
        if self.dashscope_workspace_id:
            return f"https://{self.dashscope_workspace_id}.cn-beijing.maas.aliyuncs.com/api/v1"
        return "https://dashscope.aliyuncs.com/api/v1"

    @property
    def dashscope_upload_endpoint(self) -> str:
        # 上传凭证是账号级接口，官方示例固定走 dashscope.aliyuncs.com；新加坡可单独覆盖
        if self.dashscope_upload_url:
            return self.dashscope_upload_url
        return "https://dashscope.aliyuncs.com/api/v1/uploads"

    @property
    def asr_script_path(self) -> Path:
        path = Path(self.asr_windows_script)
        return (path if path.is_absolute() else BACKEND_DIR / path).resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
