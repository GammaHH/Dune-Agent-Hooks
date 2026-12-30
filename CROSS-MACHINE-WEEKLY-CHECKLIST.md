# 每週切換 Checklist（Dune 跨機）

詳細說明見 [CROSS-MACHINE-DEPLOYMENT-SOP.md](CROSS-MACHINE-DEPLOYMENT-SOP.md)。每一項勾選前先寫下結果（PASS / FAIL / NOT RUN）與證據位置。`NOT RUN` 不算通過。平台：Windows + PowerShell 7（SOP §0）。

## A. 切換前（在即將接手的主機上）

- [ ] A1 `git -C <repo> status --porcelain` 為空（工作樹乾淨）。
- [ ] A2 `refs.localMain` 與 `refs.originMain` 相同。本工具不 fetch；`originMain` 缺少或離線時記 NOT RUN，不得推定相同。
- [ ] A3 `pwsh -NoProfile -File tools/deploy/Invoke-WeeklySwitch.ps1 -RemoteAlias <桌機別名> -RemoteRepo <桌機 repo 路徑> -Json` 執行完成，保存 JSON。第一次為 DRIFT 才自動加上 `-Deep`；`firstCheck` 會保留第一次結果。
- [ ] A4 `verdict` 判讀：
  - `OK`（exit 0）→ 繼續 B。
  - `DRIFT`（exit 2）→ 依 SOP §4.2 處理，逐項列出 `drift`；僅 SOP §4.2 的舊 Core 版本漂移可依條件進入 D，其他未處理前不進入 D。
  - `BLOCKED`（exit 3）→ **停止**，回報 HH。

## B. 版本與路徑核對（只讀）

- [ ] B1 `refs.mainCore` 與 `refs.worktreeCore` 相同。已安裝 Core 與 `refs.mainCore` 不同，是升級前的預期漂移（SOP §3 第 3 步），需由 §7 的升級流程處理。
- [ ] B2 `installed[].intact=true`（Core 目錄名等於檔案 SHA-256）；`trustedToExecute=false` 的 Core 不執行、不安裝、不信任。
- [ ] B3 `smoke.exit=0` 且 `smoke.version` 為預期版本（只有 `trustedToExecute=true` 的 Core 會被執行）。
- [ ] B4 `path.duneCommands` 恰好一個來源；`path.scriptsOnPath=true`。
- [ ] B5 `dune` 不在 PATH 時記為 PATH 漂移。修改 PATH 需 HH 另行點名授權（`Install-Dune.ps1 -AddToPath`），不屬於例行檢查。
- [ ] B6 Skills 與 Adapters：同一 commit、工作樹乾淨；各專案 `git status` 無異常。
- [ ] B7 `-Deep` 時每個註冊專案的 `deep[].status` 為 `PASS`（只有 PASS 算通過）。`REAPPROVAL-REQUIRED` 為漂移；`INCOMPATIBLE` 為 BLOCKED；`UNREGISTERED`（倉庫根目錄）僅為資訊。

## C. Single Writer / Lease（唯讀觀察）

- [ ] C1 `lease.eligibleForWrite` 恆為 `false`。沒有任何程式維護 `deploy-lease.json`，因此任何 `lease.decision` 都不代表寫入資格。
- [ ] C2 `lease.decision` 為 `HELD-BY-OTHER` 或 `INVALID-EVIDENCE` 時停止（exit 3），回報 HH。
- [ ] C3 `HELD-BY-THIS` 為漂移：HH 確認後才能續作。`UNVERIFIED`（對端離線、逾時、無 ssh.exe）、`UNCONFIGURED`、`NO-OWNERSHIP-SOURCE`：只是觀察；部署前需 HH 明確決定，本 PR 不提供寫入或接管指令。
- [ ] C4 `remote.evidence=INVALID`（回應結構異常、HEAD 不是 40 位小寫十六進位、Lease 空白、讀取失敗、非普通檔案、目錄不可用）視為無效證據，不得讀為 ABSENT，不得視為成功，需重跑。

## D. 部署（需 HH 本次授權）

PATH 預檢 → 靜止確認 → 安裝前清單 → 授權安裝 → 安裝後清單 → 完整性與相容性驗證 → Native Hook Trust Review → Smoke Test → 恢復背景活動。失敗即停止，依 SOP §4.3 保存證據及回滾，重測後再恢復。

- [ ] HH 已排除 PATH 漂移並重跑 A、B。-AddToPath 另含 pip 安裝，需獨立授權。
- [ ] HH 確認 Agent Bridge、其他 Agent、同步及編輯器寫入已暫停。安裝量測保留 .agent-bridge，備份後依 SOP §7.2 比對 quiet.json 和 before.json。

- [ ] 已核對兩機實際身分、各 runtime 版本、PATH 順序、舊啟動器及每個根的來源與責任。不能依 checker 欄位判自訂。
- [ ] 已關閉所有 Codex 與 Claude 對話及宿主，確認無 Hook、Writer、安裝、還原及待恢復交易。先檢查 `<home>-receipts` 的 ACL、連結、容量、私有快照及保留條件。
- [ ] 依 SOP §7.3 使用原 dune CLI。PUB-tool 的舊 Approval、Proof 與 Trust 另查。回滾前再次完整關閉，使用原 scope 與 --backup，確認 schema 及舊 CLI 拒寫條件。
- [ ] D1 HH 已授權本次切換（逐次授權，不沿用上週）。
- [ ] D2 `tools/Install-Dune.ps1 -CheckOnly` 結果已記錄。
- [ ] D3 只執行 `trustedToExecute=true` 的 Core。`intact=false` 的 Core 不執行、不安裝、不信任。
- [ ] D4 手動備份已完成：`installation.json`、各註冊專案的 `.claude\settings.local.json`（副本存於 `.local`）。安裝器自身的備份位置 `backups/<時間戳>/` 已記錄。
- [ ] 完成 SOP §7.2 的 `before.json`，備份 `CLAUDE.md` 及全域 `.claude\settings.json`、`.codex\hooks.json`，按登記逐檔授權。若涉及未授權的 PUB-tool，整批停止。
- [ ] D5 **專案 hook 設定的寫入已被明確授權**：安裝會改寫各註冊專案的 `.claude\settings.local.json`，須經 Native Hook Trust Review，並由 HH 逐次點名。未列明的專案與 OB-SF、PUB-tool 的正式 hook 設定不在授權內。
- [ ] D6 依 SOP §7.2 比對 `after.json`、安裝前清單及日誌，越界即停止。`readOnlyBoundary.unchanged=true` 只涵蓋檢查本身。

## E. 升級後核准

- [ ] HH 已重驗完整性並完成 Native Hook Trust Review。
- [ ] E1 `deep[].predictedApproval` 為 `current`（`PASS`）。若為 `stale` 或 `missing`（`REAPPROVAL-REQUIRED`），**HH 在終端機自行執行** `dune approve`；Agent 不代為核准。
- [ ] E2 核准前不以繞過 hook 代替；hook 未通過時記錄為預期的安全行為。

## F. Smoke Test

- [ ] HH 核對 Codex hooks/list 與 Claude /hooks，分別檢視兩事件。按 [U01–U14](docs/rc4-windows-uat.md) 比對 receipt 完整差集，缺裁定不得通過。
- [ ] F1 `git status` 乾淨。
- [ ] F2 已安裝 Core `--version` 正常（由 `smoke` 欄位證明，且只對 `trustedToExecute=true` 的 Core）。
- [ ] F3 `python -I -B -X utf8 -m unittest discover -s tests -p "test_*.py"` 通過；失敗時保存輸出，不得跳過測試。
- [ ] F4 `Invoke-CrossMachineCheck.ps1 -Json` 再跑一次，`verdict` 為 `OK`，或 `DRIFT` 的理由已記錄。

## G. 收尾

- [ ] 已核對殘留程序、工作區及還原清冊。依 SOP §8.1 只提報待人工清理項目，保留必要收據。
- [ ] G1 記錄本次 `refs`（worktree、local main、origin/main、installed Core 分別列出）與 `lease.decision`（觀察結果）。
- [ ] G2 記錄 NOT RUN 項目（遠端、離線、未授權）並列入 SOP §9。
- [ ] G3 保存本次 JSON 與測試輸出於本機（不放入 repo，除非 HH 要求）。

## 異常停止條件

- 任何 `BLOCKED`（含 `readOnlyBoundary.unchanged=false`）。
- 任何 `installed[].intact=false`。
- `dune` 解析為多個來源而無法說明。
- 需要 HH 授權的步驟未獲授權（包括專案 hook 設定的寫入）。
- 遠端狀態不明卻要寫入他機 lease。
