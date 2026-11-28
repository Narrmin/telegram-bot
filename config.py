"""Configuration loader for the Telegram bot."""

import os
from pathlib import Path
from dataclasses import dataclass
from dotenv import load_dotenv

# Define base directories
BASE_DIR: Path = Path(__file__).resolve().parent
DATABASE_PATH: Path = BASE_DIR / "bot_data.db"

# Load environment variables from .env file
load_dotenv(dotenv_path=BASE_DIR / ".env")


@dataclass(frozen=True)
class Config:
    """Application configuration container."""

    BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
    OWNER_ID: int = int(os.getenv("OWNER_ID", "0"))
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    MUTE_DURATION_MINUTES: int = int(os.getenv("MUTE_DURATION_MINUTES", "15"))
    SUMMARY_HOUR: int = int(os.getenv("SUMMARY_HOUR", "23"))
    SUMMARY_MINUTE: int = int(os.getenv("SUMMARY_MINUTE", "0"))

    # Paths
    BASE_DIR: Path = BASE_DIR
    DATABASE_PATH: Path = DATABASE_PATH


# Instantiate singleton config
config = Config()

# Module-level constants for convenient importing
BOT_TOKEN: str = config.BOT_TOKEN
OWNER_ID: int = config.OWNER_ID
GEMINI_API_KEY: str = config.GEMINI_API_KEY
MUTE_DURATION_MINUTES: int = config.MUTE_DURATION_MINUTES
SUMMARY_HOUR: int = config.SUMMARY_HOUR
SUMMARY_MINUTE: int = config.SUMMARY_MINUTE
