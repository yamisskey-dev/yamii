# Yamii

プライバシーファーストの、メンタルヘルス AI 相談 API

## 特徴

- **ノーログ設計**: IPアドレス・メッセージ内容を記録しない
- **相談で状態を持たない**: 会話の履歴、要約、プロンプトは、リクエストのたびに呼び出し側が渡す。相談のたびに利用者ごとの状態（感情傾向、会話回数など）を保存することはしない
- **危機検出**: 危機を示す発話を検出し、応答を落ち着いた対応に切り替える。応答を生成しない検出専用の口もある
- **臨床コア**: AI のふるまいの方針を `config/YAMII.md` に置く
- **PII匿名化**: Claude APIへの送信前に個人情報をマスクする
- **API Key認証 / Misskey OAuth**
- **汎用API**: 任意のフロントエンドから利用可能

## アーキテクチャ

```
Yamix（または、任意のWebアプリ）
    ├── 利用者の認証（Yamix は Misskey MiAuth）
    ├── 会話履歴・要約・プロンプトを自分のDBで管理（暗号化保存）
    └── リクエストのたびに、必要な分だけ Yamii に渡す
              ↓  X-API-Key
Yamii API (FastAPI)
    ├── /v1/counseling                AI相談（ノーログ）
    ├── /v1/counseling/stream         AI相談（ストリーミング）
    ├── /v1/counseling/detect-crisis  危機検出だけ（応答は生成しない）
    ├── /v1/summarize-context         会話の要約
    ├── /v1/summarize-day             今日のまとめ
    ├── /v1/summarize-title           相談のタイトル
    ├── /v1/users/*                   利用者データの取得・削除・エクスポート
    ├── /v1/user-data/*               暗号化Blob保存（Misskey OAuth）
    ├── /v1/auth/*                    Misskey OAuth認証
    ├── /v1/commands/*                Botコマンド処理
    └── /v1/health, /docs, /redoc
              ↓
Claude API（メッセージ処理のため平文で送信）
```

詳細なエンドポイントは [Swagger UI](http://localhost:8000/docs) で確認できます。

## 関連プロジェクト

| プロジェクト | 説明 |
|-------------|------|
| **Yamii** (このリポジトリ) | AI相談 API サーバー |
| [**Yamix**](https://github.com/yamisskey-dev/yamix) | 公式フロントエンド Webアプリ（Yamii を submodule として含む） |

Yamiiは汎用的なAPIサーバーとして設計されているため、Yamix以外のフロントエンドからも利用できます。

### Yamixとの統合

- **認証方式**: API Key認証（`X-API-Key` ヘッダー）。利用者の認証は Yamix が Misskey MiAuth で行い、Yamii へは Yamix のサーバーからだけアクセスする
- **使用エンドポイント**:
  - `POST /v1/counseling`, `POST /v1/counseling/stream` - AI相談
  - `POST /v1/counseling/detect-crisis` - 危機検出だけ（モデレーション、通数の上限に達したときの判定）
  - `POST /v1/summarize-context`, `/v1/summarize-day`, `/v1/summarize-title` - 要約、今日のまとめ、タイトル
  - `GET /v1/users/{userId}`, `DELETE /v1/users/{userId}` - 以前に保存した設定の引き取りと削除
  - `GET /v1/health` - ヘルスチェック
- **会話履歴と要約**: Yamix のデータベースで暗号化保存し、`conversation_history` と `context_summary` で渡す
- **プロンプト**: Yamix のデータベースで管理し、リクエストで渡す（下の「相談のリクエスト」）
- **暗号化Blob**: 現在未使用

### 相談のリクエスト

`POST /v1/counseling` の主な項目:

| 項目 | 内容 |
|------|------|
| `message` | 相談メッセージ |
| `user_id` | 利用者の識別子 |
| `conversation_history` | これまでの会話（呼び出し側が渡す） |
| `context_summary` | 古い会話の要約（呼び出し側が渡す） |
| `persona` | 運営が書いた、話し相手の設定文 |
| `custom_prompt` | 利用者が書いた設定文。「指示」ではなく、区切りを付けたデータとして扱う |
| `use_custom_prompt` | `false` にすると、利用者の設定を一切載せない。他人の相談への回答やモデレーションで使う |
| `closing_turn` | その日の最後の返事として、問いかけで終わらせずに区切る |

危機と判定したときは、`persona` も `custom_prompt` も載せず、臨床コアだけで応答します。

## デプロイ（Docker）

```bash
# 1. 環境変数を設定
cp .env.example .env
nano .env  # ANTHROPIC_API_KEY を設定

# 2. 起動
docker compose up -d

# 3. 確認
curl http://localhost:8000/v1/health
```

**必須環境変数** (`.env`):
```bash
ANTHROPIC_API_KEY=your-claude-api-key
```

## ローカル開発

```bash
# 依存関係インストール
uv sync

# サーバー起動（FastAPI CLI）
uv run fastapi dev yamii/api/main.py
```

## APIドキュメント

Yamii APIは **OpenAPI 3.0** 標準に準拠しています。FastAPIが自動生成する対話的なAPIドキュメントをご利用ください。

- **Swagger UI**: http://localhost:8000/docs - 対話的なAPIドキュメント
- **ReDoc**: http://localhost:8000/redoc - 見やすいリファレンス

### 認証方式

**1. Misskey OAuth (MiAuth):**
- `/v1/user-data/*` エンドポイントで使用
- OAuth Bearer トークンが必要

**2. API Key認証:**
- `/v1/counseling`, `/v1/users/*`, `/v1/commands/*` で使用
- `X-API-Key` ヘッダーで認証

```bash
curl -H "X-API-Key: your-api-key" http://localhost:8000/v1/counseling
```

### 主要な概念

**ノーログ設計:**
- IPアドレス・User-Agentは記録しません
- メッセージ内容はログに出力されません
- 会話の履歴は `conversation_history` で呼び出し側から受け取り、その応答の生成にだけ使います。Yamii 側では保存しません

**プライバシーに関する注意:**
- AI相談機能を提供するため、メッセージはClaude APIに平文で送信されます
- これは技術的に不可避であり、エンドツーエンド暗号化（E2EE）ではありません
- `PUT /v1/users/{userId}` で設定を保存した場合、その設定はデータディレクトリのファイルに置かれます（Yamix は使っていません）

## 主要機能

### 感情分析

メッセージから感情を自動検出:
- happiness, sadness, anxiety, anger, loneliness
- depression, stress, confusion, hope, neutral

### 危機検出

- 危機を示す語（ひらがな表記、手段や行為を表す語を含む）があれば、危機として扱います
- 誇張や哲学的な言い回しに当たるときだけ、LLM に判定させます。LLM の呼び出しに失敗したときは、危機扱いのままにします
- 直近の本人の発話を合わせて判定できます（`recent_user_messages`）
- 危機と判定したときは、応答に窓口の一覧（固定の文言）を添えます

### 臨床コア（`config/YAMII.md`）

AI のふるまいの方針です。会話に免責を挟まない、説教しない、性的な内容を扱わない、AI だと正直に答える、個人を特定する情報を尋ねない、共有や投稿を勧めない、など。Docker では、このファイルを読み取り専用でマウントします。

### PII匿名化

Claude APIへの送信前に個人情報を自動マスク:
- 電話番号、メールアドレス、住所
- 生年月日、名前
- マイナンバー、カード番号

### Botコマンド（オプション）

`/v1/commands/*` エンドポイントは、Botプラットフォーム統合用の便利機能です（help, status, classify, export, clear_data）。一般的なWebアプリでは不要です。

## 環境変数

| 変数 | 必須 | デフォルト | 説明 |
|------|------|-----------|------|
| `ANTHROPIC_API_KEY` | ✅ | - | Claude APIキー（Claude Console で発行） |
| `ANTHROPIC_MODEL` | - | claude-sonnet-5-5 | 使用モデル |
| `YAMII_DATA_DIR` | - | data | データ保存先 |
| `YAMII_DEBUG` | - | false | デバッグモード |
| `YAMII_LOG_LEVEL` | - | INFO | ログレベル |
| `YAMII_API_KEYS` | - | - | API認証キー（カンマ区切り） |
| `API_HOST` | - | http://localhost:8000 | APIベースURL |
| `FRONTEND_URL` | - | http://localhost:3000 | フロントエンドURL |

## 開発

```bash
# テスト実行
uv run --extra test pytest

# Lint
uv run ruff check .

# フォーマット
uv run ruff format yamii/ tests/
```

Python は 3.11 を使います（本番イメージと CI が 3.11）。3.14 では、依存（pydantic-core）のビルドに失敗します。

## プロジェクト構造

```
yamii/
├── api/              # FastAPI エンドポイント
│   └── routes/       # counseling, summary, title, user, user_data, auth, commands
├── domain/           # ドメインモデル・サービス
│   ├── models/       # UserState, Relationship, Emotion
│   ├── services/     # Emotion, Counseling
│   └── ports/        # インターフェース定義
├── adapters/         # 外部サービス実装
│   ├── ai/           # Claude（PII匿名化付き）
│   └── storage/      # ファイル / 暗号化Blobストレージ
└── core/             # ログ、設定
```

## ライセンス

MIT
