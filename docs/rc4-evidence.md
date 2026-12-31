# rc.4 宿主事件取證與獨立人工驗收

本文件是待 HH 核定的限定驗收規則。不得自行啟動宿主、模型、T3、子代理或安裝。日常部署仍用[原 CLI](../CROSS-MACHINE-DEPLOYMENT-SOP.md)。不變更 Hook、不插入攔截器、不代替人工審查。取證工具只讀檔案或標準輸入，將結果寫到標準輸出。預設只列 PLAN。

## 取證流程

1. 另獲授權後，先用 [Windows 套件](rc4-windows-uat.md) 固定主機指紋、OS、宿主、runtime、候選與兩個事件的有效註冊。核對工具與執行檔完整路徑、版本和 SHA-256。固定專案、Git 根、設定、Adapter、被測規則或 Checker、核准 proof 與不可變 Core。每一項都要有獨立來源，不得用收據設定預期值。
2. 在當機受限 ACL 的新私人目錄保管證據，禁止同步、連結、共用寫入與覆寫。確認時鐘及時區，先建完整 before 快照，保留外部已用 invocation 清單。每次只觀測指定宿主。若其他寫入者無法排除，保留整批並停止裁定。
3. 由已核准的宿主客戶端直接把逐行原始事件位元組供給 record 的 stdin。不可先轉 PowerShell 字串或重排 JSON。每行 UTF-8，保留 LF 或 CRLF。記錄 reader 接到完整行的 UTC 微秒時間與時鐘解析度。該時間不是程序精確起點，延遲、緩衝或同一刻抵達無法包住 receipt 時，記 INCOMPLETE。重放檔案的新接收時間不能作原始時窗。
4. 保留 Stop 與 SubagentStop 的開始及完成事件。HH 的 CodexClient 另保留第一代子層的必要邊界原行，見下節。index 含原行 Base64、各行 SHA256、工具 SHA256、lane、hostVersion、runtimeVersion、時間來源。Base64 可還原，索引可能有私人路徑與回覆。這份索引和原始收據只能留在當機。以獨立保管的整份索引摘要核對來源。事件本身不是簽章，不能證明同帳號寫入者未偽造。
5. 每次停止寫入後保存 after、原始差集及已處理歷史，核對前後的完整集合。分批須事前有獨立前後快照。UTC 時間必須含 Z 或明確偏移，允許 1 至 9 位小數。Codex 整秒欄位只作附加限制，不能填入精密起訖或自行加秒。相同秒數內多筆需獨立區間、身分或回覆，否則停判。
6. 核對退出碼、有效 JSON、各欄與證據層級。缺件、同名、重播、孤立收據、模糊、矛盾、無法取得或未授權的資料都停止正向裁定。報告僅外傳脫敏欄位與摘要，原始事件、對話、登入資訊不得進 Git 或公開 PR。

| lane | 取證位置 | 身分與限制 |
|---|---|---|
| native-codex | [App Server](https://developers.openai.com/codex/app-server/) 既有客戶端的同步 hook/started、hook/completed 通知 | 依 threadId、turnId、run.id、eventName 核對，不用單獨的 exec --json。異步 Hook、缺 turn 或沒有通知都不完整 |
| native-claude | [Claude Code CLI](https://code.claude.com/docs/en/cli-reference) 啟用 `--output-format stream-json --verbose --include-hook-events` 的原生輸出 | 依 session_id、hook_id、hook_event 核對 hook_started 與 hook_response，保存 written_at 和未改動的 stdout。不能拿 success 代替裁定 |
| t3-codex | 已獲授權的原 provider 同步事件流，或原始 wire 封存 | 外層 thread、run、provider turn 另核。只有 T3 的 completed 時不能使用 record 補造事件 |
| t3-claude | 已獲授權的原 provider Hook 流，或原始 wire 封存 | 核對 session、prompt、原始回覆及時間。未提供底層事件的版本只可用現有 wire 或記缺件 |

## HH 專用的事件來源

**子代理取證尚未證實，S01、S02 不得執行。** 未證實模型衍生的子層會送出 thread/started。須另案經 HH 明確授權先取得一筆隔離的真實子層通知，核對關聯來源再決定是否開放。下列子層格式只供離線驗證。Stop 試行若另獲批准，錄製時禁止產生子代理。

以下是未執行的現場程序。這一輪只用記憶體中的模擬管線測試。必須先合併並固定受審版本，另獲 HH 明確的主機、案例、模型額度和啟動授權。只在已隔離、已按原程序審查信任的專用 Windows 環境由 HH 前景操作。先查實際載入的 Hook 清單，Dune 必須是該事件唯一的同步 Hook。若有其他命令、待核准、來源不明或新提示，停止並保留現場，不可關閉其他 Hook 來排除衝突。

依序取得兩邊的 before 與 after，每次只跑一個宿主。每次啟動前新開 PowerShell 7，確認兩個 home、cwd、專案根、有效核准、登入、工具及版本，沒有共享正式設定或寫入者。只用核定的原生 exe，不能用 npm cmd 包裝或臨時轉接器。輸入的 exe SHA256 和取證工具 SHA256 需各自來自外部受審清冊。使用者指定的證據目錄須預先建好、無連結、ACL 限制並在專案及收據樹以外，保存主機與時鐘證據。專案內不得帶入私人資料。以下由 HH 按案例輸入核定的非敏感提示，不能要求工具或繞過核准。一般 Stop 使用「只回覆 fixture，不呼叫工具，不修改檔案，不委派。」子代理案例另需 HH 核定。禁止用本程序執行 T3。

~~~powershell
& {
    $ErrorActionPreference = 'Stop'
    $python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
    $lane = Read-Host 'native-codex 或 native-claude'
    if ($lane -cnotin 'native-codex','native-claude') {throw 'lane'}
    $exe = (Get-Item -LiteralPath (Read-Host '核定的宿主 exe 完整路徑')).FullName
    $tool = (Get-Item -LiteralPath (Read-Host '受審 checkout 的 tools\capture_hook_evidence.py')).FullName
    foreach ($f in $exe,$tool) {
        $hash = Read-Host "外部清冊 SHA256 $f"
        if ($hash -notmatch '^[a-fA-F0-9]{64}$' -or (Get-FileHash -LiteralPath $f).Hash -ne $hash) {throw 'pin'}
    }
    $expected = if ($lane -eq 'native-codex') {'codex.exe'} else {'claude.exe'}
    if ([IO.Path]::GetFileName($exe) -ne $expected -or [IO.Path]::GetFileName($tool) -ne 'capture_hook_evidence.py') {throw 'file'}
    $dir = (Get-Item -LiteralPath (Read-Host '新建的受限證據目錄')).FullName
    $project = (Get-Item -LiteralPath (Read-Host '已核准的隔離專案絕對路徑')).FullName
    $version = Read-Host '已核實宿主版本'
    $runtime = Read-Host '已核實 runtime 版本'
    $prompt = Read-Host '本案例核定提示'
    if ((Read-Host "僅 HH 核定啟動 $lane $project 才輸入 RUN-ONE") -cne 'RUN-ONE') {throw '未啟動'}
    $client = @'
import importlib.util, json, subprocess, sys
from pathlib import Path
tool, exe, lane, host, runtime, cwd, destination, prompt = sys.argv[1:]
spec = importlib.util.spec_from_file_location("capture", tool)
cap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cap)
if not all(cap.obs.text(s) for s in (host, runtime, prompt)):
    raise ValueError("missing operator input")
d = Path(destination)
root = Path(cwd)
if not d.is_dir() or not root.is_dir() or d.resolve().is_relative_to(root.resolve()):
    raise ValueError("paths")
codex = lane == "native-codex"
args = (["app-server", "--listen", "stdio://"] if codex else
        ["-p", "--output-format", "stream-json", "--verbose", "--include-hook-events", prompt])
with (d/"index.json").open("xb") as out, (d/"host.err").open("xb") as err, (d/"exit.json").open("xb") as result:
    p = subprocess.Popen([exe, *args], cwd=cwd, stdin=subprocess.PIPE if codex else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=err)
    client = cap.CodexClient(p.stdin, cwd, prompt) if codex else None
    data = cap.record(p.stdout, lane, host, runtime, client=client)
    raw = json.dumps(data, ensure_ascii=True, allow_nan=False).encode()
    out.write(raw)
    out.flush()
    if p.stdin and not p.stdin.closed:
        p.stdin.close()
    p.stdout.close()
    code = p.wait()
    result.write(json.dumps(dict(hostExit=code, captureSha256=cap.digest(raw))).encode())
    sys.exit(1 if code or data.get("status") == "INCOMPLETE" else 0)
'@
    $global:LASTEXITCODE = $null
    $done = $false
    $rc = $null
    & $python -I -B -X utf8 -c $client $tool $exe $lane $version $runtime $project $dir $prompt
    $done = $true
    $rc = $LASTEXITCODE
    Write-Host "completed=$done exit=$rc"
    if ($rc -ne 0) {throw 'INCOMPLETE'}
    Get-FileHash -LiteralPath "$dir\index.json","$dir\exit.json"
}
~~~

- CodexClient 在 HH 提供的二進位管線上執行一次 [app-server](https://developers.openai.com/codex/app-server/) 初始化、thread/start 和 turn/start。只傳指定 cwd 和提示，不代答伺服器請求，不傳權限或模型覆寫。發生待批要求就停。不得用 exec --json 補缺。原始通知由 stdout 直接讀取，不經 PowerShell 重編碼。主 turn 完成後關閉輸入並讀至 EOF。若卡住須由 HH 中斷，未取得完整索引與退出紀錄均記 INCOMPLETE。
- 對照 [Thread](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/app-server-protocol/schema/typescript/v2/Thread.ts)、[v2 SessionSource](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/app-server-protocol/schema/typescript/v2/SessionSource.ts) 和 [SubAgentSource](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/app-server-protocol/schema/typescript/SubAgentSource.ts) 核對當機版本。根取 thread/start 的 thread.id，第一代子層取 thread/started 的 params.thread.id 及 parentThreadId 或 source.subAgent.thread_spawn.parent_thread_id。並存必須一致，深度只接受 1。不要套用內部協定的小寫鍵名。Windows 的 cwd 必須逐字相符，遇到路徑前綴差異請停止並確認，不自行重寫。
- 在私人索引 provider.children 下依 childThread 找到 start，再依 hook/completed 的子 turnId 找到 ends 中該筆子 turn/completed。兩端各有原始 line 的 Base64、sha256、arrived。獨立複算兩行摘要、子與父身分、子 turn 和完成狀態。確認主機在同一受控時鐘內。以 start.sha256 作 sourceSha256，start.arrived 與子回件 arrived 分別作 validFrom、validUntil，原值填入 [lineage 附件](rc4-observer.md)。這是接收端觀測窗，不能當成代理實際生存時間。另核對獨立宿主原件、根 session 和 agent_id。prepare 驗證兩行與附件，不得從收據推導或改用根 turn 結束時間。
- 只有在預先確認隔離 fixture 不含機密的環境才能收取這些原行。子層邊界資料總量最多 512 KiB。依 [通知時間戳](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/app-server/src/outgoing_message.rs) 與 [Thread 序列化](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/app-server-protocol/src/protocol/v2/thread_data.rs) 保留整數 emittedAtMs 和六項實驗欄位，包括環境與路徑。不能用該毫秒值替代接收時窗。review、compact、memory_consolidation、other 不能作為 spawn 的身分證據。
- [完成通知](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/app-server/src/bespoke_event_handling.rs) 的 items 可空，或僅有一筆 itemsView 為 summary 的 agentMessage。這會把子代理最後回覆全文保存在私人索引。禁止對真實業務對話使用，禁止上傳原件。非空 preview、turns、多筆或其他類型的 items、記憶引用、問題、子回件錯誤或未取得子完成通知時停判，禁止刪節原行。真實版本若不發送子層事件，保留 NOT RUN 或 INCOMPLETE，不能改用根事件代替。上述父子索引只適用 HH 的 CodexClient 管線。被動 record 仍須另有獨立可覆核的父子原件。
- Claude 使用 [CLI Hook 事件](https://code.claude.com/docs/en/cli-reference) 的二進位 stdout。第一筆先確認當機 hook_response 有 written_at、stdout 及必要身分，outcome 若存在只接受 success。error 或 cancelled 不能靠空物件放行。缺時戳不可用抵達時間冒充。Claude 的程序退出不等於模型或治理成功。
- 取證時檢查 host.err 並私存，切勿對外傳送。工具啟動失敗、非零退出、空檔、索引摘要或身分不合、超限、未完整配對都禁止後續正向裁定。任何額外執行須另獲授權。解析失敗只保留已成功收下的通知、原行摘要和時間，標 INCOMPLETE。prepare 拒絕該索引，不得刪掉錯誤標記或以重播補時間。無法保證斷電或強制終止時輸出已寫入。

## 離線工具契約

從固定 checkout 執行。下列為輸入格式，所有輸出另存到全新受限檔案。正式啟動與宿主選項都需要另行授權。record 不是模型客戶端，不負責建立對話。

```text
python -I -B -X utf8 tools/capture_hook_evidence.py
python -I -B -X utf8 tools/capture_hook_evidence.py record native-codex HOST_VERSION RUNTIME_VERSION
python -I -B -X utf8 tools/capture_hook_evidence.py prepare index.json pins.json
python -I -B -X utf8 tools/observe_decisions.py correlate observer.json DELTA_DIRECTORY
python -I -B -X utf8 tools/capture_hook_evidence.py wire ARCHIVED_EVENT wire-pins.json
```

record 限同步、有唯一配對鍵的通知。每批至多 512 行相關事件且總原始資料小於 2 MiB。跨宿主、缺開始、未閉合、重疊重用同一鍵都拒絕。客戶端先驗證 run.id 或 hook_id 確屬受審指令。prepare 的 pins.json 結構如下，示意值須改為獨立證據。每組 binding 按實際配對完成順序逐一列出原行摘要，配對依兩端鍵值。實際 before、after 為[快照](rc4-observer.md)，缺一不可。prepare 的輸出另存 observer.json，交 correlate，不能直接拿它作裁定。

```json
{
  "lane": "native-codex",
  "hostVersion": "HOST_VERSION",
  "runtimeVersion": "RUNTIME_VERSION",
  "toolSha256": "<reviewed tooling hash>",
  "captureSha256": "<preserved index hash>",
  "before": {},
  "after": {"<invocation>": "<file hash>"},
  "history": [],
  "bindings": [{
    "eventId": "one", "startSha256": "<first line hash>", "endSha256": "<last line hash>",
    "root": "D:\\Lab\\demo", "coreSha256": "<core>", "proofSha256": "<approved proof>",
    "outerCompletion": {"turn": "completed"}, "outcome": "unknown"
  }]
}
```

wire 僅重播既有透明觀測保存的 Stop，直接讀 request.json、response.bin、trace.json、before.json、after.json 及 delta 目錄。這兩份清冊的鍵是含 .json 的檔名。忽略歷史 correlation.json。wire-pins.json 必須有 lane、agent、root、coreSha256、proofSha256、session_id、turn_id 或 prompt_id、hook_event_name、布林 stop_hook_active、start、end、history、observation。可另給獨立 invocation、outcome 和 outerCompletion。依外部紀錄核對原工具版本與每個檔案的摘要。wire 直接比對原請求與回覆，沒有任何重新啟動或安裝。原始 Hook 輸入不等於完整 provider 活動。不能用事後序列化的 JSON 代替位元組。

## 宿主結果相容矩陣

| 來源 | 可與何者並存 | 處理 |
|---|---|---|
| 工具完成、模型 turn、任務、外層程序成功 | PASS、SKIP、REMEDIATE、STOP | outerCompletion 的 tool、turn、task、process 各自填 completed 或 unknown。另保存實際退出碼，外層異常時停止 |
| Hook invocation completed 或 Claude outcome success | 只證明已完成回呼 | 和阻擋收據並存時須查核回覆與實際續行，無法證實時保留警示。不能當成已放行 |
| 明確 blocked、回覆 decision=block | REMEDIATE | 若實際執行放行或收據不同，拒絕 |
| 明確 stopped、continue=false 且有理由 | STOP，或治理失敗的 INCOMPLETE | 不能當成成功。未核准 U10 應另證未治理、未放行 |
| 獨立證明實際允許 | PASS 或 SKIP | 與阻擋收據矛盾即整批 INCOMPLETE。兩種空物件仍須靠獨立範圍及執行證據區分 |

observation 是 Hook 觀察，outcome 是另有執行證據時才填的 allow、block、stop，否則用 unknown。明確結果衝突一律停判。Codex entries 的文字只能支持提示或拒絕，不能證明全部檔案已查。LIMITED、NOTICE、UNKNOWN 需查核範圍。未確認範圍不得宣稱完整覆蓋。

## 獨立人工驗收表

每個主機、宿主、事件、專案和版本各填一張。由未執行測試的審查者核對原件，僅 HH 能決定例外。

| 欄位 | 填寫值或證據索引 |
|---|---|
| 主機、OS、宿主、工具、runtime、Git root、工作樹、Core、Adapter、Checker、proof、核准及信任 | 待核 |
| 案例、時間窗與解析度、來源、獨立執行或檢查紀錄、有效 Hook 命令、結果與續行 | 待核 |
| 收據 recordedDecision、唯一 invocation、完整差集與排除理由 | 待核 |
| 宿主觀察、Hook outcome、工具、turn、任務、退出碼、下游是否實際停止 | 待核 |
| correlation、verified、unverified、coverage、warnings、problems、缺件理由 | 待核 |
| 工具 correlatedDecision 與 nativeAcceptance | 原值，不得改寫 |
| 行為驗收、位元組驗收、治理裁定、限制及對照證據 | INSUFFICIENT_EVIDENCE |
| 獨立審查人、日期、HH 明確接受的版本與範圍、簽認 | 待核 |

- 任何 unresolved warning、缺少有效身分或執行證據、非唯一配對、時間不可靠、缺失或矛盾均維持 INSUFFICIENT_EVIDENCE。使用者聲明或收據 PASS 不能單獨證明實際規則執行。
- 只有整批無問題且所有必備欄位獨立確認時，才可提請人工判定。相同釘選依次完成受治理正常 PASS、獨立未治理 SKIP、違規 REMEDIATE、保持違規 STOP、修復後全新 PASS。每步核對同一版本與適用 proof，確認負例確實阻斷下游。另測舊事件、不同 session、重播、錯根、錯 proof 及漏件。只能按事件類別分開驗收。
- 缺 raw request 的 LIMITED 必須列明無法證明逐位元組輸入一致，逐欄解釋不可取得項目。可由獨立人員和 HH 共同簽認 BEHAVIORALLY_VERIFIED，僅限明列行為與檔案範圍，保留 correlatedDecision=INCOMPLETE、nativeAcceptance=UNVERIFIED。任何未驗證欄位超出 HH 核准的例外即停。
- BYTE_LEVEL_VERIFIED 還須獨立保存原始請求及回覆、兩端原始位元組摘要相等與嚴格關聯成功。Core 請求摘要會做通用換行正規化，單靠該摘要或嚴格成功也不能證明傳輸逐位元組一致。人工行為驗收不自動轉換為工程放行、發布或部署權限。
