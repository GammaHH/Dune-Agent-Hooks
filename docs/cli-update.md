# 用 dune 管理更新與復原

簽署版本的安裝與線上更新請看 [distribution.md](distribution.md)。本指南說明人工核准清冊的離線流程，以及 Hook 的更新。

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

保留初始 venv 與啟動器。禁止在該 venv 直接用 pip upgrade 或重裝套件，這會改變 bootstrap 身分並可能使既有槽無法啟動或回退。Hook 更新後也可能使用該 venv 的 Python，刪除環境會讓 Hook 無法執行。預覽請比對各 scope 的 interpreterBefore、interpreterAfter。

`dune-hooks` 固定使用初始 Core，不跟隨 CLI 槽。`dune-hooks update --registered` 只處理登錄範圍，預設設定另有未登錄定義會拒絕。直接指定空白目標不提供計畫同意保護。請用 `dune update --check --all` 或具名預覽。

### 隔離驗收清冊

由封裝者在與驗收端相同平台、架構及 Python 次版本，以以下 Python 程式產生 JSON。輸入依序為已審查的 wheel、版本（例如 0.4.0-rc.1）、新清冊路徑。僅供隔離演練。驗收者另行核對版本、來源、有效期、撤銷狀態、wheel 及 Core，再從獨立管道取得核准的清冊摘要。程式輸出的摘要本身不代表核准。

```python
import hashlib, json, platform, sys, time, zipfile
from pathlib import Path

wheel, version, dest = sys.argv[1:]
data = Path(wheel).read_bytes()
with zipfile.ZipFile(wheel) as archive:
    core = archive.read('dune_hooks/core.py')
manifest = dict(format=1, version=version, platform=sys.platform, machine=platform.machine(),
                python=list(sys.version_info[:2]), expires=int(time.time()) + 86400,
                revoked=False, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                core=hashlib.sha256(core).hexdigest())
raw = json.dumps(manifest, sort_keys=True).encode('utf-8')
with open(dest, 'xb') as out:
    out.write(raw)
print(hashlib.sha256(raw).hexdigest())
```


請向驗收負責人索取測試 wheel、清冊，以及經另一可信管道核定的**清冊** SHA-256。核准資料應附目標版本。沒有可信 pin 就停在這一步。使用 `--manifest`、`--pin` 與 `--wheel` 時，程式不會搜尋網路。任何流程都不會選用 main 或定期執行。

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
$Preview.scopes | Format-List scope, decision, interpreterBefore, interpreterAfter, interpreterWarning
$RepairOnly = $Preview.scopes.Count -gt 0 -and @($Preview.scopes | Where-Object decision -ne 'REPAIR').Count -eq 0
if (!$Preview.planComplete -or !$Preview.planId -or (!$Preview.previewComplete -and !$RepairOnly)) {
    $Preview.issues
    throw '請先排除不完整或需要修復的項目'
}
```

| decision | 如何處理 |
|---|---|
| CREATE | 首次建立，確認每個新路徑。空白全域目標需要計畫 ID 或使用 install |
| UPDATE | 核對舊版本、目標摘要和指令變更 |
| REPAIR | 原況診斷 previewComplete 可為 false。僅限全部都是 REPAIR、planComplete 為 true 且有計畫 ID 時，逐項審閱 issues。檢查遺失的精確 Core 副本或解譯器。先釐清損壞原因 |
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

若專案永久刪除，先確認路徑與核准紀錄，另行審閱 `dune release --project <原始完整路徑> --home <狀態目錄>`，再重新預覽。暫時離線請恢復存取。

## 遷移舊安裝

migrate 檢查具名範圍、報告列出的核准專案、已登錄 Claude 專案與逐一提供的 `--inspect-root`。不遍搜磁碟、其他設定檔或驗證宿主信任。Windows 前身必須符合已核對的兩個單一定義、精確 Core 摘要與同一來源 Python312，未知參數或額外命令欄位會拒絕。真機遷移與原生驗收尚未執行。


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

CLI 強制中斷後，用專用啟動器完整路徑執行 `dune upgrade --status`。PATH 上有其他入口只會警告。writer 為 true 時停止操作，等待寫入者完成。新版的 writer.guard 是常駐檔，鎖由系統在程序結束時釋放，不要刪除。舊版 operation.lock 須人工核查。未發布的 drafts 不影響重試。有 pending 時仍可查版本、diagnose、recovery 和 restore。確認沒有寫入者且 canRollback 為 true 後，使用該筆 rollback 命令，再確認 canContinue 和 `dune --version`。沒有待處理項目可重新預覽。歷史備份或槽損壞會限制該次回退，保留錯誤紀錄。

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
