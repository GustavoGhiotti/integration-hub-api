import sys
from pathlib import Path

# Permite `from src... import ...` rodando pytest de qualquer lugar.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
