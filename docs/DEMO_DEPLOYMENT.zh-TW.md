# 公開作品集 Demo 環境

本環境供作品集訪客完整體驗遊戲營運後台。所有訪客共用一套合成資料，不使用開發資料庫，也不提供租戶隔離。訪客操作會彼此可見並可能互相影響，資料會定期重置。Audit Log 會記錄操作，但公開 API 將 IP 位址與 User-Agent 回傳為 `null`。

## 展示帳號與權限

### Demo Showcase

`Demo Showcase` 是固定系統角色，訪客可透過一鍵登入使用。它具備完整展示所需權限，包括玩家、目錄、資產、管理員、角色／Permission、Document 與 Audit Log 操作。

它不是 Super Admin。後端 Demo guard 會保護種子資料：種子玩家不可刪除；種子目錄不可修改、停用或刪除；Showcase、Viewer、Super Admin 等受保護帳號不可被訪客修改、刪除或變更角色；系統角色不可修改或刪除；不能透過 API 指派 Super Admin 或 Demo Showcase；自訂角色即使取得全部 Permission，也不能繞過種子保護。訪客建立資料有數量上限，超過時 API 回 `409`。

### Viewer

`Viewer` 只有 `player:read`，用於展示低權限帳號的差異。訪客可一鍵以 Viewer 登入，確認寫入操作被拒絕。

### Demo Operator

舊的受限 `Demo Operator` 角色與 `create-demo-admin` 指令仍保留；完整體驗展示使用 Demo Showcase。

## 一鍵登入

```http
POST /api/v1/auth/demo-login
Content-Type: application/json

{ "account": "showcase" }
```

`account` 可為 `showcase` 或 `viewer`。此 endpoint 只在 `APP_ENV=demo`、`DEMO_MODE=true`、`DATABASE_URL` 指向專用 PostgreSQL `game_demo` 資料庫，且對應帳號已正確設定時可用。其他環境或設定不完整時回 `404`；超過速率限制回 `429`。前端不需要、也不應寫入 Demo 密碼。一般帳密登入仍保留。

## 本機建立 Demo 環境（Windows PowerShell）

1. 產生獨立隨機密鑰；此腳本不覆蓋已存在的 `.env.demo`：

   ```powershell
   .\scripts\setup_demo_env.ps1
   ```

   若 `.env.demo` 已存在，確認包含 `DEMO_SHOWCASE_USERNAME=showcase`、`DEMO_VIEWER_USERNAME=viewer`、`DEMO_LOGIN_RATE_LIMIT=30`、`DEMO_LOGIN_RATE_WINDOW_SECONDS=60`。不要把密碼或 JWT secret 貼到文件、Git 或聊天。

2. 啟動 Demo API 與 DB。API 綁定 `127.0.0.1:8001`；Demo DB 只綁定本機 `127.0.0.1:5433` 供 HeidiSQL 使用：

   ```powershell
   docker compose --env-file .env.demo -f compose.demo.yaml up -d --build
   docker compose --env-file .env.demo -f compose.demo.yaml ps
   Invoke-RestMethod http://127.0.0.1:8001/health
   ```

3. 建立 Demo 角色、Permission 與合成 Catalog：

   ```powershell
   docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli seed-demo
   ```

4. 互動式建立受保護 Showcase 與 Viewer 帳號。Username 必須與 `.env.demo` 設定一致：

   ```powershell
   docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli create-showcase-admin
   docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli create-viewer-admin
   ```

   若帳號已存在，不要重複建立；確認它具有正確角色，且 `seed-demo` 已將它標記為受保護帳號。

5. 產生乾淨展示資料：

   ```powershell
   docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli reset-demo-data --confirm-demo-reset
   ```

6. 確認一鍵登入：

   ```powershell
   $showcase = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8001/api/v1/auth/demo-login -ContentType 'application/json' -Body '{"account":"showcase"}'
   Invoke-RestMethod -Uri http://127.0.0.1:8001/api/v1/auth/me -Headers @{ Authorization = "Bearer $($showcase.access_token)" }
   $viewer = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8001/api/v1/auth/demo-login -ContentType 'application/json' -Body '{"account":"viewer"}'
   Invoke-RestMethod -Uri http://127.0.0.1:8001/api/v1/auth/me -Headers @{ Authorization = "Bearer $($viewer.access_token)" }
   ```

   Showcase 的 `roles` 應為 `Demo Showcase`；Viewer 的 `roles` 應為 `Viewer`，且 `permission_codes` 只有 `player:read`。不要把 token 貼到公開文件或聊天。

## 定期重置

`reset-demo-data` 會刪除訪客建立的玩家、管理員、自訂角色、目錄與 Document，清除資產、交易流水與 Audit Log，保留 Showcase、Viewer、Super Admin、系統角色與種子目錄，並重新產生 60 位合成玩家。指令要求 `--confirm-demo-reset`，且只允許在 Demo 環境執行。

```powershell
docker compose --env-file .env.demo -f compose.demo.yaml exec -T api python -m app.cli reset-demo-data --confirm-demo-reset
```

不要使用 `docker compose down -v` 作為一般重置步驟。

## 公開網站反向代理

只允許反向代理透過 HTTPS 對外提供網站與 `/api/`。公開部署時應移除 DB port mapping，或確保防火牆不開放 8001、5433 與 PostgreSQL 5432。使用專用 Demo 主機、Demo 專用 JWT secret 與 DB 密碼；定期重置並監控健康狀態與登入失敗量。網站上應說明這是共用合成資料、會定期重置，且不要輸入真實個資或密碼。

## 停止服務

```powershell
docker compose --env-file .env.demo -f compose.demo.yaml down
```

只在確定要永久刪除 Demo 資料庫時，才使用明確的 `down -v`。
