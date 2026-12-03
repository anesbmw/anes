"""Start Karma CAN Studio:  python run.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from canstudio.gui.main_window import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
