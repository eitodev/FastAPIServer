# Game Operations Backend API

[![Backend CI](https://github.com/eitodev/FastAPIServer/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/eitodev/FastAPIServer/actions/workflows/ci.yml)

具備 **RBAC、稽核紀錄、資產交易一致性與公開展示防護** 的遊戲營運後台 API。

本專案以 **FastAPI + SQLAlchemy 2.x + PostgreSQL 16** 建置，處理管理員權限、玩家管理、道具／貨幣目錄、玩家背包與貨幣餘額，以及不可竄改的資產交易流水。它不是遊戲即時伺服器，而是營運人員使用的管理後台；設計重點放在「資產不能重複發放、權限變更要立即生效、每次異動都要能追溯」。

> **公開 Demo：[demo.eitodev.com](https://demo.eitodev.com)**（Showcase 完整體驗／Viewer 低權限，一鍵登入；每日重置）。前端 Repository：[GameManagementFrontend](https://github.com/eitodev/GameManagementFrontend)（React 管理後台，串接本 API）。

## 專案重點

- **資產交易一致性**：玩家餘額／背包數量、append-only 交易流水與 audit log 在同一個 request transaction 內提交；任一步失敗，整筆操作 rollback。
- **冪等處理**：道具與貨幣異動都要求 client 提供 UUID `operation_id`。相同 ID、相同內容重送時回傳既有流水，不重複入帳；相同 ID、不同內容回傳 `409 Conflict`。
- **併發控制**：資產異動使用 PostgreSQL `SELECT ... FOR UPDATE` row lock 序列化同一玩家的讀取、計算與寫入，避免 lost update。
- **RBAC 即時生效**：JWT 只證明管理員身分；permission 在每次 request 重新查詢資料庫。角色或權限被移除後，即使 JWT 尚未過期，下一個 request 也會得到 `403 Forbidden`。
- **稽核可追溯**：成功異動與 audit log 同交易提交；登入失敗、`401`、`403` 等安全事件使用獨立交易保存，不會被 request rollback 一併抹消。
- **資料庫層保護**：資產流水與 audit log 在 PostgreSQL 以 trigger 阻擋一般 `UPDATE`／`DELETE`，不只依賴 API 層約束。
- **公開展示模式**：獨立 Demo 資料庫與合成資料；訪客可一鍵以 Showcase 完整操作主要功能，或以 Viewer 驗證低權限差異。系統預置資料、展示帳號與系統角色受後端 guard 保護，訪客資料可定期重置。
- **可驗證的品質**：Alembic migration、Docker Compose、Ruff 與 pytest。2026-12-28 驗證結果為 **102 passed、2 skipped**；略過的是需要專用 PostgreSQL `_test` 資料庫的併發整合測試。

## 核心設計

### 1. 餘額與流水分離

餘額表保存目前狀態，交易流水保存每一次變化的原因、操作者、異動量與異動後餘額。後台不能直接覆寫餘額而沒有紀錄；所有發放、扣除與調整都必須經過資產 service，並同時建立流水與 audit log。

### 2. Request-level transaction

每個 API request 共用一個 SQLAlchemy Session。Service 負責業務規則與 `flush()`，但不自行 `commit()`；request 成功時由 dependency 統一提交，發生例外時統一 rollback。這讓認證、授權、業務異動與成功 audit log 使用一致的交易邊界。

### 3. 身分與授權分離

登入成功後取得短效 JWT。JWT 內不保存 role 或 permission；授權判斷以資料庫當下狀態為準，因此權限撤銷不需要等待 token 過期，也不需要維護 token revocation list 才能讓 RBAC 變更生效。

### 4. 公開 Demo 不等於開放 Super Admin

Showcase 角色具備完整展示所需權限，但不是 Super Admin。Demo guard 會保護系統預置玩家、目錄、展示帳號與系統角色，並限制訪客建立資源的數量；自訂角色即使取得全部 permission，也不能繞過這些保護。Demo 資料與開發資料使用不同 PostgreSQL volume，並可由 CLI 重置回基準狀態。

## 功能範圍

| 領域 | 功能 |
| --- | --- |
| 認證 | 管理員登入、短效 JWT、目前管理員與有效 permission 查詢、Demo 一鍵登入 |
| 管理員與 RBAC | 管理員 CRUD、角色 CRUD、permission 目錄、角色權限整組更新、管理員角色指派 |
| 玩家 | 建立、搜尋、篩選、排序、分頁、Email 更新、停權／解除停權、刪除 |
| 目錄 | 道具與貨幣定義 CRUD、啟用狀態、道具堆疊規則 |
| 玩家資產 | 背包查詢與發放／移除／調整、貨幣餘額與發放／扣除／調整、交易歷史 |
| 稽核 | 操作與安全事件查詢、篩選、append-only 保護 |
| 營運筆記 | 以 Document API 保存營運筆記，並受 RBAC 與 Demo guard 保護 |
| Demo | 合成玩家與資產、Showcase／Viewer 一鍵登入、系統預置保護、建立上限、資料重置 |

## 技術棧

| 類別 | 技術 |
| --- | --- |
| 語言 | Python 3.10+（Docker image 使用 Python 3.12） |
| API | FastAPI、Pydantic 2、Uvicorn |
| ORM／資料庫 | SQLAlchemy 2.x、PostgreSQL 16、psycopg 3 |
| Migration | Alembic |
| 認證 | PyJWT、Argon2（pwdlib） |
| 容器 | Docker、Docker Compose |
| 測試與品質 | pytest、httpx、Ruff |

## 系統架構

```mermaid
flowchart LR
    Client["React 管理後台 / API Client"] -->|"HTTPS / JSON"| API["FastAPI"]
    API --> Auth["JWT 認證"]
    Auth --> RBAC["RBAC 授權<br/>每次 request 查 DB"]
    RBAC --> Service["Domain Services<br/>業務規則與 audit log"]
    Service --> Session["SQLAlchemy Session<br/>request transaction"]
    Session --> DB[("PostgreSQL 16")]
    DB --> Ledger["餘額 + append-only 流水"]
    DB --> Audit["Audit Log"]
```

```text
app/
├── main.py                 # FastAPI 組裝、middleware、例外處理、health check
├── config.py               # 環境設定與 placeholder secret 防呆
├── database.py             # Engine、Session 與 request transaction 邊界
├── dependencies.py         # 目前管理員、permission dependency、audit context
├── models.py               # 核心功能共用 ORM models（Admin、RBAC、Player、Document、AuditLog）
├── schemas.py              # 核心功能共用 Pydantic schemas
├── model_registry.py       # 匯入全部 ORM models，供 Alembic 與 metadata 測試使用
├── security.py             # Argon2 密碼雜湊與 JWT
├── rbac.py                 # Permission 目錄與系統角色定義
├── audit.py                # AuditContext（操作者與請求來源快照）
├── client_ip.py            # 可信代理判斷與真實 client IP 解析
├── rate_limit.py           # Process 內 sliding-window 登入速率限制
├── exceptions.py           # 共用業務例外
├── cli.py                  # 管理員、RBAC、Demo seed／reset 等 CLI
├── demo.py                 # Demo seed、展示帳號與資料重置
├── demo_guard.py           # 系統預置資料保護與訪客建立上限
├── routers/                # 核心功能 API：auth、admin_users、players、roles、permissions、audit_logs、documents（營運筆記）
├── services/               # 核心功能業務邏輯：admin_users、players、rbac、audit_logs、documents
├── domains/                # 資產相關 vertical slices，每個 domain 自帶 models／router／schemas／service
│   ├── item_catalog/       # 道具目錄
│   ├── currency_catalog/   # 貨幣目錄
│   ├── player_inventory/   # 玩家背包與道具流水
│   └── player_currency/    # 玩家貨幣餘額與貨幣流水
└── synthetic_data/         # 可重現的合成展示資料生成器（cli.py、generator.py）

migrations/                 # Alembic schema 版本（versions/）
tests/                      # 核心 API、RBAC、Demo、migration 測試，及 domains/、integration/（PostgreSQL 併發）、synthetic_data/
deploy/                     # 公開部署 Runbook、backup／reset scripts、systemd timer
docs/                       # 安裝驗證、Demo 部署、前端 API 契約、AI 開發環境、建立第一個管理員等文件
scripts/                    # 本機 Demo 環境設定輔助腳本
```

程式組織有兩種方式：核心功能（認證、管理員與 RBAC、玩家、稽核、營運筆記）採 `routers/` + `services/` 分層，ORM model 與 schema 集中在 `app/models.py`、`app/schemas.py`；資產功能（道具／貨幣目錄、玩家背包／貨幣）採 `domains/` vertical slice，每個 domain 在自己的目錄內放 `models.py`、`router.py`、`schemas.py`、`service.py`，讓資產交易一致性邏輯跟著 domain 走。

## 快速啟動：開發環境

需求：Docker 與 Docker Compose。

```bash
cp .env.example .env
```

編輯 `.env`，至少將 `JWT_SECRET_KEY` 改為 32 字元以上的隨機值；不要把 `.env` 提交到 Git。可用下列指令產生隨機值：

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

啟動 API 與 PostgreSQL：

```bash
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8000/health
```

API 容器會等待 PostgreSQL health check 通過，執行 `alembic upgrade head`，成功後才啟動 Uvicorn。

- Swagger UI：<http://127.0.0.1:8000/docs>
- Health check：<http://127.0.0.1:8000/health>
- API base path：`/api/v1`
- 開發 DB 只綁定本機 `127.0.0.1:5434`

第一次使用時，建立管理員、初始化 RBAC，並將該管理員設為 Super Admin：

```bash
docker compose exec api python -m app.cli create-admin
docker compose exec api python -m app.cli seed-rbac
docker compose exec api python -m app.cli bootstrap-super-admin <username>
```

Super Admin 只能透過 CLI 初始化，不能由 HTTP API 指派或移除。

## 快速啟動：公開展示 Demo

Demo 使用獨立的 PostgreSQL volume 與合成資料，不連接開發資料庫。

```bash
cp .env.demo.example .env.demo
```

編輯 `.env.demo`，將 DB 密碼與 `JWT_SECRET_KEY` 改為 Demo 專用隨機值。Windows 也可使用專案提供的 `scripts/setup_demo_env.ps1` 產生本機 Demo 環境檔；腳本不會覆蓋既有 `.env.demo`。

```bash
docker compose --env-file .env.demo -f compose.demo.yaml up -d --build
docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli seed-demo
docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli create-showcase-admin
docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli create-viewer-admin
docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli reset-demo-data --confirm-demo-reset
curl http://127.0.0.1:8001/health
```

一鍵登入範例：

```bash
curl -X POST http://127.0.0.1:8001/api/v1/auth/demo-login \
  -H "Content-Type: application/json" \
  -d '{"account":"showcase"}'
```

`account` 可為 `showcase` 或 `viewer`。此 endpoint 只在正確設定的 Demo 環境啟用；一般環境或展示帳號設定不完整時回傳 `404`，超過速率限制時回傳 `429`。前端不需要保存 Demo 密碼。

完整部署、重置與反向代理注意事項請見 [公開作品集 Demo 環境](docs/DEMO_DEPLOYMENT.zh-TW.md)。

## API 概覽

除 `/health`、一般登入與 Demo 環境的一鍵登入外，API 都需要：

```http
Authorization: Bearer <access_token>
```

| 資源 | 主要 endpoints |
| --- | --- |
| 認證 | `POST /api/v1/auth/login`、`POST /api/v1/auth/demo-login`、`GET /api/v1/auth/me` |
| 管理員 | `POST/GET /api/v1/admin-users`、`GET/PUT/DELETE /api/v1/admin-users/{id}` |
| 管理員角色 | `GET /api/v1/admin-users/{id}/roles`、`POST/DELETE /api/v1/admin-users/{id}/roles/{role_id}` |
| 角色與權限 | `GET/POST /api/v1/roles`、`GET/PUT/DELETE /api/v1/roles/{id}`、`GET/PUT /api/v1/roles/{id}/permissions`、`GET /api/v1/permissions` |
| 玩家 | `POST/GET /api/v1/players`、`GET/PUT/DELETE /api/v1/players/{id}`、`POST /api/v1/players/{id}/ban`、`POST /api/v1/players/{id}/unban` |
| 道具目錄 | `GET/POST /api/v1/items`、`GET/PUT/DELETE /api/v1/items/{item_id}` |
| 貨幣目錄 | `GET/POST /api/v1/currencies`、`GET/PUT/DELETE /api/v1/currencies/{currency_id}` |
| 玩家背包 | `GET /api/v1/players/{player_id}/inventory`、`GET /api/v1/players/{player_id}/inventory/history`、`POST /api/v1/players/{player_id}/inventory/items/{item_id}/grant|remove|adjust` |
| 玩家貨幣 | `GET /api/v1/players/{player_id}/currencies`、`GET /api/v1/players/{player_id}/currency-transactions`、`POST /api/v1/players/{player_id}/currencies/{currency_id}/grant|consume|adjust` |
| 稽核紀錄 | `GET /api/v1/audit-logs`、`GET /api/v1/audit-logs/{log_id}` |
| 營運筆記 | `POST/GET /api/v1/documents`、`GET/PATCH/DELETE /api/v1/documents/{id}` |

完整 request／response schema、狀態碼與權限需求以 Swagger UI 為準。

### 資產異動範例

```http
POST /api/v1/players/{player_id}/currencies/{currency_id}/grant
Authorization: Bearer <access_token>
Content-Type: application/json

{
  "operation_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
  "amount": 100,
  "reason": "活動補償"
}
```

Client 在網路逾時或不確定是否成功時，應以相同 `operation_id` 與相同內容重送；後端會回傳原交易結果，不會再次發放。

## 安全設計

- 管理員密碼以 Argon2 雜湊保存，API 不回傳密碼雜湊。
- 沒有公開註冊 API；管理員由既有授權管理員或 CLI 建立。
- Access token 預設 30 分鐘；JWT secret 只由環境變數提供。
- Permission 每次 request 即時查詢資料庫，權限撤銷立即生效。
- 系統角色不能透過 API 修改或刪除；管理員不能修改自己的角色，也不能修改已指派給自己的自訂角色權限。
- Audit log 快照使用欄位白名單，不保存密碼或 token。
- Demo 環境使用獨立資料庫、合成資料、展示帳號保護、建立上限與一鍵登入速率限制；公開 audit API 不回傳訪客 IP 與 User-Agent。
- 公開部署應由 HTTPS 反向代理對外提供服務，不公開 PostgreSQL port，也不公開 Super Admin 帳密。

## 測試

安裝開發相依套件後執行：

```bash
python -m pip install -e . pytest httpx ruff
python -m pytest -q
python -m ruff check .
```

一般 API 測試透過 FastAPI dependency override 使用 SQLite in-memory 資料庫，不會連接開發 PostgreSQL。PostgreSQL 併發測試需要另外設定名稱以 `_test` 結尾的專用測試資料庫；未設定時會略過。

2026-12-28 本機驗證：

```text
102 passed, 2 skipped, 4 subtests passed
Ruff: All checks passed
```

## 本機 Python 開發

若不使用 Docker 啟動 API，請先準備 PostgreSQL，複製 `.env.example` 為 `.env` 並設定 `DATABASE_URL` 與 `JWT_SECRET_KEY`：

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e . pytest httpx ruff
alembic upgrade head
python -m app.cli create-admin
python -m app.cli seed-rbac
python -m app.cli bootstrap-super-admin <username>
uvicorn app.main:app --reload
```

## 專案邊界與已知限制

這是作品集與後台設計驗證專案，不是已承載真實玩家流量的 production 遊戲服務。目前刻意不包含：

- 遊戲即時連線、配對、戰鬥或玩家登入服務
- Refresh token 與 token revocation list
- 背景工作佇列、快取層、分散式鎖或多實例協調
- 訪客專屬 tenant／sandbox；公開 Demo 使用共用合成資料並定期重置
- 完整監控、告警與負載測試報告

一般登入（預設每 IP＋帳號 10 次／60 秒）與 Demo 一鍵登入的速率限制目前保存在單一 API process 內；若未來擴展為多實例，應在反向代理或共享儲存層再加一層限制。公開部署經反向代理時，須把代理的 IP／網段設進 `TRUSTED_PROXY_IPS`，API 才會信任 `X-Forwarded-For` 取得真實訪客 IP；未設定時一律忽略轉發標頭，避免偽造。正式環境也應補上 HTTPS、secret 管理、備份／還原演練、log 集中管理與部署健康檢查。

## 相關文件

- [前端 Repository：GameManagementFrontend](https://github.com/eitodev/GameManagementFrontend)
- [公開作品集 Demo 環境](docs/DEMO_DEPLOYMENT.zh-TW.md)
- [前端 API 契約](docs/FRONTEND_API_CONTRACT.zh-TW.md)
- [建立第一個管理員帳號](docs/CREATE_FIRST_ADMIN.zh-TW.md)
- [安裝與驗證說明](docs/SETUP_AND_VERIFICATION.zh-TW.md)
- [AI Agent 開發環境操作指南](docs/AI_AGENT_DEV_ENVIRONMENT.zh-TW.md)
- [公開 Demo 部署 Runbook](deploy/RUNBOOK.zh-TW.md)

## License

本專案採用 [MIT License](LICENSE) 授權。
