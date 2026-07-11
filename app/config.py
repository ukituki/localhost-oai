from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8010
    api_url: str = "http://127.0.0.1:8010"

    ollama_url: str = "http://localhost:11434"
    vision_model: str = "qwen3-vl:2b-instruct"

    camera: str = "0"
    video_size: str = "640x480"
    captures_dir: Path = ROOT_DIR / "captures"

    target_object: str = "drink"
    poll_interval: float = 3.0
    cooldown_seconds: float = 30.0
    low_stock_threshold: int = 2
    reorder_store_url: str = "https://glovoapp.com/pl/en/search/?query=juice"


settings = Settings()
