# Dune 跨機部署 SOP（RTX 4050 筆電 ↔ RTX 5060 Ti 桌機）

適用：Dune Core 與其 Skills、Adapters 在兩台主機之間每週切換主要工作機時的部署、核對、異常恢復。
配套文件：[每週切換 Checklist](CROSS-MACHINE-WEEKLY-CHECKLIST.md)、[正式部署預檢與回滾](RTX4050-FORMAL-DEPLOY-PREFLIGHT.md)。
可執行工具：[tools/deploy/Invoke-WeeklySwitch.ps1](tools/deploy/Invoke-WeeklySwitch.ps1)（入口）與 [tools/deploy/Invoke-CrossMachineCheck.ps1](tools/deploy/Invoke-CrossMachineCheck.ps1)（檢查）。

原則（與既有授權一致）：

- Non-blocking Development / Blocking Acceptance：一台離線時，另一台仍可完成可安全執行的工作；離線那台的驗證標記 **NOT RUN**，不得算作通過。
- 不因 SSH 無法連線推定配置失效；不得擅自重建 SSH 金鑰或修改網路配置。
- 不得因來源主機離線而推定既有 Lease 已釋放。
- 日常切換只做差異檢查；只有發現版本或配置漂移時才做深入盤點（`-Deep`）。
- 會改動使用者 hook 設定、已安裝 Core、OB-SF 或其他專案工作樹的步驟，逐次需 HH 授權（見 [AGENTS.md](AGENTS.md)）。

---

## 0. 平台與適用範圍

### 部分複製與必要 Git 物件

在原有工具來源與版本預檢後，對每個目標工作樹執行唯讀的
`dune diagnose --project <root>` 和 `dune check --project <root>`。
依賴暫存區時另驗證 staged 模式。Partial Clone 設定只提供線索，必要物件在本機齊全即可繼續。
無法判定 Git 狀態或缺少必要物件時，該範圍的治理檢查仍未完成，暫停部署。
請擁有者先保全工作、核對來源，再另行授權補齊歷史或準備完整 Clone，重跑原檢查。
Stop 和 CLI 不會自行下載。新工作樹仍需獨立信任及核准，不搬移既有核准。

- **僅支援 Windows + PowerShell 7（`pwsh`）。** 工具在非 Windows 上以 exit 4 拒絕執行，不會給出部分結果。
- 桌機若要以 WSL 執行，需另案設計並另行驗證；本 SOP 不涵蓋 WSL 內執行。
- Python 只用於 Core 與 `rollback_rehearsal.py`，以 `-I -B -X utf8` 執行，不讀取工作目錄中的程式。

---

## 1. 主機環境與 SSH 配置

| 項目 | RTX 4050 筆電（本機） | RTX 5060 Ti 桌機 |
| --- | --- | --- |
| GPU | NVIDIA GeForce RTX 4050 Laptop GPU（另有 Intel UHD 核顯） | RTX 5060 Ti |
| 作業系統 | Windows 11 Home 10.0.26100 | 依該機盤點填寫 |
| PowerShell | 7.7.1（`pwsh`） | 依該機盤點填寫 |
| Python | 3.12.10 | 依該機盤點填寫 |
| Git | 2.51.0.windows.1 | 依該機盤點填寫 |
| OpenSSH | 系統 `ssh.exe`（必須是 `.exe`，不接受 `.cmd` 或 shim） | 依該機盤點填寫 |
| Repo 位置 | `D:\Dune-Agent-Hooks` | 依該機盤點填寫 |
| Dune home | `%USERPROFILE%\.dune-hooks` | 依該機盤點填寫 |
| `dune` 指令 | 目前**不在 PATH** | 依該機盤點填寫 |

### SSH 配置（只記錄結構，不記錄位址與金鑰路徑）

- 桌機位址、金鑰檔名與使用者名稱只保存在操作者的本機筆記，**不寫入本 repo**（由 `tests/test_cross_machine_deploy.py` 檢查）。
- 檢查腳本對遠端使用固定的安全選項：`BatchMode=yes`、`StrictHostKeyChecking=yes`、`UpdateHostKeys=no`、`ControlMaster=no`、`ControlPath=none`、`PermitLocalCommand=no`、`ForwardAgent=no`，並設定連線逾時與 `ServerAlive*`。
- 首次連線的主機金鑰信任是一次性的人工初始化步驟（由 HH 在終端機完成），腳本不會接受未知主機金鑰。
- 表格為歷史基線。每次以 HH 設備清冊、機器指紋及 GPU 重核。無法連線時遠端項目維持 NOT RUN。SSH 可達與 WSL 盤點都不能證明 Windows 原生 Hook 已載入。
- 桌機 Dune home 位於 WSL 還是 Windows 側尚未確定；預設 `-RemoteLeasePath` 為 `~/.dune-hooks/deploy-lease.json`，雙機驗證時必須以實際路徑校正。

---

## 2. 一次性初始化（每台主機各做一次，需 HH 在終端機完成）

1. 確認 `main` 為部署來源，工作樹乾淨。
2. 由 HH 在終端機以 `ssh -o StrictHostKeyChecking=ask` 完成一次主機金鑰確認（腳本與 Agent 不執行此步）。
3. 確認 PowerShell 7、Python 3.11+、Git、`ssh.exe` 皆可由 `pwsh` 找到。
4. 執行一次完整盤點：`pwsh -NoProfile -File tools/deploy/Invoke-WeeklySwitch.ps1 -Json`，保存為本機紀錄（不放入 repo）。
5. 確認雙機 lease 檔路徑（見 §5），記錄到本機筆記。

---

## 3. 每週例行切換（日常只做差異檢查）

完整逐步清單見 [Checklist](CROSS-MACHINE-WEEKLY-CHECKLIST.md)。摘要：

1. **main 與 origin/main**：本工具不執行 `git fetch`，只讀取既有的 `refs/remotes/origin/main`。缺少時列為漂移並說明，不推定相同。需要最新值時由 HH 先在終端機 fetch。
2. **差異檢查（只讀，自動化入口）**：

   ```powershell
   pwsh -NoProfile -File tools/deploy/Invoke-WeeklySwitch.ps1 -RemoteAlias <桌機別名> -RemoteRepo <桌機 repo 路徑>
   ```

   入口先執行一次檢查；只有第一次為 `DRIFT`（exit 2）才自動加上 `-Deep` 重跑。`BLOCKED`（exit 3）不升級，直接停止。第一次的結果永遠保留在 `firstCheck`，不會被第二次覆蓋。最終 exit code 取兩次中最嚴重者。

   - `verdict=OK`（exit 0）：可進行第 3 步。
   - `verdict=DRIFT`（exit 2）：已附深入盤點，依 §4.2 處理，不直接部署。
   - `verdict=BLOCKED`（exit 3）：有無效證據、他機持有 Lease、Manifest 無效、只讀邊界被改動、或 Core 相容性為 INCOMPATIBLE。停止，回報 HH。
3. **Core 版本**：比對 `refs.mainCore` 與每個 `installed[].folderSha`。已安裝 Core 與 main 不同是**升級前的預期漂移**（不是部署前提），必須由 §7 的升級流程處理。
4. **PATH**：`path.duneCommands` 應恰好一個來源，且 `path.scriptsOnPath=true`。不在 PATH 時記為漂移，不以改寫 PATH 代替。
5. **Skills 與 Adapters**：Skills 以同一 commit 且工作樹乾淨判定同步；Adapters（`.dune-hook.json`）以各專案 `git status` 確認。
6. **相容性**：`-Deep` 對每個註冊專案執行 `policy compat`，只讀。只有 `deep[].status=PASS` 才算通過（見 §3.2）。
7. **Lease 觀察**：見 §5。
8. **Smoke Test**：見 §8。

### 3.1 輸出欄位（`-Json`，與實際輸出一致）

`Invoke-WeeklySwitch.ps1 -Json` 的最終物件包含檢查腳本的所有欄位，另加 `escalated`、`finalBasis`、`firstCheck`、`transitions`、`wrapper`（`dune-weekly-switch/3`）。

| 欄位 | 意義 |
| --- | --- |
| `verdict`、`exitCode`、`drift` | `OK`、`DRIFT`、`BLOCKED`；drift 為兩次檢查的聯集 |
| `refs.head`、`refs.localMain`、`refs.originMain`、`refs.worktreeDirty` | 各 ref 分別列出；`originMain` 未找到時為說明字串 |
| `refs.worktreeCore`、`refs.mainCore` | 工作樹與 local main 的 `core.py` SHA-256 |
| `trustSource` | 執行的程式只來自 `refs/heads/main`（`git archive` 匯出） |
| `installed[]` | 每個已安裝 Core：`intact`（目錄名等於檔案 SHA-256）、`matchesMainCore`、`trustedToExecute`、`trustReason` |
| `smoke[]` | 只對 `trustedToExecute=true` 的 Core 執行 `--version` |
| `manifest.state` | `VALID`、`EMPTY`、`INVALID`、`READ-FAILED`、`ABSENT` |
| `path` | `duneCommands`、`userScripts`、`scriptsOnPath` |
| `lease.decision`、`lease.local`、`lease.remote`、`lease.eligibleForWrite` | 觀察結果；`eligibleForWrite` 恆為 `false` |
| `remote.state`、`remote.evidence` | `UNCONFIGURED`、`OK`、`UNREACHABLE`、`TIMED-OUT`、`SSH-UNAVAILABLE`、`SSH-REFUSED`、`INVALID-RESPONSE`；evidence 為 `VALID`、`INVALID` 或 `NOT-RUN` |
| `readOnlyBoundary` | 只讀邊界的範圍、量測檔案數、`changed`、`unchanged`、排除項與無法量測項（見 §3.3） |
| `deep[]` | 僅 `-Deep`，每個註冊專案一列，附 `status` 與 `reason` |

git.exe 或深入檢查所需 tar.exe 缺失時回傳精簡 JSON，exit 3、BLOCKED、toolError、remote.evidence=NOT-RUN、readOnlyBoundary.unchanged=null，未量測不得視為通過。缺 Python 維持 DRIFT，無可用 SSH 時記為 SSH-UNAVAILABLE。工具僅取 PATH 上絕對位置的 exe，拒絕倉庫內、目前目錄及重新解析點。優先選取符合條件且位於 PATH 的系統 tar。明示 SSH 必須為同樣合格的絕對 exe。回滾演練以解析後的 Git 絕對路徑執行，拒絕倉庫或目前目錄的來源。工具目錄、檔案與主機仍需由管理者確認可信。

### 3.2 相容性狀態（`deep[].status`）

| 狀態 | 條件 | 判定 |
| --- | --- | --- |
| `PASS` | exit 0、JSON 有效、`writes=none`、`approvalGranted=false`、同 scope 與 sha 的 Core 為 `verified`，且 `predictedApproval=current` | 通過 |
| `REAPPROVAL-REQUIRED` | `predictedApproval` 為 `missing` 或 `stale` | 漂移；需 HH 在終端機執行 `dune approve`（見 §7.4） |
| `INCOMPATIBLE` | `predictedApproval` 以 `incompatible` 開頭 | **BLOCKED** |
| `UNVERIFIED` | `predictedApproval` 為 `unknown` 或 `unavailable` | 漂移 |
| `CORE-NOT-LISTED` | 相容性輸出中沒有同 scope 與同 sha 的 Core | 漂移 |
| `CORE-MISMATCH` | 列出但 `integrity` 不是 `verified` | 漂移 |
| `EXIT-NONZERO`、`PARSE-FAILED`、`CONTRACT-VIOLATION` | 執行失敗、輸出不是 JSON、或 `writes`／`approvalGranted` 不符 | 漂移 |
| `NOT-RUN` | 專案資料夾不存在，或可信來源無法匯出 | 漂移 |
| `NOT-COVERED` | 已登記的 Codex 專案（`guidance` 中的 `AGENTS.md`）。`-Deep` 的相容性檢查只涵蓋 Claude 專案 | 漂移；需以 `dune policy inspect` 另行確認 |
| `UNREGISTERED` | 倉庫根目錄未登記 | 僅資訊 |

輸出的 `coverage` 欄位明確記載此範圍：Claude 為 `policy compat`，Codex 為 `NOT-COVERED`。

相容性一律在從 `refs/heads/main` 匯出的程式碼上執行，工作樹中的程式不會被執行。

### 3.3 只讀邊界

檢查前後各量測一次：整個 Dune home、倉庫（排除 `.git\objects`、`node_modules` 與 `.agent-bridge`）、每個註冊專案的 `.claude\settings.local.json`、`.claude\settings.json`、`.codex\hooks.json`、`.dune-hook.json`、`.git\index`、`.git\HEAD`，專案 `CLAUDE.md`、預設全域 Hook 檔及使用者 `known_hosts`。任一項改變即 **BLOCKED**，並列出路徑。

- `.agent-bridge\` 是 agent-bridge 執行時的本機資料庫，未被 Git 追蹤，並列於 `.git\info\exclude`；它在工具執行期間由其他程序寫入，因此明確排除並在輸出的 `excludedRuntimeArtifacts` 中揭露。
- 檢查程序使用 `git --no-optional-locks -c core.fsmonitor=false`，Python 使用 `-B`，不會寫入 `.git`、專案設定或 Dune home。
- 臨時匯出位於 `%TEMP%` 之下，檢查結束時刪除。PowerShell 啟動快取位於邊界之外。
- 無法量測的項目列於 `unmeasured`：遠端的 SSH 控制通道與狀態，以及邊界之外的系統快取。

---

## 4. 異常處理

### 4.1 來源主機離線

- 本機仍可執行 §3 的第 1、3、4、5、7、8 步。
- 桌機項目（`remote.*`、`lease.remote`）標記 **NOT RUN**，不得寫成通過。
- Lease 為 `UNVERIFIED`：不得視為可寫入。是否在此情況下部署由 HH 決定（見 §6）。

### 4.2 版本或配置漂移

1. 停止部署，保留 `-Json` 輸出（失敗證據不可刪）。
2. 逐項記錄漂移來源：工作樹髒（`git status --porcelain`）、HEAD 非 main、已安裝 Core 與 main 不同、PATH 解析數不為 1、相容性狀態非 PASS。
3. 只修正可證明的漂移：Git 漂移需 HH 授權後才處理；不手動修改 `releases/` 內容。
4. 重跑 §3 第 2 步。唯一可進入 §7 的版本漂移是已登記且雜湊完整的舊 Core 與已核准 main 不同。需核對 local main、最新 origin/main、HEAD 和 HH 核准的完整 SHA 一致，逐項排除其他漂移並取得寫入授權。其他漂移停止並記錄，BLOCKED 無例外。

### 4.3 回滾

啟動器、直譯器、命令摘要或範圍不符，寫入越界、驗證失敗、遺失收據或無法恢復信任時，立即停止新 invocation，保全失敗紀錄並請 HH 決定是否還原。
**先關閉所有 Codex 與 Claude Code 對話及相關宿主，再次確認沒有 Hook、Writer、安裝、還原或 Recovery 在執行。**
舊版命令仍可能快取已消失的 Core。舊 Codex 可能反覆續行，Claude 可能直接結束。rc.4 的防護也不能處理直譯器消失。無法確認靜止、存在其他 pending 日誌或獨立變更時，停止並交 HH，不強制清鎖。

使用同一核准 CLI 的絕對路徑，核對原始 scope、home、restore.json、檔案與備份摘要。依安裝結果中的 rollback 參數，選定原範圍執行。單一全域例為 `dune restore --agent codex --global --home HOME --backup BACKUP`，專案例為 `dune restore --agent claude --project ROOT --home HOME --backup BACKUP`。曾指定 agent home 時照原值加上 `--agent-home DIR`。批次僅在現有清單與原批完全相同時能用 `--all`。
還原會帶回原 schema，若回到 1 視為失去 schema 2 舊版拒寫保護。保留既有權限及核准，核對全部登記、設定、CLI、Core、Proof、檔案摘要、回復日誌與殘留程序。先重新人工審查再開全新測試對話。還原失敗不得連續嘗試不同版本。

- 安裝前的 Dune home 備份存在於 `backups/<時間戳>/`（含 `restore.json` 日誌）。
- `dune restore <原範圍> --backup <備份目錄>` 會還原 `installation.json` 與其他被改動的檔案，**也會移除本次安裝新建立的 `releases/<新 Core sha>/`**（已於隔離演練中實際驗證，見 `rollback_rehearsal.py` 的 `upgrade.newReleaseExistsAfterRollback`）。
- 因此，回滾前須先把新 release 複製到 `.local`（不入 repo），作為失敗現場的證據。
- 不得手動刪除 `releases/`；若無備份可用，保留現場並停止。
- 回滾屬於寫入，需 HH 授權。回滾後重跑 §8 並保存結果。

### 4.4 Lease 或 PATH 出錯

- Lease 無法解讀（`INVALID-LEASE`、`READ-FAILED`、`NOT-REGULAR`、`DIR-UNAVAILABLE`）：不要刪檔猜測。保留檔案，回報 HH。
- PATH 解析為多個 `dune`：以 `Get-Command dune -All` 列出來源，決定保留哪一個前不得部署。

---

## 5. Single Writer 與 Lease（唯讀觀察）

- Lease 的目的：防止兩個 Agent 同時寫入**同一資源**（例如同一個 Dune home 或同一次安裝）。
- **沒有任何程式維護 `deploy-lease.json`。** 本工具只讀取本機 `DuneHome\deploy-lease.json` 與（若有 `-RemoteAlias`）對端同名檔案，並回報觀察結果。`lease.eligibleForWrite` 恆為 `false`，任何結果都不構成寫入資格。
- 本 PR 不提供取得、釋放或覆寫 Lease 的指令。Agent Ownership 與 Legacy Relay 不在本 SOP 內。

### 5.1 觀察狀態（`lease.local`、`lease.remote`）

| 狀態 | 來源與意義 | 結果 |
| --- | --- | --- |
| `ABSENT` | 檔案不存在（本機），或完整回應中為 `__ABSENT__`（對端） | 單端觀察，不構成資格 |
| `RELEASED` | 檔案為 `{"released": true}` | 單端觀察，不構成資格 |
| `HELD:<名稱>` | 檔案為 `{"holder": "<名稱>"}` | 依 §5.2 判定 |
| `INVALID-LEASE` | JSON 結構錯誤、同時有 `holder` 與 `released`、或名稱不合法 | **INVALID-EVIDENCE**（BLOCKED） |
| `NOT-REGULAR` | 路徑是目錄或符號連結 | **INVALID-EVIDENCE**（BLOCKED） |
| `READ-FAILED` | 存在但無法讀取 | **INVALID-EVIDENCE**（BLOCKED） |
| `DIR-UNAVAILABLE` | 對端 Lease 的目錄不存在或不可進入 | **INVALID-EVIDENCE**（BLOCKED） |
| `UNCONFIGURED` | 未提供 `-RemoteAlias` | 只觀察 |
| `NOT-RUN` | 對端未取得有效回應 | 只觀察（見 §5.2） |

### 5.2 `lease.decision` 的判定順序

1. 本機為無效（`INVALID-LEASE`、`NOT-REGULAR`、`READ-FAILED`、`DIR-UNAVAILABLE`）→ **INVALID-EVIDENCE**。
2. 對端證據為 `INVALID`，或對端為無效狀態 → **INVALID-EVIDENCE**。
3. 任一端為 `HELD:<非本機>` → **HELD-BY-OTHER**（BLOCKED）。
4. 任一端為 `HELD:<本機名稱>` → **HELD-BY-THIS**（DRIFT：HH 必須確認後才能續作）。
5. 對端 `TIMED-OUT`、`UNREACHABLE`、`SSH-UNAVAILABLE` → **UNVERIFIED**（DRIFT，不是成功）。
6. 對端 `UNCONFIGURED` → **UNCONFIGURED**（只觀察）。
7. 其餘 → **NO-OWNERSHIP-SOURCE**（資訊性，不阻塞，不代表可寫入，也不建立任何 Lease）。

### 5.3 遠端回應的有效性

- 回應必須恰好一行 HEAD（40 位小寫十六進位）、一個 `---LEASE---`、一個 `---END---`，且 `---END---` 之後無內容。缺少任一者即 **INVALID**。
- HEAD 行即使為空白也會被檢查（不因空白而跳過）。
- Lease 內容只接受 `__ABSENT__`、`__NOT-REGULAR__`、`__READ-FAILED__`、`__DIR-UNAVAILABLE__` 或合法 JSON；未知標記即 **INVALID**。
- 對端 `cat` 失敗時回報 `__READ-FAILED__`，不會把失敗當成內容。
- 遠端指令有總逾時（`-RemoteTimeoutSeconds`），逾時則終止整個程序樹並記為 `TIMED-OUT`。

---

## 6. 來源主機離線時的部署（需 HH 決定）

適用：桌機未開機、無法 SSH，但 HH 要求本週仍部署。

1. 執行 `Invoke-WeeklySwitch.ps1`（不帶 `-RemoteAlias`，或帶入但回報 UNREACHABLE）。
2. 確認本機 `verdict` 不是 `BLOCKED`；遠端項目保持 NOT RUN。
3. Lease 為 `UNVERIFIED` 時，請 HH 明確決定是否在此情況下部署。本 PR 不提供接管或取得 Lease 的流程。
4. 本機部署與 §8 Smoke Test 完成後，桌機上線時先執行 §3 差異檢查。
5. 所有桌機項目保留為 **NOT RUN**，列入 §9。

---

## 7. 升級與安裝（寫入，逐次 HH 授權）

PATH 預檢 → 靜止確認 → 安裝前清單 → 授權安裝 → 安裝後清單 → 完整性與相容性驗證 → Native Hook Trust Review → Smoke Test → 恢復背景活動。任何失敗立即停止，依 §4.3 保存差異並評估回滾。恢復前重新驗證。

先執行 `Install-Dune.ps1 -CheckOnly`。若 PATH 漂移，停止安裝。`-AddToPath` 也會執行 pip 安裝，不能當成純路徑修正。需 HH 另行授權完整寫入及復原計畫，記錄舊 PATH 與套件，完成後在新終端機重跑 §3、§4.2。不得將尚未解除的漂移留到安裝後處理。

### 7.1 寫入範圍

**執行期另有收據。** 實際 home 同層的 `<home>-receipts`（預設 `%USERPROFILE%\.dune-hooks-receipts`）由 rc.4 Hook 執行時寫入。它在原 home 量測之外。每個 home 單獨列冊，指定私有 ACL，逐層用 `Get-Item -Force` 檢查 reparse、link、junction，並用 `Get-Acl` 審查擁有者、繼承及有效讀寫權。拒絕共用寫入、非必要讀取、無法判定的父層或連結。既有目錄不會自動修復。權限調整另需 HH 授權。
安裝前、安裝後、原生驗收前後及回滾前後分別保存私有清冊與差集。沒有目錄時須獨立記錄確實不存在，不能把拒絕存取當空目錄。安裝或診斷本身不應新增執行收據。保存期限與人工清理依 §8.1。

依登記與參數，安裝或升級可能寫入下列位置（單一專案演練只涵蓋部分，見 `rollback_rehearsal.py` 的 `upgrade.writeSet`）：

| 位置 | 內容 | 授權 |
| --- | --- | --- |
| `%USERPROFILE%\.dune-hooks\installation.json` | Core 登記 | 寫入 Dune home，需本次授權 |
| `%USERPROFILE%\.dune-hooks\releases\<新 sha>\core.py` | 新 Core（新建） | 同上 |
| `%USERPROFILE%\.dune-hooks\backups\<時間戳>\` | 備份與 `restore.json` 日誌 | 同上 |
| **每個註冊專案的 `.claude\settings.local.json`** | **hook 定義（會改變）** | **需 Native Hook Trust Review，並由 HH 逐次點名授權** |
| 註冊 Claude 專案的 `CLAUDE.md` | 新增設定後可能建立或更新指引 | 逐檔授權 |
| 已登記全域 `.claude\settings.json`、`.codex\hooks.json` | 全域 Hook 定義，依實際 agent home 解析 | 逐檔授權與 Native Hook Trust Review |
| Codex 專案 `AGENTS.md` | 指定 Codex guidance 時可能寫入 | 另行授權 |
| 使用者 PATH（若 `-AddToPath`） | 指令路徑 | 需 HH 另行點名授權，與安裝分開 |

**注意：** 安裝器會改寫專案 hook 設定，因此不能只寫 Dune home。整批授權必須明確列出專案 hook 設定；未列明的專案不得被寫入。OB-SF、PUB-tool 等正式 hook 設定不在本 SOP 的授權範圍內，除非 HH 另行點名。

### 7.2 安裝前

先唯讀登記 Windows、Python、PowerShell、Codex、Claude Code 版本與實際命令來源。比較 `Get-Command dune -All`、別名、當前與新登入 PATH 優先序、pip、npm、舊 launcher 和離線副本。核對核准版本的套件、CLI、Core、兩個事件的執行檔及命令摘要。未驗證的舊命令不可啟動。逐項擬定停用舊入口、移除套件及修復 PATH 的還原方案，分別交 HH 授權。
先確認 Single Writer 和兩端 Lease，核對所有工作階段與活躍程序。維護窗內由持有人關閉所有相關對話與宿主，確認沒有 Hook、Writer、安裝、還原、operation.lock 或待恢復交易，保存原檔和可驗證的還原清冊。
逐根核對 Adapter、Checker、Analyzer、Policy、Proof、Trust、Approval 的 agent、根目錄、版本、摘要及過期狀態。PUB-tool 舊核准獨立比對，不能從主根沿用至 worktree。缺少、過期或摘要不同先停止，禁止自動重新核准。

#### 舊規則歸屬

分列部署範圍（Global 或 Local）、實作來源（Core Native、DUNE Managed、Project Custom）、版本狀態（Current、Legacy、Unknown）及更新責任（CLI Managed、Project Managed、Manual Migration）。依據來源提交、產生工具、登記、規則語意與實際摘要。位置、`checker` 欄位與 CLI 輸出的 custom checker 文案都不足以判定擁有者。
早期 DUNE comments 與 syntax 屬通用治理，專案排除清單和業務檢查各自保留。舊副本來源不明則記 Unknown 並隔離待查。原 CLI 更新 Core 和登記，不自動遷移專案規則。`init` 拒絕覆蓋既有 Adapter。每個根先做新舊規則等價比較，不刪舊 checker。

先核對 `installation.json` 的 `agents`、`claudeProjects`、`guidance` 與實際安裝參數。包括 PUB-tool 在內，任何目標缺少明確授權即停止整批，不能假設安裝器會跳過。未授權不得修改正式 Hook。全域與專案檔都要備份，缺檔記為原先不存在。

#### 安裝前後的獨立清單

HH 負責確認各工作區的 Writer、Lease、備份與靜止時段。先完成備份和核對，請各持有人自行暫停 Agent Bridge、其他 Agent、編輯器自動儲存、同步、建置及會寫入受測範圍的程序。不得由 Agent 強制終止或接管。無人能確認、程序仍在寫入或必須靠 Bridge 繼續操作時停止，由 HH 在獨立終端機接手。

安裝量測包含整個 .agent-bridge，不能沿用 §3.3 週檢排除項。以同一 scope 在受測樹外連做兩次獨立清單（quiet.json、before.json），核對兩份完整 SHA-256 相等及清單政策未變，並由 HH 確認靜止持續到驗證完成。兩次相等無法證明期間從未寫入。若已知背景活動造成差異，保留原始失敗，重新確認靜止並另建證據目錄。未知或未授權差異立即停止，勿覆寫其他人的修改。若已安裝，先按 §4.3 只回復授權交易，再重測清單及完整性。通過或確認回滾後由 HH 逐一恢復程序並重做週檢。

另備外部證據目錄，在受測樹之外設定 `$Evidence`。手動審核 `scope.json`，所有路徑均用絕對路徑。`trees` 是現有 Dune home、倉庫及每個涉及專案的根目錄陣列。`files` 列出全域 Hook 檔、使用者 known_hosts 和樹外需保護的檔案，包含目前不存在者。`allowFiles` 只列 HH 本次核准的個別檔案，包含精確的新 Core 路徑。`newBackupRoot` 指向 Dune home 的 backups 目錄，只允許本次新建的交易子目錄，另核對日誌與時間戳。不可把整個專案加為可寫。缺少範圍、無法讀取或有連結就停止。

```powershell
# 備份和其他操作完成後、安裝前
python -I -B tools/deploy/deployment_inventory.py "$Evidence/scope.json" "$Evidence/quiet.json"
if ($LASTEXITCODE -ne 0) { throw 'quiet check failed' }
python -I -B tools/deploy/deployment_inventory.py "$Evidence/scope.json" "$Evidence/before.json"
if ($LASTEXITCODE -ne 0) { throw 'baseline failed' }
if ((Get-FileHash "$Evidence/quiet.json").Hash -ne (Get-FileHash "$Evidence/before.json").Hash) { throw 'active writers' }
Get-FileHash "$Evidence/scope.json","$Evidence/before.json"
# 僅在另行授權的安裝結束後執行下段，失敗安裝也要比對。先核對已另存的兩個雜湊。
python -I -B tools/deploy/deployment_inventory.py "$Evidence/scope.json" "$Evidence/after.json" --before "$Evidence/before.json"
if ($LASTEXITCODE -ne 0) { throw 'stop and review deployment evidence' }
```

逐項核對 `after.json` 的 `changed` 與授權和實際交易日誌。`unexpected` 非空、缺少預期寫入、缺檔或清單不可信均停止並回報，依 §4.3 處理。只比較量測範圍內檔案的前後內容，無法證明範圍外、瞬時或僅權限的變化。`readOnlyBoundary` 只量測檢查程序自身，不能證明安裝範圍。



1. 以 `Invoke-WeeklySwitch.ps1 -Json` 保存快照。
2. 手動備份安裝器將改寫的檔案（副本存於 `.local`，不入 repo）：`installation.json`、各註冊專案的 `.claude\settings.local.json`、必要時 `CLAUDE.md`。
3. 安裝前核對已登記舊版的完整性及指定 commit 的 Core 雜湊，新 release 可尚未建立。安裝後確認目標 Core 的 `releases/<sha>` 目錄名等於其檔案 SHA-256。

### 7.3 安裝與驗證

部署只使用原有 `dune` CLI。下列為參數範本，dune 一律換成獨立核准的實際啟動器絕對路徑。HOME、ROOT、DIR、BACKUP 皆用原始長路徑。準備工具只列計畫與資訊，無部署功能。

- 唯讀預檢用 `dune diagnose --all --home HOME`、`dune diagnose --project ROOT --home HOME`、`dune update --check --all --home HOME`。檢查 previewComplete、issues、cliWarnings、installationIssues、個別 action 及未覆蓋項目，exit 0 不代表可寫。
- 僅 HH 逐次授權後，首次登記用 `dune install --agent codex --global --home HOME` 或 `dune install --agent claude --project ROOT --home HOME`。更新用 `dune update --agent codex --global --home HOME` 或 `dune update --agent claude --project ROOT --home HOME`。依實際核准 agent、全域或專案 scope 選用，禁止整批照抄。自訂全域宿主位置需另給 `--agent-home DIR`。優先單一範圍，禁止未經核准擴大範圍。
- rc.4 會在有登記時將 manifest 從 schema 1 升至 2。此保護不涵蓋其他 home、空白安裝及已還原的舊備份。禁止手改 schema 或用舊 CLI 回滾。保存本次 backup 和原範圍，預檢同項重跑應不再有待更新動作。

1. 安裝器以自身的交易日誌寫入，並在 `backups/<時間戳>/` 建立備份。
2. 先完成 §7.2 的安裝後比對。再重跑 `Invoke-WeeklySwitch.ps1 -Json`：`installed[].intact=true`、`smoke` 正常。`readOnlyBoundary` 必須顯示檢查期間無變更。
3. 通過驗證後，HH 在原生主機逐一審查已變更的 Hook，另依 §7.4 處理專案核准，兩者皆完成才執行 §8。
4. 升級前已登記的 Core（如 `9780a0…`）與 main 不同，是升級前的預期漂移；升級後應與 main 相同。

### 7.4 升級後的核准狀態

- 升級會改變 Core，因此既有的 approval 可能變為 `stale`（已於演練中確認：升級後為 `stale`）。
- `deep[].status=REAPPROVAL-REQUIRED` 時，**HH 必須在終端機自行執行** `dune approve`，Agent 不代為核准。
- 核准前 hook 可能不會通過；這是預期的安全行為，不應以繞過代替。

---

## 8. Smoke Test

先依[隔離取證及人工裁定契約](docs/rc4-evidence.md)固定來源、版本及時間，逐事件記錄。執行安裝與回滾仍只用原 CLI。缺原始請求的 LIMITED 若符合整套對照且經 HH 明文核定，可另記限定行為驗收，工具及治理欄位保持原值。任何自動放行仍禁止。SubagentStop 另跑 S01、S02，不能從 Stop 推定。

先由 HH 以 Codex `hooks/list` 或該版 `/hooks` 檢視 Stop 與 SubagentStop，查來源、啟用、信任、變更與執行命令。Claude Code 用 `/hooks` 及實際設定來源。兩側只由 HH 人工審查原生信任。命令更新後需重新核對，僅有定義或診斷不足以證明執行。
依 [Windows 雙機 UAT](docs/rc4-windows-uat.md) 及 [離線關聯](docs/rc4-observer.md) 留存獨立觀察、完整差集、原始回覆證據、未驗證欄位及兩個事件的執行結果。核對 Core、proof、agent、專案、時序與唯一性。缺收據、時間或 scope 不符、未驗證的正向結果須停止驗收。宿主完成與治理通過分欄。

依序執行，每步記錄 exit code 與關鍵輸出：

1. `git -C <repo> status --porcelain` 為空。
2. `pwsh -NoProfile -File tools/deploy/Invoke-CrossMachineCheck.ps1 -Json`：`installed[].intact=true`、`smoke.exit=0`。
3. 本 repo 測試（只讀）：`python -I -B -X utf8 -m unittest discover -s tests -p "test_*.py"`，應包含 `tests/test_cross_machine_deploy.py`。
4. 桌機可達時重跑 1–3；不可達時標記 NOT RUN。

---

### 8.1 保存及人工清理

收據可能包含專案位置、識別碼與摘要，連未治理事件也會占用空間。每週按 home 統計檔數與實際位元組，依每日增量估算剩餘容量。建議例行保留 30 日，受審、異常及回滾相關檔案延長至結案且 HH 解除保留。限制存取並加密保存必要證據，避免同步到共享目錄。
清理前先靜止、確認無待核對批次、無進行中交易、完整備份和摘要可讀。由 HH 核對過期清冊、明確授權並逐檔人工處理。保留前後摘要與重播清冊，重核工作階段、殘留程序、Lease、備份及未處置原因。不得自動刪除正式收據。

## 9. 待雙機連線驗證項目

全部目前為 **NOT RUN**：

- [ ] 桌機 `-RemoteAlias` 連線成功，`remote.evidence=VALID`，且可讀到桌機 HEAD。
- [ ] 桌機 lease 檔的實際路徑（WSL 或 Windows 側）確定，以 `-RemoteLeasePath` 校正。
- [ ] 桌機 `repo` 與本機 `main` 同 SHA；桌機已安裝 Core 與本機一致。
- [ ] 雙向互斥：本機取得後桌機檢查為 `HELD-BY-OTHER`（BLOCKED），反之亦然。（本 PR 不提供寫入 Lease，此項需 HH 另案規劃。）
- [ ] 桌機離線情境下本機 `UNVERIFIED` 行為與 §6 一致。
- [ ] 桌機 `-Deep` 盤點與 `policy compat` 結果。

## R2 驗收證據更正（ND-03）

撤回先前對 `4e7d7ac` 的「34/34」說法。原始 `mutants.json` 中 M00 是未變更對照，另有 12 個突變實際執行並被偵測，22 個找不到替換位置，沒有執行。Duet 重新定位後的獨立結果為原 34 項中 22 項偵測、12 項漏檢。兩次紀錄不可合計或套用至 R2。

R2 分列 M01–M34、額外的 M25b 及 E01–E33。每一列需有唯一替換位置、語法有效、同一候選未變更對照已通過、指定測試實際執行及對應斷言失敗。未執行、逾時、測試框架錯誤、找不到替換位置或測試仍通過，均不得計入偵測成功。請以交付包中的逐項原始紀錄、腳本與候選 SHA 為準。
