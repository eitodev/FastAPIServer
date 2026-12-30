# 公開 Demo 部署 Runbook

把共用展示 Demo 部署到一台公開主機（以 2 GB RAM 的 Lightsail 為假設）的操作手冊。架構：

```text
訪客 ──HTTPS──> frontend (Caddy, 80/443) ──/api/*, /health──> api:8000 ──> db:5432
                     │  SPA 靜態檔 + SPA fallback        （compose 內部網路 172.28.0.0/24）
```

- 對外只開 frontend 的 80/443。`db`、`api` 不 publish 任何 host port。
- 語意維持 `APP_ENV=demo`、`DEMO_MODE=true`（由 `compose.demo.yaml` 繼承），這是公開展示環境，不是切換成 production。
- `compose.public.yaml` 是 `compose.demo.yaml` 的 override，兩者一起用：

  ```bash
  docker compose --env-file .env.demo -f compose.demo.yaml -f compose.public.yaml up -d --build
  ```

  下文把這串指令縮寫為 `dc`，實際操作時請展開，或先 `alias dc='docker compose --env-file .env.demo -f compose.demo.yaml -f compose.public.yaml'`。

## 1. 主機前置條件

- Linux 主機（Ubuntu 22.04+ 假設），至少 2 GB RAM。
- Docker Engine + Compose plugin，**Compose 必須 v2.24 以上**。`compose.public.yaml` 用 `ports: !override []` 移除 `compose.demo.yaml` 繼承來的 db/api port mapping；舊版 Compose 沒有這個 tag，會把 port list 合併（append）而不是取代，db/api 就會繼續對 host 開放。確認版本：

  ```bash
  docker --version
  docker compose version   # 需 >= v2.24
  ```

- 防火牆（Lightsail 網路設定 + 主機 ufw 若有啟用）：
  - 對外開放：80、443（Caddy 自動 HTTPS 需要 80 做 ACME 驗證與轉址）。
  - SSH（22）只允許自己的 IP，不要對全世界開放。
  - 不要開放 5432、5433、8000、8001；公開部署下這幾個 port 本來就沒有 publish，防火牆是第二層。
- 固定子網 `172.28.0.0/24`：若主機上已有其他 Docker network 或路由佔用這個網段，`up` 會因 pool overlap 失敗。先檢查 `docker network ls` 與 `ip route`；有衝突就改 `compose.public.yaml` 最上方 `x-demo-network-cidr` 這一個值，子網與 api 的 `TRUSTED_PROXY_IPS` 會一起跟著改（兩者共用同一個 YAML anchor）。
  - 為什麼信任整個子網：api 沒有 publish port，能直連 api 的只有同網路的 db/api/frontend 三個容器；公開訪客只能經 Caddy 進來，`X-Forwarded-For` 由 Caddy 設定，訪客無法繞過 Caddy 直接偽造。登入限流因此能拿到真實訪客 IP。
- 若這台主機先前用純 `compose.demo.yaml` 跑過（network 已用隨機子網建立），第一次切到公開部署前先 `docker compose --env-file .env.demo -f compose.demo.yaml down`（**不要加 `-v`**，volume 要保留），再用公開指令 `up`，讓 network 以固定子網重建。

## 2. 取得程式碼（sibling layout）

前後端兩個 repo 必須並排 clone，`compose.public.yaml` 的 frontend build context 是 `../GameManagementFrontend`：

```bash
sudo mkdir -p /opt/game-demo && sudo chown "$USER" /opt/game-demo
cd /opt/game-demo
git clone https://github.com/legeous113101/FastAPIServer.git
git clone https://github.com/legeous113101/GameManagementFrontend.git
cd FastAPIServer
```

目錄形狀：

```text
/opt/game-demo/
├── FastAPIServer/          # 本 repo，.env.demo 放在這裡
└── GameManagementFrontend/ # 前端 repo，Caddy 映像由此 build
```

## 3. 產生全新 secret 與 .env.demo

公開主機上的 `.env.demo` 必須用**全新產生**的 secret，不要沿用本機開發用過的值（本機值曾出現在截圖等場合，一律視為已曝光）。secret 只存在主機上，永遠不 commit、不貼到聊天或文件。

```bash
cd /opt/game-demo/FastAPIServer
cp .env.demo.example .env.demo
openssl rand -hex 32   # 產生一組，填入 DEMO_POSTGRES_PASSWORD
openssl rand -hex 32   # 再產生一組，填入 JWT_SECRET_KEY
```

編輯 `.env.demo`：

- `DEMO_POSTGRES_PASSWORD`、`JWT_SECRET_KEY`：換成上面產生的隨機值。留著範例 placeholder 會被 API 啟動檢查拒絕（fail fast），這是刻意的。
- `DOMAIN`：改成公開主機名稱（例如 `demo.example.com` 的位置填自己的網域）。這不是 secret，只是 Caddy 申請憑證與提供 HTTPS 用的 hostname。
- `TRUSTED_PROXY_IPS`：保持空白即可，`compose.public.yaml` 會設定為固定子網並覆寫這裡的值。
- 其餘（展示帳號名稱、限流數字）維持範例值即可。

```bash
chmod 600 .env.demo
```

DNS：把 `DOMAIN` 的 A record（IPv6 有用才加 AAAA）指向主機公開 IP，等解析生效（`dig +short <DOMAIN>` 能查到主機 IP）再啟動，否則 Caddy 申請憑證會失敗。

## 4. 首次部署與帳號建立順序

```bash
dc up -d --build
dc ps        # db / api / frontend 應為 healthy（frontend 剛申請憑證時稍等）
```

依序建立資料與帳號（順序不要顛倒；互動式指令會要求輸入 email 與密碼，密碼至少 12 字元）：

```bash
# 1. Demo 角色、Permission、合成目錄
dc exec api python -m app.cli seed-demo

# 2. 受保護的一鍵登入展示帳號（username 必須與 .env.demo 設定一致）
dc exec api python -m app.cli create-showcase-admin
dc exec api python -m app.cli create-viewer-admin

# 3. 自己的 Super Admin（不公開帳密，只供管理；不要用 showcase/viewer 當管理帳號）
dc exec api python -m app.cli create-admin
dc exec api python -m app.cli seed-rbac
dc exec api python -m app.cli bootstrap-super-admin <你的 username>

# 4. 產生乾淨展示資料（60 位合成玩家）
dc exec api python -m app.cli reset-demo-data --confirm-demo-reset
```

注意：

- `create-admin` 建立的是一般管理員，`bootstrap-super-admin` 才賦予 Super Admin；Super Admin 不能經 HTTP API 指派。
- 帳號已存在時不要重複建立，指令會報錯，這是預期行為。
- Showcase/Viewer 的密碼只用於帳號保護，訪客走一鍵登入，前端不需要也不應保存這些密碼。

## 5. 每日重置（systemd timer）

`deploy/reset-demo.sh` 會執行 `reset-demo-data --confirm-demo-reset` 並做 API health check；有 flock 防重疊、log 只記時間與成敗、不印 secret，失敗回傳 nonzero。timer 每天 **04:00（Asia/Taipei）** 觸發，`Persistent=true` 表示主機在該時間關機的話，開機後補跑一次。

安裝（路徑不是 `/opt/game-demo/FastAPIServer` 時，先改 unit 裡的 `User`、`WorkingDirectory`、`Environment`、`ExecStart` 三處路徑；執行使用者需能跑 docker compose，即在 docker group 內）：

```bash
chmod +x deploy/reset-demo.sh deploy/backup.sh
sudo cp deploy/systemd/game-demo-reset.service /etc/systemd/system/
sudo cp deploy/systemd/game-demo-reset.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now game-demo-reset.timer
systemctl list-timers game-demo-reset.timer   # 確認下次觸發時間
```

手動驗證一次重置（會清掉目前訪客資料，挑沒人用的時間）：

```bash
sudo systemctl start game-demo-reset.service
systemctl status game-demo-reset.service      # 應為 success
journalctl -u game-demo-reset.service -n 20   # 只應看到時間與成敗訊息
```

也可以不經 systemd 直接跑：`bash deploy/reset-demo.sh`。

## 6. 更新與回滾

更新（前後端都拉到目標 commit 後重 build）：

```bash
cd /opt/game-demo/FastAPIServer && git pull
cd /opt/game-demo/GameManagementFrontend && git pull
cd /opt/game-demo/FastAPIServer
dc up -d --build
dc ps
```

- API 容器啟動時會先跑 `alembic upgrade head` 才啟動 Uvicorn；migration 失敗時 api 不會 healthy，先看 `dc logs api`。
- 更新前先做一次備份（下一節），尤其是有 migration 的版本。

回滾：兩個 repo 都 checkout 回上一個已知良好的 commit，再重新 `up -d --build`：

```bash
cd /opt/game-demo/FastAPIServer && git checkout <上一個 commit>
cd /opt/game-demo/GameManagementFrontend && git checkout <上一個 commit>
cd /opt/game-demo/FastAPIServer
dc up -d --build
```

注意：程式碼回滾不會自動回滾資料庫 migration。若新版 migration 已套用且與舊版程式不相容，用備份還原資料庫（下一節），或先確認該 migration 是向下相容的再回滾程式。

## 7. 備份與還原

三層備份，缺一不可：

1. **資料庫 dump**：

   ```bash
   bash deploy/backup.sh
   ```

   產生 `backups/game-demo-<時間>.sql.gz`（已 gitignore，權限 600），自動刪除 14 天前的 dump（`GAME_DEMO_BACKUP_RETENTION_DAYS` 可調整）。定期把 dump 複製到主機以外的地方（自己的電腦或物件儲存）；只存在同一顆硬碟的備份不算備份。

2. **`.env.demo` 安全副本**：secret 遺失等於 DB 密碼與 JWT 全失。把 `.env.demo` 用 `scp` 複製到自己的電腦並存進密碼管理器或加密位置，權限維持 600，**不要** commit、不要放進公開雲端硬碟資料夾：

   ```bash
   scp <user>@<host>:/opt/game-demo/FastAPIServer/.env.demo ~/game-demo-env-backup
   chmod 600 ~/game-demo-env-backup
   ```

3. **Lightsail snapshot**：在 Lightsail 主控台對 instance 建立 snapshot（或開啟自動 snapshot），涵蓋整台主機，作為災難還原的最後手段。snapshot 含 `.env.demo` 與 Caddy 憑證，不要分享給他人。

還原資料庫（會覆蓋目前 demo 資料，先確認 dump 時間點）：

```bash
gunzip -c backups/game-demo-<時間>.sql.gz | \
  dc exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
dc exec api python -m app.cli reset-demo-data --confirm-demo-reset  # 視需要回到乾淨基準
```

Caddy 憑證存在 `caddy_data` volume；重建容器不會遺失，但 `dc down -v` 會連 DB volume 一起刪掉，**不要**把 `down -v` 當一般操作。

## 8. Log 與日常檢查

- 每個 service 都有 json-file log rotation（單檔 10 MB、保留 3 份），不會塞爆磁碟。
- 看 log：`dc logs -f api`、`dc logs --tail=100 frontend`（不要把含 secret 的輸出貼到公開場合；正常 log 不應出現 secret）。
- 狀態：`dc ps` 看 health；主機層面 `df -h`、`free -m`。容器記憶體上限：db 512 MB、api 512 MB、frontend 256 MB（合計 1280 MB，2 GB 主機留給 OS 與 build 的餘裕）。
- 重置紀錄：`journalctl -u game-demo-reset.service`。

## 9. 驗收清單

部署或大更新後逐項確認：

- [ ] `https://<DOMAIN>` 開得起來，憑證有效、無警告；`http://<DOMAIN>` 自動轉址 HTTPS。
- [ ] Showcase 一鍵登入成功，進得去主要功能（玩家、目錄、資產、管理員、角色、稽核、營運筆記）。
- [ ] Viewer 一鍵登入成功，寫入操作被拒絕（低權限差異看得出來）。
- [ ] SPA 深連結：直接開或重新整理 `https://<DOMAIN>/players` 不會 404（SPA fallback 正常）。
- [ ] CRUD 抽測：建立玩家、發放貨幣/道具、修改目錄，重新整理後資料還在。
- [ ] 系統預置保護：種子玩家/目錄/展示帳號不可被訪客刪除或修改，按了有明確說明。
- [ ] 手機瀏覽器開站：版面可用、一鍵登入正常。
- [ ] 手動跑一次 `bash deploy/reset-demo.sh`：訪客建立的資料被清掉，回到 60 位合成玩家，Showcase/Viewer 仍可一鍵登入。
- [ ] `https://<DOMAIN>/health` 回 200；`dc ps` 三個 service 都 healthy。
- [ ] 從外部掃不到 5432/5433/8000/8001（例如在自己電腦 `nc -vz <DOMAIN> 8001` 應連不上），SSH 只允許自己的 IP。
- [ ] `systemctl list-timers game-demo-reset.timer` 顯示下次 04:00（Asia/Taipei）觸發。

## 疑難排解速查

| 症狀 | 先查 |
| --- | --- |
| Caddy 一直申請不到憑證 | DNS 是否指向主機、80/443 是否被防火牆擋、`DOMAIN` 是否填對；看 `dc logs frontend` |
| `up` 報 pool overlap / subnet 衝突 | 改 `compose.public.yaml` 的 `x-demo-network-cidr`（見第 1 節） |
| api 起不來、log 提到 placeholder | `.env.demo` 的 secret 還是範例值，換成隨機值後 `dc up -d` |
| 登入限流把所有人算同一個 IP | 確認用的是公開指令（含 `compose.public.yaml`），`TRUSTED_PROXY_IPS` 才會被設定 |
| 前端 build 找不到 context | 兩個 repo 是否並排 clone（第 2 節的 sibling layout） |
