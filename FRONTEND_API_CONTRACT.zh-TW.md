# 前端 Phase 0：API 與展示環境契約

本文件根據目前 FastAPI Router、Pydantic Schema、RBAC Seed 與 Docker Compose 設定整理。API 前綴為 `/api/v1`，ID 使用 UUID。

## 1. 本機與正式環境 API 位址

| 用途 | 位址 |
| --- | --- |
| 本機 API | `http://localhost:8000/api/v1` |
| Swagger UI | `http://localhost:8000/docs` |
| Health check | `GET http://localhost:8000/health` |

前端本機開發應透過 Vite `/api` proxy 呼叫 API。正式環境建議讓前端和 API 使用同一 HTTPS 網域及反向代理路徑，避免不必要的跨網域設定。若採不同網域，後端必須設定明確的 CORS allowlist；目前程式沒有 CORS middleware。

## 2. 登入與目前管理員

### 登入

`POST /auth/login`

Request 欄位：`username`（1–100 字元）、`password`（1–128 字元）。成功回傳 `access_token` 與 `token_type: bearer`；帳號不存在和密碼錯誤都回 `401` 並使用相同訊息。

目前 Access Token 預設有效 30 分鐘，可由 `ACCESS_TOKEN_EXPIRE_MINUTES` 設定，範圍為 1–1440 分鐘。沒有 Refresh Token。第一版前端在記憶體保存 Token，重新整理頁面後重新登入；不將 Token 放進 URL、日誌或錯誤訊息。

所有需要登入的 API 加上：

```http
Authorization: Bearer <access_token>
```

### 目前管理員

`GET /auth/me`（需登入）

回傳 `id`、`username`、`email` 與 `permission_codes: string[]`。Permission Codes 是從資料庫即時合併該管理員所有角色權限，前端可用於選單及按鈕顯示。伺服器仍會在每個受保護 API 再次檢查權限。

注意：`/auth/me` 已加入目前程式碼，但 Docker Engine 目前未啟動，尚未從執行中的 OpenAPI 文件確認部署版本包含此路由。前端開發前應啟動／重建 API，並從 `/openapi.json` 確認規格。

## 3. Endpoint 與頁面對照

| 頁面／功能 | Endpoint | Permission |
| --- | --- | --- |
| 玩家列表／詳情 | `GET /players`、`GET /players/{player_id}` | `player:read` |
| 建立玩家 | `POST /players` | `player:create` |
| 刪除玩家 | `DELETE /players/{player_id}` | `player:delete` |
| 停權／解除停權 | `POST /players/{player_id}/ban`、`POST /players/{player_id}/unban` | `player:ban`、`player:unban` |
| 玩家背包／歷史 | `GET /players/{player_id}/inventory`、`GET /players/{player_id}/inventory/history`、`GET /players/{player_id}/inventory/items/{item_id}` | `inventory:read` |
| 道具發放／扣除／調整 | 對應背包 `.../items/{item_id}/grant`、`remove`、`adjust` | `inventory:grant`、`inventory:remove`、`inventory:adjust` |
| 玩家貨幣餘額 | `GET /players/{player_id}/currencies`、`GET /players/{player_id}/currencies/{currency_id}` | `player_currency:read` |
| 玩家貨幣異動 | 對應貨幣 `.../grant`、`consume`、`adjust` | `player_currency:grant`、`player_currency:consume`、`player_currency:adjust` |
| 玩家貨幣歷史 | `GET /players/{player_id}/currency-transactions` | `currency_transaction:read` |
| Item Catalog | `/items` CRUD | `item:read/create/update/delete` 各自對應讀寫操作 |
| Currency Catalog | `/currencies` CRUD | `currency:read/create/update/delete` 各自對應讀寫操作 |
| 管理員 | `/admin-users` CRUD | `admin:read/create/update/delete` 各自對應讀寫操作 |
| 管理員角色 | `/admin-users/{user_id}/roles`、`.../{role_id}` | 查詢 `admin:read`；指派／移除 `admin:roles:assign` |
| Role 與 Permission | `/roles` CRUD、`/roles/{role_id}/permissions`、`GET /permissions` | `role:read/create/update/delete`、`permission:read` |
| Audit Log | `GET /audit-logs`、`GET /audit-logs/{log_id}` | `audit_log:read` |
| Documents | `/documents` CRUD | `document:read/create/update/delete` 各自對應讀寫操作 |

更新玩家資料的 `PUT /players/{player_id}` 目前未註冊。玩家 nickname、level 等遊戲內資料不應出現在管理介面的編輯表單。

## 4. 查詢與表單規則

- 玩家列表支援 `page`（預設 1）、`page_size`（預設 20，最大 100）、`keyword`、`status`、`level`、`player_id`、`registered_after`、`registered_before`、`sort_by`（`created_at`、`updated_at`、`level`）及 `sort_order`（`asc`、`desc`）。分頁回應欄位為 `items`、`page`、`page_size`、`total`、`pages`。
- 管理員列表支援相同的 page/page_size 分頁上限。背包列表支援 page/page_size、道具 keyword、`item_id`、`is_active`；背包及貨幣歷史支援日期區間與交易類型篩選。
- Item、Currency Catalog 與 Role 列表目前是完整陣列，沒有分頁。Documents 列表也沒有分頁。
- 玩家建立時 `player_code`、`nickname` 必填，`level` 預設 1 且不可小於 1，status 由伺服器預設。玩家 Email 若提供需符合 Email 格式。
- Item code/name 必填；`max_stack` 預設 9999，不可堆疊物品必須使用 `max_stack=1`。
- Currency code/name 必填。
- 異動原因必填，長度 1–500，不能只有空白。Inventory grant/remove 數量為 1–10000；adjust 的 `quantity_delta` 不可為 0，範圍 -10000 至 10000。Currency grant/consume 金額為正整數；adjust 的 `amount_delta` 不可為 0。

## 5. `operation_id` 與安全重試

每一筆道具或貨幣異動在使用者確認時，由前端產生 UUID `operation_id`，並將 ID 與完整 Request Body 暫存為待完成操作。

- 成功回應包含交易紀錄及 `operation_id`。
- 發生逾時／斷線且結果不明時，以相同管理員、相同 `operation_id`、相同玩家／資產、相同操作類型、數量／金額與原因重送。後端會回傳既有交易，不重複變更餘額。
- 同一 ID 搭配不同內容或不同管理員會回 `409`。不要自動產生新 ID 重送；提示操作衝突並人工確認。
- 確認交易完成後清除待完成操作；使用者開始另一筆異動時才產生新 UUID。

## 6. HTTP 錯誤處理

一般錯誤使用 JSON `{ "detail": "..." }`；Pydantic 驗證失敗的 `422` 使用 FastAPI 標準格式，`detail` 是含欄位位置與原因的陣列。`500` 回傳通用訊息，不應把伺服器內部細節顯示給訪客。

| Status | 前端行為 |
| --- | --- |
| `400` | 顯示業務規則錯誤並保留輸入 |
| `401` | 清除記憶體 Token，導回登入頁 |
| `403` | 顯示權限不足，保留登入狀態 |
| `404` | 顯示資料不存在或已移除 |
| `409` | 顯示唯一性／交易衝突，不自動以新 ID 重送 |
| `422` | 對應欄位顯示驗證錯誤 |
| `500` | 顯示通用伺服器錯誤與 Request ID，提供聯絡維護者的方式 |
| 網路錯誤 | 顯示連線失敗；若為資產異動，保留原 operation_id 及 Request Body 供安全重試 |

API 回應會包含 `X-Request-ID`，錯誤回報可一併附上此值，但不可附上 Token 或密碼。

## 7. 公開 Demo 帳號權限建議

目前預設 Operator 角色只有 `player:read`、`player:update`，沒有背包或貨幣操作權限；由於玩家更新路由關閉，預設 Operator 不足以展示實際管理流程。

建議另建獨立 `Demo Operator` 自訂角色，限制在專用 Demo 資料庫：

- 允許：`player:read`、`player:ban`、`player:unban`、`inventory:read/grant/remove/adjust`、`player_currency:read/grant/consume/adjust`、`currency_transaction:read`、`item:read`、`currency:read`。
- 不允許：管理員與角色管理、Permission 指派、目錄新增／修改／刪除、玩家刪除、Super Admin 權限。
- 不授予共用訪客 `audit_log:read`：Audit Log 包含 IP 與 User-Agent，且查詢目前不是依訪客隔離。可在本機或以遮罩過的靜態範例展示稽核功能。

Demo 資料必須與開發／正式資料分離，建立定期還原流程及頁面告知。登入頁公開前應加登入速率限制；公開服務應只提供 HTTPS，PostgreSQL 不可對公網開放。

## 8. Phase 0 現況與待解決項目

1. `/auth/me` 的程式碼已加入工作目錄；尚未在 Docker Engine 啟動後重建 API 並從 OpenAPI 確認執行版本。
2. 本機 `compose.yaml` 對主機發佈 PostgreSQL `5432` 與 API `8000`，只適合本機開發。公開部署需另設 production/demo compose 或部署設定，移除 DB 公開埠並由 HTTPS Proxy 對外服務。
3. 後端尚未設定 CORS，也未看到登入速率限制；若採同源反向代理可不必開放跨來源 CORS，但登入節流仍需在公開前補上。
4. 本階段沒有修改後端功能。前端實作開始前，需啟動 Docker Desktop，重建 API，並檢查 `/openapi.json` 含 `GET /api/v1/auth/me`。公開部署細節留到 Phase 8。
