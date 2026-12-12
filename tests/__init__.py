"""Доступ к скриптам комплекта без установки пакета."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.agents/tools'))
