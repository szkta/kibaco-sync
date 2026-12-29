"""公開する版を version.py に書き込む。使い方: python write_version.py v1.2.0"""
import re
import sys
from pathlib import Path

version = sys.argv[1]
if not re.fullmatch(r"v\d+\.\d+\.\d+", version):
    sys.exit(f"版は v1.2.0 の形で指定してください: {version}")
path = Path(__file__).resolve().parents[2] / "version.py"
text = re.sub(r'VERSION = ".*"', f'VERSION = "{version}"', path.read_text(encoding="utf-8"))
path.write_text(text, encoding="utf-8")
print(f"版: {version}")
