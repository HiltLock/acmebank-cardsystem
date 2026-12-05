import os
from pathlib import Path
from dotenv import load_dotenv

def load_env():
    """
    Loads .env if present; never overwrites existing environment variables.
    """
    env_path = Path(__file__).parent / ".env"
    if env_path.exists():
        print("Loading .env config...")
        load_dotenv(env_path, override=False)

# Automatically run on import
load_env()
