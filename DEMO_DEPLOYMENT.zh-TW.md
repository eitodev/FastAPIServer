# 公開作品集 Demo 環境

本環境供作品集訪客操作。所有訪客共用一個受限的 Demo Admin 和一套合成玩家資料；不使用開發資料庫，也不提供租戶隔離。訪客操作會彼此可見並可能互相影響，資料會定期重置。Audit Log 會記錄操作，但公開 API 將 IP 位址與 User-Agent 回傳為 `null`。

## 權限範圍

`Demo Operator` 是固定系統角色，允許：

- 查詢玩家、停權與解除停權。
- 查詢並發放、扣除、調整玩家背包道具。
- 查詢並發放、消耗、調整玩家貨幣。
- 查詢 Item／Currency Catalog、交易歷史與 Audit Log。

角色不允許管理員 CRUD、角色／Permission 管理、目錄新增修改刪除、玩家刪除、玩家遊戲內資料修改或 Super Admin 權限。前端仍須依照 HTTP `403` 顯示權限拒絕狀態。

所有 Demo 訪客使用同一個管理員 ID；Audit Log 不會辨認個別訪客。Audit Log 可展示操作類型、目標、變更前後內容與時間，但不提供 IP／User-Agent。

## 本機建立 Demo 環境（Windows PowerShell）

1. 在專案根目錄產生獨立隨機密鑰。此腳本不覆蓋已存在的 `.env.demo`：

   ```powershell
   .\scripts\setup_demo_env.ps1
   ```

2. 啟動獨立 PostgreSQL Volume 與 API。PostgreSQL 沒有主機連接埠；API 僅綁定本機 `127.0.0.1:8001`。容器啟動時會自動套用 Alembic Migration：

   ```powershell
   docker compose --env-file .env.demo -f compose.demo.yaml up -d --build
   docker compose --env-file .env.demo -f compose.demo.yaml ps
   ```

3. 建立 Demo Permission、固定角色與合成 Catalog：

   ```powershell
   docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli seed-demo
   ```

4. 互動式建立唯一的 Demo Admin。密碼由操作者輸入，使用 Argon2 雜湊；不寫入程式碼或 Git：

   ```powershell
   docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli create-demo-admin
   ```

   作品集網站會公開這組 Demo 登入資訊，因此請勿將其用於任何其他系統或帳號。

5. 產生 60 位合成玩家、背包、貨幣、交易與對應 Audit Log：

   ```powershell
   docker compose --env-file .env.demo -f compose.demo.yaml exec api python -m app.cli reset-demo-data --confirm-demo-reset
   ```

6. 確認服務：

   - API：`http://127.0.0.1:8001`
   - Swagger：`http://127.0.0.1:8001/docs`
   - 健康檢查：`http://127.0.0.1:8001/health`
   - Demo 登入後呼叫 `GET /api/v1/auth/me`，確認登入者只有 Demo Operator 權限。

## 定期重置

`reset-demo-data` 會刪除 Demo 資料庫中的所有玩家、玩家資產、兩種交易流水和 Audit Log，再生成一套新展示資料；保留 Demo Admin、角色和 Catalog。指令要求明確帶 `--confirm-demo-reset`，並拒絕在 `APP_ENV` 不是 `demo`、`DEMO_MODE` 關閉或 Synthetic Data 未啟用的環境執行。

建議在公開服務設定每週排程執行：

```powershell
docker compose --env-file .env.demo -f compose.demo.yaml exec -T api python -m app.cli reset-demo-data --confirm-demo-reset
```

重置期間訪客的資產歷史會清空；請在網站上說明定期重置時間。不要使用 `docker compose down -v` 作為一般重置步驟，該指令會移除整個 PostgreSQL Volume。

## 公開網站反向代理

Compose 將 API 限制在主機 loopback 的 `127.0.0.1:8001`；只允許反向代理透過 HTTPS 對外提供網站與 `/api/`。PostgreSQL 不發佈任何主機連接埠。可參考 [Nginx 範例設定](deploy/nginx-demo.conf.example)，它也對 Login API 設定每來源位址的速率限制。

部署時需：

- 將 Nginx 網域、TLS 憑證與前端靜態檔路徑換成實際值。
- 只開放 HTTPS 對外；主機防火牆不開放 8001 與 PostgreSQL 5432。
- 使用專用 Demo 主機和 `.env.demo`；不要連到開發或任何正式資料庫。
- 確認 Demo Admin 只有 Demo Operator 角色，沒有任何其他角色。
- 定期重置展示資料，並監控 API 健康狀態與登入失敗量。
- 網站前端尚未建立；前端完成後將建置產物放到 Nginx 設定的目錄，再由同一 HTTPS 網域提供 UI 與 API。

## 停止服務

保留 Demo Volume：

```powershell
docker compose --env-file .env.demo -f compose.demo.yaml down
```

只在確定要永久刪除 Demo 資料庫時，才使用明確的 `down -v`。此 Demo 設定使用獨立 Volume `game-management-demo-postgres`，不會碰開發環境 `postgres_data`。
