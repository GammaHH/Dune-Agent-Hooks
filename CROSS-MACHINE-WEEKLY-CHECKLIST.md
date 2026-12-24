# 每週切換 Checklist（Dune 跨機）

詳細說明見 [CROSS-MACHINE-DEPLOYMENT-SOP.md](CROSS-MACHINE-DEPLOYMENT-SOP.md)。每一項勾選前先寫下結果（PASS / FAIL / NOT RUN）與證據位置。`NOT RUN` 不算通過。

## A. 切換前（在即將接手的主機上）

- [ ] A1 `git -C <repo> status --porcelain` 為空（工作樹乾淨）。
- [ ] A2 `git -C <repo> rev-parse main` 與 `origin/main` 相同（離線時記 NOT RUN，不得推定）。
- [ ] A3 `pwsh -NoProfile -File tools/deploy/Invoke-WeeklySwitch.ps1 -RemoteAlias <桌機別名> -RemoteRepo <桌機 repo 路徑> -Json` 執行完成，保存 JSON。此入口只在 DRIFT 時自動加上 `-Deep`。
- [ ] A4 `verdict` 判讀：
  - `OK`（exit 0）→ 繼續 B。
  - `DRIFT`（exit 2）→ 執行 `-Deep`，依 SOP §4.2 處理；未處理前不進入 C。
  - `BLOCKED`（exit 3）→ **停止**。Lease 被他機持有或無法解讀，回報 HH。

## B. 版本與路徑核對（只讀）

- [ ] B1 `repo.coreSha256` 與 `installed[].folderSha` 相同（Core 與 main 一致）。
- [ ] B2 `installed[].intact=true`（Core 目錄名等於檔案 SHA-256）。
- [ ] B3 `smoke.exit=0` 且 `smoke.version` 為預期版本。
- [ ] B4 `path.duneCommands` 恰好一個來源；`path.scriptsOnPath=true`。
- [ ] B5 `dune` 不在 PATH 時，記錄為 PATH 漂移，不以手動修改 PATH 代替（需 HH 授權才能用 `Install-Dune.ps1 -AddToPath`）。
- [ ] B6 Skills 與 Adapters：同一 commit、工作樹乾淨；各專案 `dune policy inspect` 無異常。
- [ ] B7 `-Deep` 時 `deep.policyCompatExit=0`，輸出含 `writes: none` 與 `approvalGranted: false`。

## C. Single Writer / Lease（唯讀）

- [ ] C1 `lease.decision` 為 `FREE` 或 `HELD-BY-THIS`。
- [ ] C2 `UNVERIFIED`（對端離線、未設定或回應不完整）：不視為 FREE；部署前需 HH 明確決定，本 PR 不提供寫入或接管指令。
- [ ] C3 `HELD-BY-OTHER` 或 `UNREADABLE`：停止，回報 HH。
- [ ] C4 `remote.state=INCOMPLETE` 時，不得讀為 ABSENT，依 UNVERIFIED 處理。

## D. 部署（需 HH 本次授權）

- [ ] D1 HH 已授權本次切換（逐次授權，不沿用上週）。
- [ ] D2 `tools/Install-Dune.ps1 -CheckOnly` 結果已記錄。
- [ ] D3 只執行 `hash` 驗證通過的 Core；`installed[].intact=false` 的 Core 不執行、不安裝、不信任。
- [ ] D4 安裝或更新已完成，備份位置已記錄（`backups/<時間戳>/`）。
- [ ] D5 未修改使用者 hook 設定、OB-SF 或其他專案工作樹（若需要，另取得授權）。

## E. Smoke Test

- [ ] E1 `git status` 乾淨。
- [ ] E2 已安裝 Core `--version` 正常。
- [ ] E3 `python -X utf8 -m unittest discover -s tests -p "test_*.py"` 通過；失敗時保存輸出，不得跳過測試。
- [ ] E4 `Invoke-CrossMachineCheck.ps1 -Json` 再跑一次，`verdict` 為 `OK`，或 `DRIFT` 的理由已記錄。

## F. 收尾

- [ ] F1 記錄本次 `lease.decision` 與 `refs`（worktree、local main、origin/main、installed Core 分別列出）。
- [ ] F2 記錄 NOT RUN 項目（遠端、離線、未授權）並列入 SOP §8。
- [ ] F3 保存本次 JSON 與測試輸出於本機（不放入 repo，除非 HH 要求）。

## 異常停止條件

- 任何 `BLOCKED`。
- 任何 `installed[].intact=false`。
- `dune` 解析為多個來源而無法說明。
- 需要 HH 授權的步驟未獲授權。
- 遠端狀態不明卻要寫入他機 lease。
