"""GitHub Actions 用：Secrets から client_secret.json を作り、必要な値がそろっているか確かめる。"""
import json
import os
import sys

secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
password = os.environ.get("DIST_PASSWORD", "")
if not secret:
    sys.exit("Secrets に GOOGLE_CLIENT_SECRET が登録されていません")
if len(password) < 8:
    sys.exit("Secrets の DIST_PASSWORD が未登録か、8 文字未満です")
try:
    data = json.loads(secret)
except json.JSONDecodeError:
    sys.exit("GOOGLE_CLIENT_SECRET が JSON として読めません")
if "installed" not in data:
    sys.exit("GOOGLE_CLIENT_SECRET はデスクトップアプリ用の OAuth クライアントではありません")
with open("client_secret.json", "w", encoding="utf-8") as f:
    json.dump(data, f)
print("client_secret.json を用意しました")
