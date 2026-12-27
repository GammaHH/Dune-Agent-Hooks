# RTX 4050 筆電：正式部署預檢與回滾方案

狀態：**預檢方案，未執行任何變更。** 本文件不授權修改正式 PATH、已安裝 Core、任何 Hook 設定，也不授權合併或發布。每一個會改變狀態的步驟都需要 HH 逐次授權。

範圍：本機（RTX 4050 筆電）的正式 Dune 部署。桌機（RTX 5060 Ti）維持 **NOT RUN**，不阻塞本機工作。平台：Windows + PowerShell 7（SOP §0）。

## 0. 前提與不做的事

### 部分複製與必要 Git 物件

在原有工具來源與版本預檢後，對每個目標工作樹執行唯讀的
`dune diagnose --project <root>` 和 `dune check --project <root>`。
依賴暫存區時另驗證 staged 模式。Partial Clone 設定只提供線索，必要物件在本機齊全即可繼續。
無法判定 Git 狀態或缺少必要物件時，該範圍維持 INCOMPLETE，暫停部署。
請擁有者先保全工作、核對來源，再另行授權補齊歷史或準備完整 Clone，重跑原檢查。
Stop 和 CLI 不會自行下載。新工作樹仍需獨立信任及核准，不搬移既有核准。

- 不合併 PR #24。不修改 AGENTS.md 所列的 live user hook settings、OB-SF 或其他專案工作樹。
- Lease 只做唯讀觀察（`lease.eligibleForWrite=false` 恆成立）。本方案不取得、不釋放、不覆寫 Lease。
- Agent Ownership 與 Legacy Relay 由 Codex 獨立調查，本方案不處理。
- 不因 SSH 無法連線推定配置失效；桌機項目保持 NOT RUN。
- 不執行 `dune approve`：它需要人工互動，由 HH 在終端機自行執行。

## 1. 已知基線（由本機唯讀檢查得出，部署前需重新量測）

| 面向 | 現況 | 來源 |
| --- | --- | --- |
| 工作樹 | 分支 `codex/portable-core`；工作樹有未提交變更 | `refs.worktreeDirty` |
| local main | 落後於目標 | `refs.localMain` |
| origin/main | 與 local main 不同；目標為 `8b8ed60c6ba00c8f3b483890dbc32502bd6f2926`（當時指定，僅歷史證據） | `refs.originMain` |
| 已安裝 Core | 登記的 Core 與 main 不同；升級前的預期漂移 | `installed[]`、`refs.mainCore` |
| `dune` 指令 | 不在 PATH；使用者 Scripts 目錄不在 PATH | `path` |
| 相容性 | 已登記專案的 `predictedApproval` 需由 `-Deep` 判定 | `deep[]` |
| 遠端 | 桌機斷電，**NOT RUN** | `remote` |

## 2. 預檢（只讀，可立即執行）

```powershell
pwsh -NoProfile -File tools/deploy/Invoke-WeeklySwitch.ps1 -Json
```

預期結果：`readOnlyBoundary.unchanged=true`。`DRIFT` 為已知狀態（見 §1），不代表失敗。`BLOCKED` 必須停止。

Go / No-Go 條件：

| 條件 | Go | No-Go |
| --- | --- | --- |
| 目標 Core 的 hash | 安裝前以核准 commit 的 Core 內容計算新 SHA，已登記舊版須完整。安裝後新 SHA 與其 release 目錄名一致（`intact=true`） | 任一不符即停止 |
| Lease（僅觀察） | `HELD-BY-THIS`（HH 確認後）、`UNCONFIGURED`、`NO-OWNERSHIP-SOURCE`（HH 確認已接受「無寫入來源」的現況） | `HELD-BY-OTHER`、`INVALID-EVIDENCE`（BLOCKED）；`UNVERIFIED`（對端離線）需 HH 明確決定 |
| 相容性 | 每個註冊專案 `PASS`；或 `REAPPROVAL-REQUIRED` 且 HH 已規劃在終端機核准 | `INCOMPATIBLE`（BLOCKED）；`PARSE-FAILED`、`EXIT-NONZERO`、`CONTRACT-VIOLATION`、`CORE-NOT-LISTED` |
| PATH 解析 | 唯一來源，且與安裝位置一致 | 多個來源無法解釋 |
| 目標 commit | 已確定（HH 本次另行核准完整 SHA，與最新 main 一致） | 未確定 |
| 授權 | HH 本次逐次授權（含專案 hook 設定的寫入） | 無授權 |

## 3. 正式部署步驟（每一步需 HH 授權）

PATH 預檢 → 靜止確認 → 安裝前清單 → 授權安裝 → 安裝後清單 → 完整性與相容性驗證 → Native Hook Trust Review → Smoke Test → 恢復背景活動。失敗依 §4 回滾並重測。

1. **確定目標 commit**：HH 指定要部署的 commit。未指定則停止。
2. **記錄現況快照**（唯讀）：保存 `Invoke-WeeklySwitch.ps1 -Json` 的輸出，存放於本機 `.local`（不入 repo）。
3. **手動備份**（副本，存於 `.local`）：
   - `%USERPROFILE%\.dune-hooks\installation.json`
   - 每個註冊專案的 `.claude\settings.local.json`
   - 必要時每個註冊專案的 `CLAUDE.md`

   安裝器自身也會在 `%USERPROFILE%\.dune-hooks\backups\<時間戳>\` 建立交易備份（含 `restore.json`）；兩者都要記錄位置。
4. **PATH 預檢** 先執行 `tools/Install-Dune.ps1 -CheckOnly`。漂移即停止。`-AddToPath` 也安裝 pip 套件，須獨立授權，保存原 PATH 及套件復原資料，再以新終端重跑 §2。
   HH 確認 Agent Bridge、其他 Agent、編輯器及同步寫入已暫停，安裝清單包含 .agent-bridge。備份後比對 quiet.json 與 before.json。
   依 SOP §7.2 備妥 `scope.json` 並取得 `before.json`。逐一核對實際目標，包含 PUB-tool 的 `.claude\settings.local.json`、`CLAUDE.md` 與已登記全域 `.claude\settings.json`、`.codex\hooks.json`。全部備份並逐檔取得授權，未授權 PUB-tool 時若安裝會觸及它就停止整批。
5. **安裝 Core**：以既有安裝指令安裝目標 Core。安裝器會寫入 Dune home **以及每個註冊專案的 `.claude\settings.local.json`**（hook 定義），後者需 Native Hook Trust Review 並由 HH 點名授權。安裝後，該 Core 的 release 目錄名必須等於其檔案 SHA-256，否則立即回滾（§4）。
6. **安裝後驗證**：
   - 依 SOP §7.2 比對 `after.json` 與安裝前清單，核對 `unexpected` 為空及交易日誌。檢查自身須 `readOnlyBoundary.unchanged=true`。
   - 重新執行 `Invoke-WeeklySwitch.ps1 -Json`，驗證 `installed[].intact=true`、`smoke.exit=0`，必要時明確執行 -Deep。
   - `deep[].status` 對每個註冊專案為 `PASS`；若為 `REAPPROVAL-REQUIRED`（升級後 approval 變為 `stale`），由 HH 在終端機執行 `dune approve`，Agent 不代為執行。
   - `verdict` 不為 `BLOCKED`；`remote.evidence` 不為 `INVALID`。
7. HH 完成 Native Hook Trust Review 及必要的專案核准，重測所有適用範圍為 PASS 後才進行 **Smoke Test**。依 SOP §8 執行，保存輸出。
8. **不做的事**：不執行 `dune approve`；不修改 OB-SF、PUB-tool 或其他未點名的 Hook 設定；不推送或合併 main。

## 4. 回滾方案

觸發條件：任一 Go 條件在安裝後不成立；Smoke Test 失敗；`intact=false`；安裝清單越界或檢查期間有變更；或 HH 叫停。

| 順序 | 動作 | 驗證 |
| --- | --- | --- |
| R1 | 停止所有安裝與更新動作，不再執行任何寫入。 | 保存現場。 |
| R2 | **將本次安裝新建立的 `releases\<新 sha>\` 複製到 `.local`**（作為失敗現場證據）。 | 副本的 SHA-256 與目錄名一致，或記錄不一致的事實。 |
| R3 | 以既有指令還原到步驟 3 的交易備份：`dune restore <backups 內的時間戳目錄>`（先以 `dune restore --help` 確認參數）。 | 還原後 `installation.json` 與步驟 2 的快照一致。 |
| R4 | 還原的同時會**移除**本次新建立的 `releases\<新 sha>\`（已於隔離演練中確認：`newReleaseExistsAfterRollback=false`）；這是預期結果，R2 的副本即為證據。 | 演練記錄見 `rollback_rehearsal.py` 的 `upgrade` 欄位。 |
| R5 | 若 PATH 被修改：將使用者 PATH 還原為步驟 4 記錄的完整字串（僅還原 Dune 新增的片段）。 | 新開終端機後 `Get-Command dune` 結果與快照一致。 |
| R6 | 專案 hook 設定：以步驟 3 的副本還原 `.claude\settings.local.json`（若安裝器的還原未涵蓋）。 | 同步核對並依授權還原全域 Hook 檔與 CLAUDE.md，原先不存在者也須復原。還原後與步驟 3 副本的 SHA-256 相同。 |
| R7 | 重跑 `Invoke-WeeklySwitch.ps1 -Json`。 | 與步驟 2 的快照相同，或差異已被 HH 接受。 |
| R8 | 回報 HH：回滾原因、證據路徑、未完成項。 | — |

注意：

- 回滾不會刪除 `backups/`。失敗的 Core 副本保留於 `.local` 作為證據。
- 若無備份可用：不得手動刪除 `releases/`；保留現場並停止。
- 回滾本身屬於寫入，需 HH 授權。

## 4.1 回滾演練證據（隔離 fixture，已實際執行）

執行：`python -I -B -X utf8 tools/deploy/rollback_rehearsal.py --evidence-dir <目錄>`。腳本只在臨時目錄中寫入；正式 Dune home 與正式 agent hook 檔只做全樹唯讀量測，前後比對。升級演練使用 commit `504ddbea`（即 RTX 4050 上登記的 `9780a0…` 版）升級到候選 Core。

| 檢查 | 結果 |
| --- | --- |
| S 階段 A 至 E（安裝、移除、還原、注入失敗、依日誌還原） | 全部通過 |
| U 升級寫入範圍 | `installation.json`（內容）、新 `releases\<sha>\core.py`（新建）、`project\.claude\settings.local.json`（內容，hook 定義改變） |
| U 回滾後狀態 | 與升級前相同；新 release 目錄被移除 |
| U 升級後核准 | `predictedApproval=stale`，需 HH 核准 |
| F 故障矩陣 | 18 列（安裝／更新／移除 × 寫入已落地與未落地 × 第 1 至 7 次寫入）全部還原至起始狀態 |
| 正式範圍 | 全樹量測前後一致（`liveScope.unchanged=true`） |
| 敏感度控制 | 模擬正式根目錄中的寫入會被同一量測偵測到（`live-sensitivity-control=true`） |

注意：階段摘要的 `stateDigest` 每次執行不同，因為含臨時目錄路徑；可重現的比對是同一次執行內的相等關係。

## 5. 驗收

- 本機：Go 條件全部成立、Smoke Test 通過、回滾演練（隔離 fixture）通過。
- 桌機：NOT RUN，列入 SOP §9。桌機上線前，本機正式部署可以完成，但雙機互斥驗證不得宣稱通過。

## 6. 尚未驗證的項目

- 安裝與回滾在真實 Dune home 的完整行為（目前只有隔離 fixture 與唯讀檢查）。
- 歷史目標 commit（`8b8ed60…`）上的 `policy compat` 結果（目前只驗證了本機 main 與已安裝 Core）。
- 桌機 lease 檔的實際路徑（WSL 或 Windows 側）。

## 7. 正式部署建議（供 HH 決策，本文件不執行）

**待重新預檢，尚未授權正式部署。** 歷史量測不代表新候選通過。

1. R2 整合基底為 `f1a3212d742dfd9e14a01d9af1bb4f695f5f0a85`。正式部署目標尚未核准。`8b8ed60` 僅為 §1 歷史基線。部署前重新比對最新 GitHub main、local main、HEAD 與 HH 點名的完整 SHA，不一致或未核准即停止。
2. `NO-OWNERSHIP-SOURCE` 為資訊性狀態，不單獨阻塞本機部署規劃；它不代表取得其他工程的寫入權，也不建立 Deployment Lease。
3. 已登記的 Core 與 main 不同。是否升級由 HH 決定；升級前後都要通過 §2 與 §3 的檢查。
4. 桌機 NOT RUN 項目（SOP §9）不得宣稱為已驗證。

### 可整批授權的操作清單（一次授權，依序執行，任一步失敗即回滾）

| 序號 | 操作 | 性質 | 寫入範圍 |
| --- | --- | --- | --- |
| 1 | `Invoke-WeeklySwitch.ps1 -Json` 存檔為快照 | 唯讀 | 無（僅 `.local`） |
| 2 | `tools/Install-Dune.ps1 -CheckOnly`。若漂移，停止本批，依 §3 第 4 步另行處理並重做預檢 | 唯讀 | 無 |
| 3 | 手動備份下列檔案，HH 確認靜止，依 SOP §7.2 比對兩份基線 | 唯讀副本 | 備份及樹外證據 |
| 4 | 安裝 HH 指定 commit 的 Core | 寫入 | Dune home（`installation.json`、`releases\<新 sha>\`、`backups\`）、各註冊專案的 `.claude\settings.local.json`、可能更新的 `CLAUDE.md`（含 PUB-tool，未授權即停），以及已登記全域 `.claude\settings.json`、`.codex\hooks.json`，逐檔授權 |
| 5 | 先核對 after.json 與交易日誌，再重跑週檢與深入檢查，驗證完整性、唯讀邊界及相容性 | 唯讀 | 樹外證據 |
| 6 | HH 完成 Native Hook Trust Review，必要時另行核准專案，未核准即停 | HH 本人 | 另行決定 |
| 7 | 重驗 PASS，執行 Smoke Test（SOP §8），恢復背景活動並重跑週檢 | 驗證 | 樹外證據 |

**不在批次授權內，需另行授權：** 任何未點名的 Hook 設定（包括 OB-SF、PUB-tool，若會觸及則整批停止）、Legacy Relay、Agent Ownership、Merge、推送 main、發布、部署到桌機。

### 失敗時的回滾順序

依 §4：停止寫入 → 複製失敗的 release 到 `.local` → 以交易備份還原 → 還原專案 hook 設定副本（如需）→ 還原 PATH 片段（如有修改）→ 重跑唯讀檢查 → 回報 HH。
已在隔離 fixture 中演練（§4.1）；正式回滾未執行。
