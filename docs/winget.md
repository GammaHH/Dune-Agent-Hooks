# WinGet 套件

狀態：尚未送審，沒有公開索引。目前只有候選 manifest 與拋棄式環境的驗證。以下命令在上架並可由索引查到之後才可使用：

```powershell
winget install --id GammaHH.Dune --exact --source winget
```

## 安裝來源

WinGet 使用與 GitHub Release 相同的 `dune-<版本>-windows-x64-setup.exe`。wheel 不是 WinGet 安裝器，不會寫進 manifest。

| 項目 | 說明 |
|---|---|
| 範圍 | 目前使用者，不需管理員權限，Windows 10 1809 以上 x64 |
| Python | 安裝檔內含 Python Software Foundation 發行的版本，採 PSF 授權，版本固定在 `tools/windows/toolchain.lock.json` |
| PowerShell 7 | 不需要 |
| Git | 專案檢查需要。安裝與更新 CLI 不需要 |
| 體積 | 下載約 13 MB，每個安裝版本約占 60 MB |
| 離線 | 取得安裝檔後可離線安裝。WinGet 下載需要網路 |
| Python 更新 | 隨新版安裝檔提供。`dune upgrade` 不更新 Python |

Python 出現安全修補時，要更新鎖定檔、重新建置並發行新的安裝檔版本。

## 更新由誰負責

WinGet 負責安裝檔、內附 Python 與啟動器。`dune upgrade` 負責同一啟動器內的 CLI slot。

| 情況 | 結果 |
|---|---|
| WinGet 版本較新 | 建立新的版本資料夾並切換。舊資料夾與其 slot、回退紀錄保留 |
| slot 版本較新 | 登記新的安裝檔，但保留目前的 `dune`，並說明原因 |
| CLI 交易中斷或正在寫入 | 保留目前的 `dune`。處理完 `dune upgrade --status` 後重新執行安裝檔 |
| 重裝相同版本 | 沿用既有資料夾，不重寫 slot |

無論是否切換，Windows 安裝紀錄都會更新為該安裝檔的版本，所以 WinGet 不會重複提示同一版。`dune upgrade` 不修改安裝紀錄，WinGet 之後可能提示一個已透過 slot 使用的版本。安裝它只會換成新的啟動器。

已部署的 Hook 記錄舊版本資料夾的 Python，因此 WinGet 更新不影響它們。需要更新 Hook 時執行 `dune update --check --all`。

## 名稱衝突

2027-01-02 查詢 WinGet 公開來源，沒有 `GammaHH.Dune`，也沒有登記 `dune` 指令的套件。OCaml 的建置工具同樣叫 `dune`，可能已在使用者的 PATH。安裝程式把自己的資料夾加在最後，不覆蓋其他指令，並回報其位置。這時請用 `%LOCALAPPDATA%\Programs\Dune\bin\dune.exe` 的完整路徑。

## 產生與驗證 manifest

正式 manifest 只能由通過簽章驗證的發行資料夾產生。網址固定為該版本 tag 的 GitHub 資產，摘要取自最終簽署後的檔案。沒有正式信任根與授權時，工具會拒絕。

```powershell
python -X utf8 tools/release/winget_manifest.py D:\release --out D:\manifest --license <SPDX>
winget validate --manifest D:\manifest
```

候選 manifest 只接受 `http://127.0.0.1` 網址，每個檔案開頭都標示 `TEST CANDIDATE`。

`tools/release/Invoke-WinGetUat.ps1` 在拋棄式 Windows 執行驗證、安裝、重裝、升級、解除安裝與再次安裝。它會開啟 WinGet 的本機 manifest 設定，所以不可在日常電腦執行。腳本發現既有 Dune 資料時會拒絕。

## 送審

需 Γ 逐次核准，本專案的工具不會自動送出。

1. 確認 GitHub Release 已公開，從另一台電腦下載安裝檔並比對摘要。
2. 產生 manifest，執行 `winget validate`，再於乾淨的 Windows Sandbox 或虛擬機安裝。
3. 依 [winget-pkgs 驗證規則](https://github.com/microsoft/winget-pkgs/blob/master/doc/Validation.md)，把三個檔案放入 `manifests/g/GammaHH/Dune/<版本>/` 並建立 PR。
4. 合併後等待索引更新，用 `winget show --id GammaHH.Dune --exact` 確認。
5. 在乾淨電腦實測公開命令，再更新本頁狀態。

審核會以多個防毒引擎掃描安裝檔。未簽章的安裝檔較容易被誤判。
