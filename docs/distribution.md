# Dune CLI 的安裝、更新與發行

狀態：工程候選。目前沒有正式版本、正式簽署金鑰或公開下載。`trust.py` 的正式信任根是空的，所以線上更新會直接拒絕。以下的使用步驟在 Γ 完成文末決策後才生效。

WinGet 的更新分工與送審步驟見 [winget.md](winget.md)。

## 使用者操作

### 在 Windows x64 安裝

1. 從 GitHub Release 的固定版本頁面下載 `dune-<版本>-windows-x64-setup.exe`。
2. 執行。不需要管理員權限、Python 或 PowerShell 7。
3. 開啟新的終端機，執行 `dune --version`。

無人值守安裝可加上 `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`。結束碼 0 代表完成，10 代表未啟用，細節在 `%LOCALAPPDATA%\Programs\Dune\install-report.json` 或 `/LOG` 指定的紀錄。

第一次下載時，電腦上還沒有 Dune 的信任根。請用下列其中一種方式核對，不要只比對同一頁面上的 `SHA256SUMS`：

- 安裝檔的 Authenticode 簽章（需 Γ 先決定是否取得憑證）。
- WinGet 社群來源的摘要（需先上架）。
- 從 Release 以外的管道取得公開金鑰，再用系統的 `ssh-keygen` 驗證清冊，並比對清冊內的安裝檔摘要：

```powershell
cmd /c 'ssh-keygen -Y verify -f allowed_signers -I <簽署人> -n dune-release -s dune-release.json.sig < dune-release.json'
```

Linux、macOS、npm 與自建 venv 的流程不變，見 [cli-update.md](cli-update.md) 與 [npm.md](npm.md)。

### 更新 CLI

```powershell
dune upgrade --check     # 查詢並顯示計畫，不寫入
dune upgrade             # 顯示版本與影響範圍，輸入 upgrade 後才切換
```

非互動環境要先執行 `--check`，再帶上同一份計畫的識別碼：`dune upgrade --plan-id <ID>`。來源、版本、清冊或內容有任何改變，舊識別碼就會失效。

| 選項 | 用途 |
|---|---|
| `--channel preview` | 納入 `-rc.N` 預發版。預設只看正式版 |
| `--version X` | 指定版本。不能用來降版 |
| `--bundle 資料夾` | 離線驗證並使用同一組簽署檔案 |
| `--manifest --pin --wheel` | 原有的人工核准流程，行為不變 |

| decision | 意義 |
|---|---|
| UPDATE | 已驗證，可以切換 |
| NO_CHANGE | 已是最新。`installedIsNewer` 為 true 代表目前版本較新 |
| NO_RELEASE | 沒有適用的簽署版本。`ignored` 列出略過原因 |

驗證失敗會停止，不會改用較舊的版本。離線、逾時、限流與下載中斷都會回報原因，目前版本不受影響。

### 更新 Hook

更新 CLI 不會改動 Hook、核准紀錄或原生信任。需要時另外執行 `dune update --check --all` 與 `dune update --all`。

### 回退

- 復原一次 `dune upgrade`：`dune upgrade --status` 查出識別碼，再執行 `dune upgrade --rollback <ID>`。
- 退回先前安裝檔的版本：每版各有獨立資料夾，以下指令會明確切換。

```powershell
$App = "$env:LOCALAPPDATA\Programs\Dune"
Get-ChildItem "$App\versions" -Name
$Old = '<上面列出的資料夾名稱>'
& "$App\versions\$Old\runtime\python.exe" -I "$App\versions\$Old\setup_dune.py" activate --app $App --id $Old
```

### 解除安裝

由 Windows「已安裝的應用程式」移除。若有 Hook 仍使用某一版的直譯器，該版會保留，並在 `RETAINED.txt` 說明移除方法。設定檔無法讀取或登錄的專案離線時，一律全部保留。`~/.dune-hooks` 不會刪除。

檢查範圍是預設或環境變數指定的 Codex、Claude 設定，以及已登錄的 Claude 專案。用 `--home` 或 `--agent-home` 放在其他位置的 Hook 不在範圍內，解除安裝前請先自行移除。

## 從 0.3.0-rc.4 轉換

`dune upgrade` 一律由 venv 內最初安裝的啟動器執行，切換 slot 不會更新它。因此 rc.4 就算換到新 slot，也不會得到線上查詢能力。轉換方式是並存安裝：

1. 執行新安裝檔。它使用另一個資料夾，不碰原 venv。
2. 原本的 `dune` 若在 PATH 前面，會繼續優先。安裝程式會回報其位置，由使用者決定何時移除該 PATH 項目。
3. 原 venv 必須保留，直到沒有 Hook 使用它的 Python，而且不再需要它的回退紀錄。

禁止在原 venv 執行 `pip install --upgrade`，這會改變啟動器身分，使既有 slot 與回退失效。

## 設計決策

**版本對應。** CLI、Core、wheel、npm 與安裝檔使用同一個版本號。`core.VERSION` 寫在凍結的 `core.py`，驗證器也要求 wheel 版本與它一致。所以發行新版必須改這一行，這是待 Γ 核准的最小 Core 變更。`0.3.0-rc.4` 已代表另一組內容，`0.4.0-rc.1` 是合成測試版，兩者都列為保留，封裝工具與客戶端都會拒絕。

**版本資料夾。** 每個安裝版本包含自己的 Python、venv 與升級 slot，建立後不改寫。Hook 記錄的是該 venv 的直譯器路徑，因此新版安裝不會影響已部署的 Hook。`bin\dune.exe` 是目前版本啟動器的逐位元副本，只有這個資料夾在 PATH 上。

**簽署清冊。** `dune-release.json` 固定版本、通道、commit、期限、撤銷清單、所有資產摘要，以及各平台的清冊。客戶端先驗簽章，再把平台清冊交給原有的離線驗證器。驗簽使用系統的 `ssh-keygen`，只從系統目錄執行，不查 PATH。Windows 10 1809 以後通常已內建 OpenSSH 用戶端，缺少時會提示安裝。

**信任根。** 公開金鑰隨原始碼審查，編入 `trust.py`。沒有選項、環境變數或檔案可以新增金鑰。測試套件使用 `purpose: test`，正式版會拒收。反之亦然。

**撤銷的限制。** 新清冊可撤銷舊版本。能控制 GitHub 帳號但沒有金鑰的攻擊者，仍可隱藏新版，最長到清冊到期。金鑰本身外洩時，要發行移除該金鑰的新安裝檔，已安裝的舊版在更新前仍信任它。

**Schema v1。** CLI 切換沿用既有交易與鎖定。已知限制不變：清冊日誌無法單獨證明某個自洽子集沒有遺漏。本輪不擴張交易格式。

## 建置

```powershell
python -m pip install setuptools==84.0.0
./tools/release/Get-Toolchain.ps1 -Out D:\tools
python -X utf8 tools/release/build_release.py --out D:\release --runtime D:\tools\python.nupkg --innosetup D:\tools\innosetup.nupkg
python -X utf8 tools/release/verify_release.py D:\release --unsigned
```

建置只讀取指定 commit，不含工作樹的變更。時間戳取自 commit。相同工具版本重複建置會得到相同位元組，加上 Authenticode 後則會不同，所以簽署清冊必須在安裝檔簽章之後產生。

正式發行依序為：無特權建置、Authenticode（若採用）、離線簽署清冊、`verify_release.py` 驗證、Γ 核准、建立 Release。CI 沒有發行權限，也不接觸金鑰：

```powershell
ssh-keygen -Y sign -f <離線金鑰> -n dune-release dune-release.json
python -X utf8 tools/release/verify_release.py D:\release
./tools/release/Publish-Release.ps1 -Folder D:\release               # 預設只驗證並列出計畫
./tools/release/Publish-Release.ps1 -Folder D:\release -CreateDraft  # 由 Γ 執行，只建立草稿
```

## 待 Γ 裁定

| 項目 | 建議 | 未決定時的影響 |
|---|---|---|
| 第一個正式版本號 | `0.4.0`，含 `core.VERSION` 一行變更 | 封裝工具拒絕產生正式版 |
| 公開授權 | 選定並加入 `LICENSE` | 無法正式封裝，WinGet 也要求此欄位 |
| 簽署人與信任根 | 兩把離線 Ed25519：現用與備用，私鑰分開存放 | 線上與 `--bundle` 更新關閉 |
| 輪替 | 備用金鑰隨版本預先編入，輪替時加入下一把 | 無 |
| 清冊期限 | 180 天，到期前重新簽署 | 預設 180 天 |
| Authenticode | 取得憑證，降低 SmartScreen 警告 | 安裝檔顯示未知發行者 |
| Release 發布與 WinGet 送審 | 審查通過後逐次核准 | 維持未發布 |

加入 `LICENSE` 時要留意：setuptools 會把它放進 wheel 的 `dist-info/licenses`，現行驗證器會拒收這個額外檔案。需在同一次變更中一併處理。
