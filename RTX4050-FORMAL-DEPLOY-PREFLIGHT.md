# RTX 4050 筆電：正式部署預檢與回滾方案

狀態：**預檢方案，未執行任何變更。** 本文件不授權修改正式 PATH、已安裝 Core 或任何 Hook。每一個會改變狀態的步驟都需要 HH 逐次授權。

範圍：本機（RTX 4050 筆電）的正式 Dune 部署。桌機（RTX 5060 Ti）維持 **NOT RUN**，不阻塞本機工作。

## 0. 前提與不做的事

- 不合併 PR #24。不修改 AGENTS.md 所列的 live user hook settings、OB-SF 或其他專案工作樹。
- Lease 只做唯讀判定。本方案不取得、不釋放、不覆寫 Lease。
- Agent Ownership 與 Legacy Relay 由 Codex 獨立調查，本方案不處理。
- 不因 SSH 無法連線推定配置失效；桌機項目保持 NOT RUN。

## 1. 已知基線（由本機唯讀檢查得出）

| 面向 | 現況 | 來源 |
| --- | --- | --- |
| 工作樹 | `codex/portable-core` 分支，HEAD 為 PR #24 候選，工作樹有 `tools/deploy/` 與測試變更 | `refs.worktreeDirty` |
| local main | `af97662`（落後） | `refs.localMain` |
| origin/main | 與 local main 不同（需 HH 另行決定是否 fast-forward，本方案不執行） | `refs.originMain` |
| 已安裝 Core | 登記於 `installation.json` 的 Core 為 `9780a0…`，hash 驗證通過，但與 main 的 `core.py` 不同 | `installed[]` |
| `dune` 指令 | 不在 PATH；使用者 Scripts 目錄不在 PATH | `path` |
| `policy compat` | 需逐一以 `--project` 指定註冊專案；對 `D:\PUB-tool` 回報 `verified` 與 `current` | `deep` |
| 遠端 | 桌機斷電，**NOT RUN** | `remote` |

## 2. 預檢（只讀，可立即執行）

```powershell
pwsh -NoProfile -File tools/deploy/Invoke-WeeklySwitch.ps1
```

預期結果：`writes=none`。`DRIFT` 為已知狀態（見 §1），不代表失敗。`BLOCKED` 必須停止。

Go / No-Go 條件：

| 條件 | Go | No-Go |
| --- | --- | --- |
| 目標 Core 的 hash | 與其 release 目錄名一致 | 任一不符（`intact=false`）即停止 |
| Lease（僅觀察，`lease.eligibleForWrite=false` 恆成立） | `HELD-BY-THIS`，或 `UNCONFIGURED`／`NO-OWNERSHIP-SOURCE`（需 HH 確認已接受「無寫入來源」的現況） | `HELD-BY-OTHER`、`INVALID-EVIDENCE`（BLOCKED）；`UNVERIFIED`（對端離線）需 HH 明確決定 |
| PATH 解析 | 唯一來源，且與安裝位置一致 | 多個來源無法解釋 |
| 目標 commit | 已確定（HH 指定 local main 或 origin/main 的哪一個） | 未確定 |
| 授權 | HH 本次逐次授權 | 無授權 |

## 3. 正式部署步驟（每一步需 HH 授權）

1. **確定目標 commit**：HH 指定要部署的 commit（local main 或 origin/main）。未指定則停止。
2. **記錄現況快照**（唯讀）：保存 `Invoke-WeeklySwitch.ps1 -Json` 的輸出與 `installation.json` 的副本，存放於本機（不入 repo）。
3. **備份**：以既有安裝流程建立 Dune home 備份；確認 `backups/<時間戳>/` 已產生。
4. **PATH（如需）**：`tools/Install-Dune.ps1 -CheckOnly` 先行；需要時再經授權執行 `-AddToPath`。記錄修改前的使用者 PATH 完整字串。
5. **安裝 Core**：以既有安裝指令安裝目標 Core。安裝後，該 Core 的 release 目錄名必須等於其檔案 SHA-256，否則立即回滾（§4）。
6. **安裝後驗證**：
   - 重新執行 `Invoke-WeeklySwitch.ps1 -Json`，`installed[].intact=true`，`smoke.exit=0`。
   - `deep[].status` 對每個註冊專案皆為 `PASS`（`writes=none`、`approvalGranted=false`）。
   - `verdict` 不為 `BLOCKED`；`remote.evidence` 不為 `INVALID`。
7. **Smoke Test**：依 SOP §7 執行，保存輸出。
8. **不做的事**：不執行 `dune approve`（需要人工互動）；不修改 Hook 設定；不碰 OB-SF。

## 4. 回滾方案

觸發條件：任一 Go 條件在安裝後不成立；Smoke Test 失敗；`intact=false`；或 HH 叫停。

| 順序 | 動作 | 驗證 |
| --- | --- | --- |
| R1 | 停止所有安裝與更新動作（不再執行任何寫入）。 | 保存現場，不刪除任何 `releases/` 或 `backups/` 內容。 |
| R2 | 以既有指令還原到步驟 3 的備份（先以 `dune restore --help` 確認參數）。 | `installation.json` 與步驟 2 的快照一致。 |
| R3 | 若 PATH 被修改：將使用者 PATH 還原為步驟 4 記錄的完整字串（僅還原 Dune 新增的片段）。 | 新開終端機後 `Get-Command dune` 結果與快照一致。 |
| R4 | 重跑 `Invoke-WeeklySwitch.ps1 -Json`。 | 與步驟 2 的快照相同，或差異已被 HH 接受。 |
| R5 | 回報 HH：回滾原因、證據路徑、未完成項。 | — |

注意：

- 回滾不會刪除 `releases/` 內的任何 Core，也不會刪除 `backups/`。失敗的 Core 保留為證據。
- 若無備份可用：不得手動刪除 `releases/`；保留現場並停止。
- 回滾本身屬於寫入，需 HH 授權。

## 4.1 回滾演練證據（隔離 fixture，已實際執行）

執行：`python -X utf8 tools/deploy/rollback_rehearsal.py --evidence-dir <目錄>`。腳本在臨時目錄中以 repo 內的 Core 執行安裝、移除、還原，並在第一個正式寫入後注入失敗，再依日誌還原。正式 Dune home 只讀取 `installation.json` 的存在性與 SHA-256，前後比對。

本機結果（`.local/rehearsal-final/rehearsal.json`，`passed: true`）：

| 檢查 | 結果 |
| --- | --- |
| A 安裝改變狀態 | true |
| B 移除改變狀態 | true |
| C 還原移除後回到 S1 | true |
| D 注入失敗（第一個正式寫入之後） | 失敗已發生，且已改變正式狀態 |
| D 失敗嘗試留有日誌 | true |
| E 依日誌還原後回到失敗前狀態 | true |
| 正式 Dune home 前後未改變 | true（`liveHomeBefore` 與 `liveHomeAfter` 相同） |

注意：各階段摘要值（`stateDigest`）每次執行都不同，因為清單中記錄的是臨時目錄的絕對路徑；可重現的比對是「同一次執行內」的 S1 與 C、S2 與 E 等相等關係。

## 5. 驗收

- 本機：Go 條件全部成立、Smoke Test 通過、回滾演練（於隔離 fixture 中）已通過。
- 桌機：NOT RUN，列入 SOP §8。桌機上線前，本機正式部署可以完成，但雙機互斥驗證不得宣稱通過。

## 6. 尚未驗證的項目

- 安裝指令與回滾指令在真實 Dune home 的完整行為（目前只有 fixture 與唯讀檢查）。
- `policy compat` 在 origin/main 版本下的結果（目前 local main 落後）。
- 桌機 lease 檔的實際路徑（WSL 或 Windows 側）。

## 7. 正式部署建議（供 HH 決策，本文件不執行）

建議：**有條件通過本機預檢，尚未授權正式部署。** 條件：

1. 目標 GitHub main：`8b8ed60c6ba00c8f3b483890dbc32502bd6f2926`（CTO 指定）。本機 main（`af97662`）落後，部署前需 HH 授權同步；本 PR 不動分支。
2. `NO-OWNERSHIP-SOURCE` 為資訊性狀態，不單獨阻塞本機部署規劃；它不代表取得其他工程的寫入權，也不建立 Deployment Lease。本 PR 不建立任何 Lease 寫入機制。
3. 目前已登記的 Core（`9780a0…`）與 main 不同。是否升級由 HH 決定；升級前後都要通過 §2 與 §3 的檢查。
4. 桌機 NOT RUN 項目（SOP §8）不得宣稱為已驗證；若要求雙機一致，需先完成桌機驗證。

### 可整批授權的操作清單（一次授權，依序執行，任一步失敗即回滾）

| 序號 | 操作 | 性質 | 是否寫入 |
| --- | --- | --- | --- |
| 1 | `Invoke-WeeklySwitch.ps1 -Json` 存檔為快照 | 唯讀 | 否 |
| 2 | 備份 `installation.json` 與 `releases/` 清單（只做副本，存於 `.local`） | 唯讀副本 | 否（僅 .local） |
| 3 | `tools/Install-Dune.ps1 -CheckOnly` | 唯讀 | 否 |
| 4 | 指定 commit 的 Core 安裝（既有 `core.py install`） | 寫入 Dune home | 是（有備份） |
| 5 | 安裝後 `Invoke-WeeklySwitch.ps1 -Json`，確認 `installed[].intact=true`、`deep[].status=PASS` | 唯讀 | 否 |
| 6 | Smoke Test（SOP §7） | 唯讀 | 否 |
| 7 | PATH 修改（僅在 HH 另外點名授權時執行，與第 4 步分開） | 寫入使用者 PATH | 是 |

不在批次授權內，需另行授權：`dune approve`、任何 Hook 設定變更、OB-SF 或其他專案工作樹、Legacy Relay、Merge、推送 main。

### 失敗時的回滾順序

依 §4：停止寫入 → 以備份還原 → 還原 PATH 片段 → 重跑唯讀檢查 → 回報 HH。
已在隔離 fixture 中演練（§4.1）；正式回滾未執行。


