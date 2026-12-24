# Dune 跨機部署 SOP（RTX 4050 筆電 ↔ RTX 5060 Ti 桌機）

適用：Dune Core 0.1.0 與其 Skills、Adapters 在兩台主機之間每週切換主要工作機時的部署、核對、異常恢復。
配套文件：[每週切換 Checklist](CROSS-MACHINE-WEEKLY-CHECKLIST.md)。可執行工具：[tools/deploy/Invoke-CrossMachineCheck.ps1](tools/deploy/Invoke-CrossMachineCheck.ps1)。

原則（與既有授權一致）：

- Non-blocking Development / Blocking Acceptance：一台離線時，另一台仍可完成可安全執行的工作；離線那台的驗證標記 **NOT RUN**，不得算作通過。
- 不因 SSH 無法連線推定配置失效；不得擅自重建 SSH 金鑰或修改網路配置。
- 不得因來源主機離線而推定既有 Lease 已釋放。
- 日常切換只做差異檢查；只有發現版本或配置漂移時才做深入盤點（`-Deep`）。
- 會改動使用者 hook 設定、已安裝 Core、OB-SF 或其他專案工作樹的步驟，逐次需 HH 授權（見 [AGENTS.md](AGENTS.md)）。

---

## 1. 主機環境與 SSH 配置

| 項目 | RTX 4050 筆電（本機） | RTX 5060 Ti 桌機 |
| --- | --- | --- |
| GPU | NVIDIA GeForce RTX 4050 Laptop GPU（另有 Intel UHD 核顯） | RTX 5060 Ti |
| CPU / 記憶體 | Intel Core i7-13620H，約 48 GB | 依該機盤點填寫 |
| 作業系統 | Windows 11 Home 10.0.26100 | Windows 主機，Dune 工作在 WSL（Ubuntu-24.04）內 |
| PowerShell | 7.7.1（`pwsh`） | 依該機盤點填寫（WSL 內需另確認 `pwsh` 是否安裝） |
| Python | 3.12.10（`C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe`） | 依該機盤點填寫 |
| Git | 2.51.0.windows.1 | 依該機盤點填寫 |
| OpenSSH | OpenSSH_for_Windows_10.4p1（`C:\Program Files\OpenSSH\ssh.exe`） | 依該機盤點填寫 |
| Repo 位置 | `D:\Dune-Agent-Hooks` | 依該機盤點填寫（WSL 內路徑與 Windows 側路徑不同） |
| Dune home | `%USERPROFILE%\.dune-hooks`（已有 `installation.json`、`releases/`、`backups/`、`approvals.json`） | 依該機盤點填寫 |
| `dune` 指令 | **不在 PATH**（`dune-agent-hooks` 未以 pip 安裝；使用者 Scripts 目錄不在 PATH） | 依該機盤點填寫 |

### SSH 配置（僅記錄結構，不記錄位址與金鑰路徑）

- 筆電的 SSH 設定檔含 `github.com`（經 443 埠的 `ssh.github.com`）與一個指向桌機 WSL 的 Host 別名。該別名以 ProxyCommand 經桌機 Windows 端的 OpenSSH 跳到 WSL 的 `nc`，再連到 WSL 的 sshd。
- 桌機位址、金鑰檔名與使用者名稱只保存在操作者的本機筆記，**不寫入本 repo**（由 `tests/test_cross_machine_deploy.py` 檢查）。
- 目前狀態：桌機已斷電，**無法連線**。這不代表 SSH 配置失效。在桌機開機並由 HH 確認前，所有遠端項目標記 **NOT RUN**。
- 已知待確認：桌機 Dune home 位於 WSL 還是 Windows 側，決定遠端 lease 檔的路徑。預設值為 `~/.dune-hooks/deploy-lease.json`（Linux 側），需在雙機驗證時以 `-RemoteLeasePath` 校正。

---

## 2. 一次性初始化（每台主機各做一次）

1. 確認 `main` 為部署來源：`git -C <repo> rev-parse main` 與 `origin/main` 一致；工作樹乾淨。
2. 確認 PowerShell 7、Python 3.11+、Git、OpenSSH 皆可於 `pwsh` 中呼叫（只讀）。
3. 以 `tools/Install-Dune.ps1 -CheckOnly` 查看 Python、Scripts 目錄與 PATH 狀態（只讀，不改 PATH）。
4. 若要讓 `dune` 指令可用：先取得 HH 授權，再執行
   `tools/Install-Dune.ps1 -AddToPath`（只寫使用者 PATH，開新終端後生效）。未授權前不執行。
5. 建立本機 Dune home（若不存在）：由既有安裝流程建立，不手動建立 `releases/`。
6. 執行一次完整盤點：`pwsh -File tools/deploy/Invoke-CrossMachineCheck.ps1 -Deep -Json`，把輸出存為本機實測紀錄（不要把路徑與位址放進 repo）。
7. 確認雙機 lease 檔路徑（見 §5），記錄到本機筆記。

---

## 3. 每週例行切換（日常只做差異檢查）

完整逐步清單見 [Checklist](CROSS-MACHINE-WEEKLY-CHECKLIST.md)。摘要：

1. **GitHub main 版本確認**：`git fetch origin main`（需網路；離線則跳過並標記 NOT RUN），比對 `main` 與 `origin/main`。
2. **差異檢查（只讀，自動化入口）**：

   ```powershell
   pwsh -NoProfile -File tools/deploy/Invoke-WeeklySwitch.ps1 -RemoteAlias <桌機別名> -RemoteRepo <桌機 repo 路徑>
   ```

   此入口先執行一次差異檢查；只有 `DRIFT`（exit 2）才自動加上 `-Deep` 重跑。`BLOCKED`（exit 3）不升級，直接停止。整個流程不寫入任何檔案。

   - `verdict=OK`（exit 0）：可進行 §3 第 5 步。
   - `verdict=DRIFT`（exit 2）：已附深入盤點結果，依 §4.2 處理，不直接部署。
   - `verdict=BLOCKED`（exit 3）：本機 lease 記錄為他機持有或無法解讀，停止，回報 HH。
3. **Dune Core 版本檢查**：比對 `refs.mainCore`（local main 上 `src/dune_hooks/core.py` 的 SHA-256）與每個 `installed[].folderSha`。`refs.worktreeCore` 與 `refs.mainCore` 不同也是漂移。
4. **PATH 與實際執行檔一致性**：`path.duneCommands` 應恰好一個來源，且 `path.scriptsOnPath=true`。`dune` 不在 PATH 時，以 `python -m dune_hooks.cli --version`（需 `PYTHONPATH=src`）作為替代，並記錄為 PATH 漂移。
5. **Skills 與 Adapters 同步**：Skills 來源是 repo `skills/`，以「同一 commit 且工作樹乾淨」判定同步；Adapters（`.dune-hook.json`）以各專案 `git status` 與 `dune policy inspect` 確認。
6. **專案配置及相容性檢查**：`-Deep` 會對 `installation.json` 中每個註冊專案執行只讀的 `policy compat`。只有 `deep[].status=PASS` 才算通過（exit 0、JSON 有效、`writes=none`、`approvalGranted=false`、已登記的 Core 為 `verified`）。其他狀態一律列為漂移。
7. **Single Writer / Lease 核對**：見 §5。
8. **Smoke Test**：見 §7。
9. 只有在 1–8 皆通過、且 HH 授權本次切換後，才進行安裝或更新（`tools/Install-Dune.ps1`、`dune update`）。安裝後重跑 §7。

---

### 3.1 輸出欄位契約（`-Json`，與實際輸出一致）

`Invoke-WeeklySwitch.ps1 -Json` 保留檢查腳本的完整輸出，只額外加上 `escalated`、`writes`、`wrapper`。驗收時以下欄位必須存在；`tests/test_cross_machine_deploy.py` 會比對本節與實際輸出。

| 欄位 | 意義 |
| --- | --- |
| `verdict` | `OK`、`DRIFT`、`BLOCKED` |
| `refs.head`、`refs.localMain`、`refs.originMain`、`refs.worktreeDirty` | 工作樹與 Git 各 ref，分別列出；`originMain` 未找到時為說明字串（不 fetch） |
| `refs.worktreeCore`、`refs.mainCore` | 工作樹與 local main 的 `core.py` SHA-256 |
| `installed[].folderSha`、`installed[].intact`、`installed[].matchesMainCore` | 已安裝 Core：目錄名、hash 驗證、是否與 main 相同 |
| `smoke.exit`、`smoke.version` | 只對 `intact=true` 的 Core 執行 `--version` |
| `path.duneCommands`、`path.scriptsOnPath` | PATH 解析與使用者 Scripts 目錄 |
| `lease.decision`、`lease.local`、`lease.remote` | Lease 僅為觀察；`decision` 為 `INVALID-EVIDENCE`、`HELD-BY-OTHER`、`HELD-BY-THIS`、`UNVERIFIED`、`UNCONFIGURED`、`NO-OWNERSHIP-SOURCE` |
| `lease.eligibleForWrite` | 恆為 `false`。沒有任何維護者寫入 `deploy-lease.json`，缺檔或 RELEASED 都不代表可寫入 |
| `remote.state`、`remote.evidence` | `UNCONFIGURED`、`UNREACHABLE`（evidence `NOT-RUN`）、`OK`；evidence 為 `VALID` 或 `INVALID` |
| `deep[].project`、`deep[].status` | 僅 `-Deep`。`PASS` 才是通過；其餘為 `NOT-RUN`、`EXIT-NONZERO`、`PARSE-FAILED`、`CONTRACT-VIOLATION`、`CORE-NOT-LISTED`、`CORE-MISMATCH`、`UNREGISTERED`（資訊） |
| `escalated` | 由 DRIFT 觸發了 `-Deep` 時為 `true` |
| `writes` | 恆為 `none` |

判定規則：無效證據（`INVALID-EVIDENCE`，包括遠端 HEAD 格式錯誤、Lease 空白、讀取失敗、非普通檔案、回應結構異常）一律 `BLOCKED`，絕不算成功。遠端離線（`UNREACHABLE`）為 `NOT-RUN`，不阻塞。

## 4. 異常處理及回滾

### 4.1 來源主機離線

- 本機仍可執行 §3 的 1–4、6–8（只讀與本機寫入）。
- 桌機項目（`remote.*`、`lease.remote`）標記 **NOT RUN**，不得寫成通過。
- Lease 狀態為 `UNVERIFIED`：不得視為 `FREE`。本 PR 不提供取得或釋放 Lease 的寫入指令；是否接管由 HH 另行決定。
- 詳細步驟見 §6。

### 4.2 版本或配置漂移

1. 停止部署，保留 `-Json` 輸出（失敗證據不可刪）。
2. 執行深入盤點：`pwsh -File tools/deploy/Invoke-CrossMachineCheck.ps1 -Deep -Json`。
3. 逐項記錄漂移來源：工作樹髒（`git status --porcelain`）、HEAD 非 main、已安裝 Core 與 main 不同、PATH 解析數不為 1。
4. 只修正可證明的漂移：`git` 漂移先回到 main（需 HH 授權）；不手動改 `releases/` 內容。
5. 漂移處理完成後重跑 §3 第 2 步；仍有漂移則不部署，寫入待辦。

### 4.3 回滾

- 安裝前的 Dune home 備份存在於 `backups/<時間戳>/`。以既有 `dune restore` 回到上一個備份（先以 `dune restore --help` 確認參數；必須 HH 授權）。
- 若安裝失敗且無備份：不得手動刪除 `releases/`；保留現場，停止並回報。
- 回滾後重跑 §7 Smoke Test，並以 `-Json` 保存結果。
- 回滾不會更動 lease；lease 另依 §5 處理。

### 4.4 Lease 或 PATH 出錯

- Lease 解讀失敗（`UNREADABLE`）：不要刪檔猜測。保留檔案，回報 HH。
- PATH 解析為多個 `dune`：以 `Get-Command dune -All` 列出來源，決定保留哪一個前不得部署。

---

## 5. Single Writer 與 Lease（唯讀查詢）

- Lease 的目的：防止兩個 Agent 同時寫入**同一資源**（例如同一個 Dune home 或同一次安裝），不是限制整個專案只能有一個 Agent 工作。
- 本 PR 只做唯讀查詢：腳本讀取本機 `DuneHome\deploy-lease.json`，以及（若有 `-RemoteAlias`）對端的同名檔案，並判定狀態。**不提供**取得、釋放或覆寫 Lease 的指令。Agent Ownership 與 Legacy Relay 由其他工作另行處理，不在本 SOP 內。
- 狀態（由腳本判定）：

| 狀態 | 意義 | 結果 |
| --- | --- | --- |
| `FREE` | 兩端皆可讀，且皆為 ABSENT 或 RELEASED | 可進行部署前置作業 |
| `HELD-BY-THIS` | 任一端記錄由本機持有 | 可續作 |
| `HELD-BY-OTHER` | 任一端記錄由他機持有 | **BLOCKED**（exit 3） |
| `UNREADABLE` | 記錄存在但無法解讀 | **BLOCKED**（exit 3），不得猜測 |
| `UNVERIFIED` | 對端離線、未設定、或回應不完整，無法證明狀態 | 不阻塞唯讀檢查；不得視為 `FREE`，部署前需 HH 決定 |

- **遠端回應不完整（缺少結束標記）時，判為 `INCOMPLETE`，不得判為 `ABSENT`。** 只有完整回應（含 `---END---`）且內容為 `__ABSENT__` 才是 `ABSENT`。
- **來源主機離線時，不得推定其 Lease 已釋放。**
- 若需要寫入或接管 Lease，須另案、另獲 HH 授權，不屬於本 PR。

---

## 6. 來源主機離線時的獨立部署

適用：桌機未開機、無法 SSH，但 HH 要求本週仍部署。

1. 執行 `Invoke-CrossMachineCheck.ps1`（不帶 `-RemoteAlias`，或帶入但回報 UNREACHABLE）。
2. 確認本機 `verdict` 不是 `BLOCKED`；遠端項目保持 NOT RUN。
3. Lease 為 `UNVERIFIED` 時，請 HH 明確決定是否在此情況下部署。本 PR 不提供接管或取得 Lease 的指令；若 HH 決定部署，需另行授權的流程處理 Lease 記錄。
4. 本機部署與 §7 Smoke Test 完成後，在桌機上線時先執行 §3 差異檢查。
5. 所有桌機項目保留為 **NOT RUN**，列入 §8。

---

## 7. Smoke Test

依序執行，每步記錄 exit code 與關鍵輸出：

1. `git -C <repo> status --porcelain` 為空。
2. `pwsh -NoProfile -File tools/deploy/Invoke-CrossMachineCheck.ps1 -Json`：`smoke.exit=0`、`smoke.version` 為目前 Core 版本（0.1.0）。
3. 已安裝 Core 只讀執行：`python -I -X utf8 <installed core.py> --version`。
4. 本 repo 測試（只讀）：`python -X utf8 -m unittest discover -s tests -p "test_*.py"`，至少包含 `tests/test_cross_machine_deploy.py`。
5. 遠端 smoke：桌機可達時重跑 1–4；不可達時標記 NOT RUN。

---

## 8. 待雙機連線驗證項目

下列項目在本機已有腳本與測試，但需要桌機上線後才能驗收（目前全部 **NOT RUN**）：

- [ ] 桌機 `-RemoteAlias` 連線成功，`remote.state=OK`，且可讀到桌機 HEAD。
- [ ] 桌機 lease 檔的實際路徑（WSL 或 Windows 側）確定，`-RemoteLeasePath` 校正。
- [ ] 桌機 `repo` 與本機 `main` 同 SHA；桌機 Core SHA 與本機一致。
- [ ] 桌機 `dune` 指令 PATH 與 Scripts 目錄一致性（只讀檢查）。
- [ ] 雙向 lease 互斥：本機取得後，桌機檢查結果為 `HELD-BY-OTHER`（BLOCKED），反之亦然。
- [ ] 桌機離線情境下，本機 `UNVERIFIED` 行為與 §6 一致。
- [ ] 桌機 WSL 內的 `pwsh` 與 Python 版本（若要在 WSL 執行腳本）。
- [ ] 桌機 `-Deep` 盤點，與 `dune policy compat` 結果。

---

## 9. 本機實測紀錄

環境：筆電（本機）。分支 `codex/portable-core`，PR #24。桌機（5060 Ti）**NOT RUN**。

| 項目 | 結果 | 證據 |
| --- | --- | --- |
| 跨機測試模組 `tests.test_cross_machine_deploy` | 42/42 OK | 含 fake ssh 負向控制、compat 狀態、欄位契約、回滾演練 |
| 完整 regression `python -X utf8 -m unittest discover -s tests -p "test_*.py"` | 816 tests OK | 本機執行 |
| 回滾演練 `tools/deploy/rollback_rehearsal.py` | passed，8 項檢查全數為真；正式 Dune home 前後未改變 | `.local/rehearsal-final/rehearsal.json` |
| 唯讀檢查 `Invoke-WeeklySwitch.ps1`（本機，無對端） | DRIFT（exit 2）；lease 觀察為 `NO-OWNERSHIP-SOURCE`；remote NOT-RUN | 漂移：工作樹髒、HEAD 與 local main 不同、local main 與 origin/main 不同、已安裝 Core 與 main 不同、`dune` 不在 PATH |
| 已安裝 Core 的 `policy compat`（`--project` 逐一註冊） | `D:\PUB-tool` 為 PASS | `deep[].status` |

未解決項目：local main 落後於 origin/main；已安裝 Core 與 main 不同；`dune` 不在 PATH；桌機 NOT RUN。
