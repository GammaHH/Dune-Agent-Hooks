# Dune Agent Hooks

[English](README.md) | 繁體中文

Dune 讓 Claude Code 與 Codex 在結束一輪工作前，先檢查自己的成果。Agent 要停下來時，Dune 會執行專案的規則；
有規則不通過，Agent 只會被要求修正一次，再失敗就以「驗收未完成」收尾，不會無限迴圈。
**專案自訂檢查需經你核准才會執行。**

[rc.4 驗收與復原](docs/rc4.md) 說明裁定收據、舊版寫入防護與原生信任審查。回滾前請先關閉兩個宿主的所有對話。

一份 Dune 安裝可服務所有專案。規則寫在各專案的 `.dune-hook.json`，Hook 則從一份不可變、
以 SHA-256 釘選的 Core 副本執行，專案本身無法改動檢查自己的程式碼。

## dune init 預設草擬的三項規則

[Canonical Dune Skill](docs/skill.md) 以實際能力盤點準備自然語言提案，
支援六項規則的新增、修改與移除，也會說明不支援的要求。
由單一來源產生 Codex／Claude 安裝用副本，須明確安裝及呼叫。
原生 Skill 載入與理解品質仍須人工評估。唯讀指令 `dune policy discover`
和 `dune policy review --proposal <file>` 不會啟用規則或授予核准。

| 規則 | 檢查內容 |
| --- | --- |
| **comments** | 自核准的基準 commit 之後，不得新增註解或 docstring。 |
| **sha256** | 受保護檔案（治理文件、測試、建置設定、驗收腳本）必須維持核准時的 SHA-256。 |
| **evidence** | 修改涵蓋範圍內的檔案後，必須有一份最新、成功、保存在本機的核准命令（測試、建置）執行紀錄。 |

`dune init` 會依專案內容草擬這三項規則，由你審閱後核准。需要更多檢查的專案仍可自備 checker
（見 [docs/contracts.md](docs/contracts.md)）。

### 選用的 Python API 限制

在 `rules` 下加入 `restrictedApis`，即可檢查新增的 Python `eval` 與 `exec` 呼叫。
`base` 須填入核准基準的完整 commit ID。可用 `"apis": ["eval"]` 只限制單一 API，
或用 `include`、`exclude` 路徑模式縮小該規則的範圍。先執行
`dune check --mode inventory` 盤點既有呼叫，再審閱 adapter 並為各 Agent 重新核准，
讓 Stop 套用新規則。

檢查器辨識 `.py` 檔案中的直接呼叫、`builtins.eval`、`builtins.exec` 及明確匯入的別名。
`ast.literal_eval`、`compile` 和 subprocess 呼叫不在限制範圍內。
確認命中受限的呼叫時可阻擋驗收。若不同分支對同一名稱的綁定不同，`dune check` 會在
`advisories` 列出可能的呼叫，Stop 只提示，不會因此阻擋。確認與受限 API 無關的綁定不會列出。
動態查找和複雜的名稱重新綁定可能造成漏報或誤報。詳見[設定範例與限制](docs/cli.md#python-restricted-apis)。

### 選用的例外處理與同步延遲規則

`exceptionHandlers` 與 `restrictedDelays` 各自接受核准的 `base`、`include` 和
`exclude`。兩項規則都不會由 `dune init` 自動啟用，修改 adapter 後須為各 Agent 審閱並核准。

- `exceptionHandlers` 阻擋僅由 `pass` 和獨立 ellipsis 組成的 handler。只有 continue 或
  return None 的 handler 僅提示。具有實質恢復、清理或 raise 的 handler 不符合這些模式。
- `restrictedDelays` 阻擋確認為 `time.sleep` 的呼叫，含明確匯入的別名。綁定不確定時僅提示。
  可明確核准規則自身的路徑例外，但不會因此宣稱其中所有延遲都有必要。

### 選用的依賴邊界規則

`dependencyBoundaries` 讓專案宣告「某區域不得匯入另一區域，除非經由已核准的介面」。每條邊界有 `from`、`forbid` 與選用的 `allow`，另有 `base`、`include`、`exclude`、`roots`（Python 來源目錄）、`aliases`（JavaScript 路徑前綴）與 `onUnresolved`。只判斷靜態、字面的匯入；只檢查自核准 base 之後變更的檔案；base 時就已存在的匯入邊視為既有而容忍，因此新違規不能躲在舊違規後面。無法解析的匯入（非字面的 `import()`、動態 `import_module`、找不到的相對目標）預設僅提示，`onUnresolved` 為 `
兩項規則均只讀取 Python 原始碼，不執行 fixture。Logging-only 判定延後處理，
非同步等待、join 與 Agent 指令不在範圍內。詳見[設定與基準語意](docs/cli.md#stage-2b-python-rules)。

## 系統需求

- Python 3.11 以上與 Git。Dune 只使用 Python 標準函式庫，不用任何模型或網路服務。
- Claude Code 和／或 Codex CLI。
- Windows：安裝腳本需要 PowerShell 7。已在 Windows 與 Linux 測試。
- 選用：若 evidence 命令使用 `npm`，需要 Node.js／npm。

## 安裝 `dune` 指令（Windows）

在本專案的 checkout 內，以 PowerShell 7 執行：

```powershell
& '.\tools\Install-Dune.ps1'              # pip install --user，然後輸出 PATH 報告
dune --version
```

若找不到 `dune`，報告會列出使用者 Scripts 資料夾與修正方式。你可以加 `-AddToPath` 重新執行
（只有加這個參數才會修改**使用者**層級的 PATH），或自行加入該資料夾，然後開新的終端機：

```powershell
& '.\tools\Install-Dune.ps1' -CheckOnly   # 只回報，不安裝
& '.\tools\Install-Dune.ps1' -AddToPath
```

其他系統：`python -m pip install --user .`，並確認印出的 Scripts 資料夾在 `PATH` 中。
隨時可用 `dune diagnose --all` 查看 `cli.onPath`。

Dune 的狀態存放在 `~/.dune-hooks`（可用 `--home` 覆寫）。Agent home 預設為 `$CODEX_HOME` 或 `~/.codex`，
以及 `$CLAUDE_CONFIG_DIR` 或 `~/.claude`（可用 `--agent-home` 覆寫）。checkout 只是 pip 的來源，
安裝後可以移動或刪除。

## 快速開始

在專案的 Git 根目錄（worktree 根目錄亦可）：

```powershell
dune init                     # 預覽三項規則；輸入 "write" 建立 .dune-hook.json
git add .dune-hook.json .gitignore
git commit -m "Add Dune governance"
```

接著為你的 Agent 註冊 Hook 並核准（見下兩節）。`dune init` 不會覆寫既有 adapter、不會執行任何命令，
也不會核准任何東西。無法可靠設定的規則會列為「待配置」並排除，不會被悄悄啟用。

草案內容：

- **comments**：基準為目前的 `HEAD`；強制檢查 Python、Java、Go，專案中的其他語言只列為「僅回報」。
- **sha256**：治理文件、workflow、驗收腳本、建置設定與測試檔，附其雜湊。`AGENTS.md`、`CLAUDE.md`、
  `.gitignore` 由 Dune 寫入，所以不會被釘選。可用 `--pin GLOB`、`--unpin GLOB`、`--skip RULE` 調整。
- **evidence**：既有的 `unittest`／`pytest` 測試、`npm test`／`npm run build`（巢狀資料夾會變成
  `npm --prefix frontend test`／`run build`）與 `*accept*.py` 腳本。紀錄放在 `.dune-evidence/`，
  `init` 會把它加入 `.gitignore`。

## Claude Code：專案內安裝

只替這個專案註冊 Hook，寫入 `.claude/settings.local.json`（每台電腦各自一份，不提交）：

```powershell
Add-Content .gitignore '.claude/settings.local.json'   # 必要：該檔案必須被 git 忽略
dune install --agent claude --project                  # 同時寫入 CLAUDE.md 的 guidance 區塊
dune approve --agent claude                            # 顯示雜湊、規則與命令；輸入 "approve"
dune record --agent claude                             # 執行已核准的 evidence 命令
dune diagnose                                          # 確認一切為最新
```

接著在 Claude Code 以 `/hooks` 審閱新 Hook；Dune 不會授予 native trust。若要一次涵蓋所有專案，
改用 `dune install --agent claude --global`（使用者層級的 `settings.json`）。

## Codex：全域 Hook 與專案 Guidance

Codex 需要先有使用者層級的 Hook，再為各專案寫入 `AGENTS.md` 的 guidance 區塊：

```powershell
dune install --agent codex --global     # 使用者 Hook，位於 $CODEX_HOME/hooks.json
dune install --agent codex --project    # 此專案 AGENTS.md 的 guidance 區塊
dune approve --agent codex
dune record --agent codex
```

Codex 另外要求專案已被 native 信任（專案在 `config.toml` 中 `trust_level = "trusted"`），
並在 Codex 的 `/hooks` 審閱新 Hook。在那之前，Stop Hook 會回報專案「未完成」，而不是略過。

## 在另一台電腦部署既有專案

已提交的 `.dune-hook.json` 帶有治理基準（comments 基準、pin、命令）。核准、evidence 紀錄與
native trust 屬於各台電腦本機，不會被複製。

```powershell
git clone <repo-url>; cd <repo>
dune install --agent claude --project    # 或：--agent codex --global，再 --agent codex --project
dune diagnose                            # 列出缺少的項目與下一個命令
dune approve --agent claude
dune record --agent claude
```

`dune diagnose` 會指出常見問題：淺層 clone 缺少 comments 基準 commit（`git fetch --unshallow`）、
檔案只因 CRLF／LF 換行不同而雜湊不一致（請修正 checkout 的換行設定，不要重新 pin）、
受保護檔案被改動或不存在、缺少執行檔或 `node_modules`（例如 `npm ci`），以及過期的 evidence。
以路徑寫成的執行檔（`.venv/Scripts/python`）會從專案根目錄解析。

## 常用指令

專案類指令作用於目前目錄所屬的 Git 根目錄，或 `--project PATH` 指定的專案。

| 指令 | 用途 |
| --- | --- |
| `dune init` | 預覽並建立 `.dune-hook.json`（`--write` 略過確認；`--skip`、`--pin`、`--unpin`、`--comments-exclude` 調整內容）。 |
| `dune install --agent A (--global \| --project)` | 為明確指定的 Agent 與範圍註冊 Hook（或專案 guidance）。`A` 為 `claude` 或 `codex`。 |
| `dune approve --agent A` | 審閱並核准 adapter、checker 與 guidance；需要終端機並輸入 `approve`。 |
| `dune record --agent A` | 執行已核准的 evidence 命令並保存本機紀錄。 |
| `dune diagnose` | 專案狀態、核准、部署問題與下一步。`--all` 顯示所有已註冊範圍。 |
| `dune rules` | 內建規則、強制檢查的語言、支援的檢查模式與未檢查語言策略，以及 Core、adapter schema 與規則契約版本。 |
| `dune check [--mode normal\|inventory\|staged]` | 唯讀原始碼檢查。`staged` 檢視 Git index 中的確切 blob，`inventory` 列出工作樹中所有發現。不執行任何專案程式，也不需要核准。 |
| `dune policy inspect \| history \| compare \| compat` | 唯讀的規則生命週期檢視：支援、已選用、已核准、已安裝與歷史狀態；adapter 歷史；設定比較；已安裝 Core 的相容性。詳見[規則生命週期](docs/lifecycle.md)。 |
| `dune policy rollback --rule R --from REV` | 依 Git 歷史準備還原或回復提案。不套用任何變更，也不核准。 |
| `dune update --check` | 唯讀的更新預覽（範圍參數或 `--all`）。 |
| `dune update` | 將已註冊的 Hook 更新到目前安裝的 Core（範圍參數或 `--all`）。 |
| `dune remove --agent A (--global \| --project)` | 取消註冊 Hook 或移除 guidance 區塊。 |
| `dune release` | 結束此專案的治理（刪除其核准）。 |
| `dune restore --backup DIR` | 回滾一次操作（沿用原操作的範圍參數，或 `--all`）。 |
| `dune --version` | 顯示版本。 |

install、update、remove 一律需要 `--agent` 加上 `--global` 或 `--project [PATH]` 擇一；
不會同時註冊兩個 Agent，也不會預設更動其他專案。

## 規則生命週期

歷史以 Git 為準。`dune policy history` 與 `dune policy compare` 讀取 `.dune-hook.json` 已提交的版本；
`dune policy inspect` 並列顯示各規則在此 Core 是否支援、工作樹是否選用、各 Agent 是否已核准，
以及已安裝的 Core 是否包含它。經審閱的提案（schema 2）可對單一規則執行 `disable`、`restore`
或 `rollback`，目標狀態以完整 commit ID 指定。以上全部唯讀：由你自行套用修改，再重新執行
`dune approve`。過去的核准絕不會授權還原後的政策；基準、排除範圍或強制程度的任何改變都必須附上明確理由。
細節與限制見 [docs/lifecycle.md](docs/lifecycle.md)（英文）。

## 更新

需要更新的有兩個不同的東西。

**`dune` 指令本身。** 取得較新的 checkout 後再次執行 `& '.\tools\Install-Dune.ps1'`
（`pip install --user --upgrade`）。這只會改變你輸入的指令；已部署的 Hook 仍使用
`~/.dune-hooks/releases/` 底下各自釘選的 Core 副本。

**已部署的 Core。** Hook 要等你更新才會換成新的 Core：

```powershell
dune update --check --all     # 唯讀：已安裝與可用的 Core、adapter 相容性、
                              # 哪些專案需要重新核准及原因
dune update --all             # 單一 transaction；會印出 "rollback" 命令
```

之後和首次安裝一樣，在 Agent 內以 `/hooks` 審閱變動的 Hook 定義。若某規則的契約有不相容變更，
受影響專案會顯示 `reapprovalRequired`，在你再次執行 `dune approve --agent A` 之前，
Stop Hook 會回報該專案未完成；更新本身絕不會自動核准。契約沒有變動的規則，原有核准繼續有效。

**升級至 Stage 1.1。** 升級 Core 時，所有使用 `comments` 的 adapter 都會套用契約 2。
先用 `dune update --check --all` 預覽影響範圍。升級後，請為每個受影響的專案及各 Agent
逐一審閱並重新核准。在此之前，Stop 會回報驗收未完成。無須改寫 schema 1 的 adapter。
尚未升級且已固定版本的安裝不受影響。

**回滾。** 每次寫入都有備份。使用印出的命令，例如 `dune restore --all --backup <dir>`，
或明確範圍形式 `dune restore --agent claude --project --backup <dir>`。若檔案在那之後被修改過，
回滾會拒絕執行。

**停止治理。**

```powershell
dune remove --agent claude --project     # 取消註冊並移除 guidance 區塊（A=codex：先 --project，再 --global）
dune release                             # 結束治理：刪除此專案的核准
```

只刪除 adapter 檔案會被回報為「未完成」，不算解除治理。

## 支援語言與已知限制

副檔名比對不分大小寫，Python 解析與 Go 指令辨識也採用相同規則。變更的 Python、Java、
Go 原始碼若含 NUL 位元組，會回報解析失敗。Java 和 Go 僅做詞彙分析。inventory 逐一列出
同一行的多個註解，Stop 則每行只顯示一則註解訊息。重新命名須有檢查範圍內已移除的來源檔，
且副檔名相同、統一 CRLF 與 LF 後內容一致。依目的路徑排序，每個來源只能配對一次。
複製或移動後修改的檔案視為新檔。staged 從索引讀取原始碼，從工作樹讀取 adapter。
詳見[配對規則](docs/contracts.md#comments-contract-2)。

- **comments** 強制檢查 Python（`.py`）、Java（`.java`）、Go（`.go`）。PowerShell、
  shell、C/C++、C#、Rust、Ruby、PHP、Kotlin、Swift、Lua、SQL 與批次檔只會回報為未檢查；其他語言不會檢視。
  JavaScript、TypeScript、JSX、TSX（`.js .cjs .mjs .jsx .ts .cts .mts .tsx`）預設也是未檢查；可明確選用以真正解析器為基礎的 [`js-family` analyzer](docs/analyzers.md)（英文）：需要 Node、專案內已安裝的 CommonJS `@babel/parser`（以 adapter 中單一檔案的 SHA-256 固定），以及已核准的 adapter。「可用」、「已選用」與「已授權」彼此分開；解析器缺少、被更動或失敗時會阻擋而不是通過。`dune policy analyzers` 回報可用性與應使用的 pin。
- `comments.onUnchecked` 未設定時為 `report`：維持現狀，無法檢查語言的變更檔案會通過並附上說明。`block`（需明確設定，並屬於已核准的 adapter 內容）會把每個此類變更檔案視為違規。既有 adapter 不受影響。
- `dune check` 涵蓋已設定的 `comments`、`restrictedApis`、`exceptionHandlers`、`restrictedDelays` 和 `dependencyBoundaries`。`sha256`、`evidence` 與自訂 checker 會回報為未檢查，絕不執行。
- comments 基準在你核准時固定，新的 commit 不會移動它。要更新基準需修改 adapter 並重新核准，
  且你的 clone 必須包含該基準 commit。
- sha256 比對的是完整位元組，因此換行轉換會改變雜湊。
- 只管理 Stop 與 SubagentStop；中斷 Agent 仍須手動。
- Dune 看不到 native trust。Codex 的專案信任，以及兩個 Agent 的 `/hooks` 審閱，都由你自行確認。
- `dune` 沒有 GUI、常駐服務、遠端自動更新或 session-start hook。舊版 Hook 的遷移只能透過明確的
  `dune-hooks` 介面（[docs/usage.md](docs/usage.md)）。
- 這是私有的 0.2.0 候選版本。乾淨的 native 生命週期驗證仍屬於
  [開發狀態](DEVELOPMENT_CHECKPOINT.md) 的一部分。

## 更多文件

以下文件以英文撰寫：

- [`dune` 指令參考](docs/cli.md)：init、核准、版本、部署細節
- [規則生命週期](docs/lifecycle.md)：歷史、比較、disable、restore、rollback、相容性
- [Analyzer](docs/analyzers.md)（英文）：analyzer 協定 1 與以解析器為基礎的 JavaScript 家族套件
- [依賴邊界](docs/boundaries.md)（英文）：dependencyBoundaries 規則、解析、baseline 與限制
- [隔離安裝、舊版遷移、回滾](docs/usage.md)
- [Adapter 與 JSON 契約；native 生命週期限制](docs/contracts.md)
- [來源出處與遷移政策](docs/migration.md)
- [Changelog](CHANGELOG.md)

## 開發

在儲存庫根目錄執行永久測試與負向對照：

```powershell
python -X utf8 -m unittest discover -s tests -p "test_*.py" -v
python -X utf8 tests/negative_controls.py --evidence .local/negative-controls
& '.\tools\Invoke-Regression.ps1'     # 兩者皆於前景執行並產生全新的證據紀錄（PowerShell 7）
```

CI 在 Windows 與 Linux 上以 Python 3.11 與 3.12 執行同一套測試。
