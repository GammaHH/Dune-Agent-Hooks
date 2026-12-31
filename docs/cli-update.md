# 用 dune 管理更新與復原

本指南供隔離驗收使用。正式發行清冊、簽署和發布管道仍待 HH 決定。請勿把這個候選版本套用在平日工作的帳號。

`dune` 是操作指令。Codex 和 Claude 執行的是已部署、釘選摘要的 Core。換一套 CLI 後，舊 Hook 仍指向舊 Core。只有另外執行 `update` 才會改動它們。這讓你可以先試用指令，再決定要不要更新 Hook。

## 第一次安裝

以下 PowerShell 7 範例假設你在隔離測試帳號，使用 Python 3.11 以上版本。先取得經獨立核准的安裝包及 SHA-256。不要從下載資料夾複製一份雜湊當作核准。測試用路徑必須是新目錄。範例使用完整執行檔路徑，不需要修改 PATH。

```powershell
$Lab = Join-Path $HOME 'Dune-Demo'
if (Test-Path -LiteralPath $Lab) { throw '請另選全新目錄' }
$Wheel = Read-Host '初始 wheel 的完整路徑'
$Pin = Read-Host '獨立取得的初始 wheel SHA-256'
if ($Pin -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash -LiteralPath $Wheel).Hash -ne $Pin) { throw '核對失敗' }
$Python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
& $Python -I -m venv "$Lab\cli"
if ($LASTEXITCODE -ne 0) { throw '無法建立隔離環境' }
& "$Lab\cli\Scripts\python.exe" -I -m pip --isolated --disable-pip-version-check install --no-index --no-deps $Wheel
if ($LASTEXITCODE -ne 0) { throw '初次安裝失敗' }
$Dune = "$Lab\cli\Scripts\dune.exe"
$State = "$Lab\state"
$Scope = @('--home', $State, '--agent', 'codex', '--global', '--agent-home', "$Lab\codex")
& $Dune --version
& $Dune inventory --home $State --codex-home "$Lab\codex" --claude-home "$Lab\claude"
```

若要在空白測試目錄建立首份設定，確認沒有既存定義後執行 `& $Dune install @Scope`。保留輸出的 `backup` 和 `rollback`。既有安裝請先閱讀下方的遷移指引。npm、系統 Python 及較早的 CLI 不會被這個流程覆寫。

## 升級指令本身

請向驗收負責人索取測試 wheel、清冊，以及經另一可信管道核定的**清冊** SHA-256。核准資料應附目標版本。沒有可信 pin 就停在這一步。程式不會搜尋網路、選用 main、尋找最新版本或定期執行。

```powershell
$Release = @('--version', (Read-Host '核准版本'), '--wheel', (Read-Host '測試 wheel'),
             '--manifest', (Read-Host '清冊路徑'), '--pin', (Read-Host '獨立核准的清冊 SHA-256'))
$UpgradePlan = & $Dune upgrade --check @Release | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$UpgradePlan.planId) { throw '請核對來源、版本與指令路徑' }
$UpgradePlan | Format-List
```

閱讀 `current`、`target`、`launcher`、`wheel` 和 `bundledCore`。若顯示 `NO_CHANGE` 就不必切換。若提示多個入口，執行 `Get-Command dune -All` 核對，請管理人釐清歸屬。只有在決定採用該版本後，才執行下一段。

```powershell
$Upgrade = & $Dune upgrade @Release --plan-id $UpgradePlan.planId | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { & $Dune upgrade --status; throw '切換未完成' }
$Upgrade | Format-List
& $Dune --version
```

請保留 `transaction`。原始執行檔、Python 和舊版本目錄均保留，日後仍可能用於復原。測試支援獨立 pip venv、無相依套件的純 Python wheel、正式版本及 `-rc.N`。

## 分開更新 Hook

關閉雙方宿主，在同一個測試帳號執行。檢查其他專案可重複使用 `--inspect-root` 加入確切 Git 根目錄。盤點涵蓋預設或指定設定檔、登記及明列的根，其他使用者和未提供的專案仍需另查。

```powershell
$Preview = & $Dune update --check @Scope | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '預覽失敗' }
$Preview | Select-Object summary, targetVersion, agentCount, projectCount, trust, next
$Preview.files | Format-Table decision, path
$Preview.projects | Format-List
if (!$Preview.previewComplete -or !$Preview.planComplete -or !$Preview.planId) {
    $Preview.issues
    throw '請先排除不完整或需要修復的項目'
}
```

| decision | 如何處理 |
|---|---|
| CREATE | 首次建立，確認每個新路徑。空白全域目標需要計畫 ID 或使用 install |
| UPDATE | 核對舊版本、目標摘要和指令變更 |
| REPAIR | 檢查遺失的精確 Core 副本或解譯器。先釐清損壞原因 |
| NO_CHANGE | 預定保留，無需寫入 |
| MIGRATION_REQUIRED | 保留舊設定，改用具名遷移預覽 |
| BLOCKED | 保留證據，釐清來源、登記、權限或待復原交易 |

僅在決定套用此份預覽後執行。每次預覽都會產生計畫識別碼。設定、登記、版本或寫入前提改變時請重新預覽。

```powershell
$Update = & $Dune update @Scope --plan-id $Preview.planId | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '請檢查錯誤及待復原交易' }
$Update | Format-List
```

原有 `dune update --check --all`、`dune update --all` 保留。批次只更新已登錄範圍，發現額外未登錄的 Dune 定義會阻擋。舊式無識別碼呼叫會重新建立本次計畫，無法比對先前另一個程序看過的清單。跨程序請帶上 `--plan-id`。同版異碼仍要人工確認，`--accept-core` 不能用來降版。

## 遷移舊安裝

先保存原設定、舊 Core 與清單，確認每一個依賴全域 Hook 的專案。未登錄的舊 Codex 需要同時符合已知來源、完整兩事件和受支援命令形態。只有單一事件、重複、已改寫、缺少檔案或來源不明時，保留原檔交由所有人審查。Claude 的已登錄舊版可另外指定 `--agent claude --project <根目錄>`。一次只處理一個範圍。

```powershell
$Root = Read-Host '隔離專案的 Git 根目錄'
$Legacy = & $Dune migrate --check @Scope --inspect-root $Root | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$Legacy.planComplete) { $Legacy.issues; throw '需要人工審查' }
$Legacy | ConvertTo-Json -Depth 12
```

確認差異與舊副本位置後，才使用 `& $Dune migrate @Scope --inspect-root $Root --plan-id $Legacy.planId`。專案規則、排除條件、Adapter 和 checker 保留原位。以內容來源判定管理責任，無法辨識的 checker 不自動接管。遷移不會複製信任或重新核准。實際宿主的 Stop 與 SubagentStop 都需逐一人工審查，原生執行驗收另行安排。

## 失敗與復原

關閉宿主，先保存現況與新舊版本。讀取 `& $Dune upgrade --status` 和 `& $Dune recovery --home $State --backup $Update.backup`。若套用中斷，從錯誤列出的備份位置或 `update --check --all` 的 `recoveryRequired` 取得目錄。遇到鎖、檔案獨立變更、備份缺件或損壞就保留現況，請管理人查證，不手動刪鎖或覆蓋。

依相反順序復原。只執行本次有變更的步驟。若曾更新多個 Hook 交易，逐一由新到舊恢復後再切換 CLI。

```powershell
& $Dune restore @Scope --backup $Update.backup
if ($LASTEXITCODE -ne 0) { throw '先處理 Hook 復原' }
& $Dune upgrade --rollback $Upgrade.transaction
if ($LASTEXITCODE -ne 0) { throw '保留原槽與交易記錄，交由人工處理' }
& $Dune --version
& $Dune update --check @Scope
```

批次交易的 restore 也要使用原本的 `--all --home`。還原後重新審閱原生命令與專案核准狀態。CLI 及 Hook 各有自己的交易日誌。它們沒有跨程序的一次性原子回滾保證，也不會備份系統 PATH、ACL 或原生信任。
