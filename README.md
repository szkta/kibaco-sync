# kibaco-sync

東京都立大学の e ラーニングシステム **kibaco**（Sakai）の

- **課題の締切** → Google カレンダーの専用カレンダー「kibaco課題」
- **授業資料（リソース）** → 指定したフォルダの `<年度>/<授業名>/`

を自動で同期する、Windows と Mac 用のアプリです。

> [!IMPORTANT]
> 大学公式のツールではありません。利用は自己責任で、kibaco の利用規約に従ってください。
> アクセスするのは自分のアカウントで見られる情報だけで、2 回目以降は新しい・更新された資料だけを取得します。

## 機能

- 設定画面から kibaco へのログイン・Google 連携・保存先・対象年度・更新頻度（30 分〜1 日）を設定
- ログイン時と一定間隔ごとに自動同期（Windows はタスクスケジューラ、Mac は launchd）
- 資料は新規・更新分だけ取得。更新されたファイルは古い版を `名前 (旧yyyymmddHHMM).ext` として残してから上書き
- 課題は締切の 30 分前〜締切の予定として登録（1 日前と 3 時間前に通知）。締切前に kibaco から消えた課題は予定も削除
- kibaco のログインが切れると、自動で再ログインを試み、できなければ OS の通知でお知らせ

提出済みかどうかは kibaco の API から取得できないため、カレンダーには反映されません。

## 必要なもの

- Windows 10/11、または Apple シリコン（M1 以降）の Mac
- Microsoft Edge か Google Chrome（Windows には Edge が標準で入っています）
- 東京都立大学の kibaco アカウント
- Google アカウント（カレンダー連携を使う場合）

## 配布版（パスワード付き）

[Releases](https://github.com/szkta/kibaco-sync/releases) にビルド済みのファイルを置いています。
どちらも AES-256 で暗号化してあり、**配布者から聞いたパスワード**がないと開けません。

| 使っている PC | ファイル | 開き方 |
|---|---|---|
| Windows | `kibaco-sync-setup-<版>-windows.exe` | ダブルクリック → パスワード → 展開先を選ぶ |
| Mac | `kibaco-sync-setup-<版>-mac.dmg` | 開く → パスワード → kibaco-sync を「アプリケーション」へドラッグ |

### 使い方

1. アプリを決まった場所に置く
   - Windows：`kibaco-sync.exe` を消したり動かしたりしない場所に（例: `%LOCALAPPDATA%\Programs\kibaco-sync\`）
   - Mac：「アプリケーション」フォルダへ（ダウンロードしたまま開くと自動同期が正しく動きません）
2. 起動する
   - Windows で「Windows によって PC が保護されました」と出たら「詳細情報」→「実行」
   - Mac で開けないときは「システム設定」→「プライバシーとセキュリティ」の下の方にある「このまま開く」を押してから、もう一度開く
3. **kibaco にログイン** → 開いたブラウザで大学のアカウントでログイン
4. **Google と連携** → ブラウザで Google アカウントを選んで許可
   （「Google はこのアプリを確認していません」と出たら「詳細」→「移動」）
5. 保存先・対象年度・更新頻度を選んで **設定を保存**
6. **今すぐ同期** で 1 回目を実行（資料が多いと数 GB・数分かかります）

設定・ログイン情報・ログの保存場所：

- Windows：`%LOCALAPPDATA%\kibaco-sync`
- Mac：`~/Library/Application Support/kibaco-sync`

アンインストールするときは、自動同期をオフにして保存してから、アプリとこのフォルダを削除してください。

## 配布版の作り方（配布者向け）

GitHub Actions の `release` ワークフローが、Windows 版と Mac 版をビルドし、パスワードで暗号化して Releases に公開します。
暗号化前のファイルは Actions の成果物にも残しません。

1. リポジトリの Secrets に次の 2 つを登録する（初回と、変えたいときだけ）

   ```powershell
   Get-Content .\client_secret.json -Raw | gh secret set GOOGLE_CLIENT_SECRET
   gh secret set DIST_PASSWORD
   ```

   Secrets はあとから中身を見られないので、パスワードは別に控えておくこと。
2. Actions 画面で `release` を選び、版（例: `v1.2.0`）を入れて実行する。コマンドなら：

   ```powershell
   gh workflow run release.yml -f version=v1.2.0
   ```

`client_secret.json` は、Google Cloud で作るデスクトップアプリ用の OAuth クライアントです（作り方は下）。

## 自分でビルドする場合

### 1. Google の OAuth クライアントを作る（カレンダー連携を使う場合）

1. [Google Cloud Console](https://console.cloud.google.com/) で新しいプロジェクトを作成
2. 「API とサービス」→「ライブラリ」で **Google Calendar API** を有効化
3. 「Google Auth Platform」（OAuth 同意画面）を設定：対象は **外部**
4. 「対象」で公開ステータスを **本番環境** にする
   （テストのままだと 7 日ごとに再認証が必要。未審査のアプリは利用者 100 人までという上限があります）
5. 「クライアント」→ 種類 **デスクトップ アプリ** で作成し、JSON をダウンロード
6. リポジトリ直下に `client_secret.json` という名前で置く

使う権限は `calendar.app.created`（このアプリが作ったカレンダーだけを操作できる）だけで、他の予定は読み書きしません。

### 2. ビルド（Windows）

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

`dist\kibaco-sync.exe` ができます（`client_secret.json` が同梱されます）。
ビルドせずに `python app.py` で直接動かすこともできます（Mac も同じ）。
Mac 用のビルド手順は [.github/workflows/release.yml](.github/workflows/release.yml) を参照してください。

## 構成

| ファイル | 役割 |
|---|---|
| `app.py` | 設定画面（tkinter）。`--sync` で画面なし同期、`--apply-settings` で自動同期を設定どおりに再登録、`--check` で起動確認 |
| `sync.py` | 同期処理本体（資料ダウンロード・カレンダー呼び出し） |
| `kibaco.py` | Playwright（PC の Edge / Chrome）で kibaco にログインし、Sakai の `/direct` API を呼ぶ |
| `gcal.py` | Google Calendar API |
| `scheduler.py` | 自動同期の登録・解除（Windows：タスクスケジューラ「kibaco同期」、Mac：launchd） |
| `paths.py` / `config.py` | 保存場所と設定の既定値 |

使っている kibaco の API: `/direct/session/current.json`、`/direct/user/current.json`、`/direct/site.json`、`/direct/assignment/my.json`、`/direct/content/site/<siteId>.json`

## 開発メモ

- ログインの入口は `https://kibaco.tmu.ac.jp/portal/login`。kibaco → 学認（gakuninshib.tmu.ac.jp）→ Microsoft Entra の順に進む。`kibaco-d.tmu.ac.jp` はダッシュボードという別のアプリで、そこでログインしても Sakai のセッションはできません。
- kibaco 側のセッションは数時間〜2 日で切れるが、Microsoft 側のサインイン状態は長く残るので、自動再ログインではアカウント選択と「サインインの状態を維持」だけを自動で押す。
- MSIX パッケージのアプリ（Claude デスクトップなど）から起動したプロセスが `%LOCALAPPDATA%` に新しいフォルダを作ると、書き込みがパッケージ専用の領域へ仮想化され、タスクスケジューラからは見えません。動作確認は Explorer から起動して行ってください。
- Windows では起動時の診断ログが `%TEMP%\kibaco-sync-startup.log` に出ます。

## ライセンス

[MIT](LICENSE)
