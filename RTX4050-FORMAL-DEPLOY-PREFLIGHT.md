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
| Lease | `FREE` 或 `HELD-BY-THIS` | `HELD-BY-OTHER`、`UNREADABLE`；`UNVERIFIED` 需 HH 明確決定 |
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
   - `deep` 中每個註冊專案 `policy compat` 的 `exit=0`、`writes=none`、`approvalGranted=false`。
   - Lease 判定不為 `BLOCKED`。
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

## 5. 驗收

- 本機：Go 條件全部成立、Smoke Test 通過、回滾演練（於隔離 fixture 中）已通過。
- 桌機：NOT RUN，列入 SOP §8。桌機上線前，本機正式部署可以完成，但雙機互斥驗證不得宣稱通過。

## 6. 尚未驗證的項目

- 安裝指令與回滾指令在真實 Dune home 的完整行為（目前只有 fixture 與唯讀檢查）。
- `policy compat` 在 origin/main 版本下的結果（目前 local main 落後）。
- 桌機 lease 檔的實際路徑（WSL 或 Windows 側）。
