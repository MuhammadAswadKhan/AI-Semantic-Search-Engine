"""Where the app keeps its data. When deploying, set the DATA_DIR environment variable to a persistent disk."""
import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent / "data")
