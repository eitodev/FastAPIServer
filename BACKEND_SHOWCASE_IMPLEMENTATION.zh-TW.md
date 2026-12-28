# 後端完整體驗展示實作說明

本次後端已完成：

- Demo-only 一鍵登入：`POST /api/v1/auth/demo-login`，支援 `showcase` 與 `viewer`。
- `Demo Showcase` 系統角色與 Viewer 一鍵帳號建立 CLI。
- `is_demo_seed` 欄位、Alembic migration 與既有種子資料 backfill。
- Demo guard：保護種子玩家、種子目錄、受保護管理員與系統角色；自訂角色不能繞過。
- 訪客建立資料數量上限。
- 玩家 Email 修改 API 已啟用；nickname、level 等遊戲欄位仍不可修改。
- Demo reset 會刪除訪客建立資料並保留受保護帳號、系統角色與種子目錄。
- `/auth/me` 新增 `roles` 與 `is_demo_seed`；玩家、管理員、目錄與 Document 回應新增 `is_demo_seed`。
- Demo／開發 DB port 改為只綁定 `127.0.0.1`。

驗證結果：

- Ruff：通過。
- pytest：102 passed、2 skipped、4 subtests passed。
- PostgreSQL 併發整合測試因未設定專用 `_test` DB 而 skipped；未在本機 Docker Demo DB 執行 reset。

合併回本機專案後，請依 `DEMO_DEPLOYMENT.zh-TW.md`：

1. 在既有 `.env.demo` 補上 Showcase／Viewer username 與 rate limit 設定。
2. 重建並啟動 Demo API，讓 migration 套用。
3. 執行 `seed-demo`。
4. 執行 `create-showcase-admin` 與 `create-viewer-admin`。
5. 執行 `reset-demo-data --confirm-demo-reset`。
6. 用一鍵登入與 `/auth/me` 驗證 Showcase／Viewer。
