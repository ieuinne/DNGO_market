from dotenv import load_dotenv
import os
from pathlib import Path

# Load file .env từ thư mục gốc của project
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(dotenv_path=env_path)

# ==================== DATABASE ====================
DB_CONFIG = {
    "host":     os.getenv("DB_HOST"),
    "port":     int(os.getenv("DB_PORT", 5432)),
    "user":     os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "dbname":   os.getenv("DB_NAME"),
}

# ==================== SSH ====================
SSH_CONFIG = {
    "hostname": os.getenv("SSH_HOST"),
    "port":     int(os.getenv("SSH_PORT", 22)),
    "username": os.getenv("SSH_USER"),
    "password": os.getenv("SSH_PASSWORD"),
}

# ==================== IMAGE ====================
IMAGE_REMOTE_DIR = os.getenv("IMAGE_REMOTE_DIR")
IMAGE_BASE_URL   = os.getenv("IMAGE_BASE_URL")