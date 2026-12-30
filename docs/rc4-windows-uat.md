# rc.4｜Windows 雙機原生驗收手冊

本套件只產生計畫及唯讀身分摘要。實際 UAT、安裝、信任、核准和回滾均須 HH 另外授權。受測端必須是獨立、可丟棄的 Windows 測試帳號、專案、Dune home 和宿主 profile。正式專案只核對清冊。不得複製登入資料、正式核准或製造信任紀錄。核准提示、註冊來源或工作階段有疑義即停。

## 啟動前

從同一份已驗證的完整 Git checkout 根目錄，用 PowerShell 7。省略參數會列出全部 56 個計畫案例，不啟動任何宿主。

```powershell
pwsh -NoProfile -File tools/deploy/Prepare-Rc4Uat.ps1
pwsh -NoProfile -File tools/deploy/Prepare-Rc4Uat.ps1 -Machine LAB-4050 -Agent codex
pwsh -NoProfile -File tools/deploy/Prepare-Rc4Uat.ps1 -Machine HH-5060 -Agent claude -Inspect -ExpectedMachineSha256 $approvedFingerprint
```

先核對 HH 的獨立設備清冊，指紋為 UTF-8 編碼的電腦名稱、直線符號及 Win32_ComputerSystemProduct.UUID 串接值之 SHA-256。實際主機必須同時符合核准指紋與顯示卡型號。不可使用同一次掃描結果自行核准。限本機 PowerShell 7，WSL 代查硬體不能證明 Windows 宿主載入。採用同一 HEAD、Tree、Core SHA、測試專案相對內容、Adapter、Checker、規則與案例。每台獨立核對絕對位置與 proof。所有個人識別及原始檔留在當機私人空間。只提供脫敏結果。

| 主機 | Codex | Claude Code |
|---|---|---|
| LAB-4050 | U01–U14 | U01–U14 |
| HH-5060 | U01–U14 | U01–U14 |

結果欄位由準備工具輸出。Synthetic、Offline、CI、Linux Native、Windows Native、HH Machine Native 分層存檔。真實案例填入當機身分摘要、宿主版本、測試層、事件、唯一觀測編號、含時區起訖、輸入狀態、設定摘要、Core、Adapter、Checker、proof、宿主完成狀態、程序 exit、收據摘要、關聯結果、未驗證欄、治理裁定、人工裁定及證據索引。缺事件填 NOT RUN，缺裁定填 INCOMPLETE。

依 [部署 SOP](../CROSS-MACHINE-DEPLOYMENT-SOP.md) 與 [關聯規格](rc4-observer.md)。HH 確認 Native Lab 的封裝來源與隔離檔案後才可使用。指南中的「送出」均指送出相同的無工具 fixture 指令，封存原始事件與前後完整收據清冊。預設只測 Stop。SubagentStop 另需 HH 授權真實子工作事件，在每個適用案例分開重跑及記錄，無授權保持 NOT RUN。不得靠更改正式命令、插入攔截器、重播 JSON 或停用 Hook 補證。

| ID | 案例 | 前提 | 操作 | 預期 | 必要證據 | 負控 | 停止條件 | 恢復 | 人工動作 |
|---|---|---|---|---|---|---|---|---|---|
| U01 | 版本 | HH 授權的空白隔離環境 | 核對執行檔再依 §7.3 使用原 CLI 安裝並重新診斷 | 所有 pin 相符 | 路徑順序、版本、套件與 Core 摘要、清冊 | 混用舊 CLI 的唯讀清冊 | 歧義或錯版 | 保留現場，停寫 | HH 核對實機與備份 |
| U02 | 可見性 | 已安裝，尚未測試 | 開啟唯一隔離宿主，檢視兩事件和命令來源 | 每事件只有一份正確定義 | hooks/list 或 /hooks 脫敏畫面 | 舊定義對照 | 缺件或重複 | 關閉宿主，重新盤點 | HH 核對來源 |
| U03 | 信任 | 正確定義可見 | 審查工作區與兩種事件的原生提示，再檢視有效狀態 | 僅正確範圍有效 | 審查前後版本與狀態 | 未審時不得計入 | 要求其他範圍 | 拒絕並退出 | 僅 HH 可決定 |
| U04 | Governed PASS | 正常 Dune 核准與 allow | 核對 proof，記錄清冊，送出一次，再核對收據 | 治理 PASS 需獨立執行證據 | 事件、pin、proof、執行與回覆 | 同輸出的 U05 | 缺可辨裁定或範圍不明 | 保留缺口，勿重送湊數 | HH 審核核准與證據 |
| U05 | Ungoverned SKIP | 獨立未受治理 Git 根 | 在該根送出一次，另記錄原始設定 | SKIP_NOT_APPLICABLE | 根、事件、空 proof、收據 | 受治理的 U04 | 誤判 PASS | 停止，核對根與登記 | HH 指定測試根 |
| U06 | REMEDIATE | 已核准 block fixture | 送出並記錄第一個 Stop | 首次阻擋，有理由 | 第一事件、回覆與 receipt | 同設定 allow | 未阻擋 | 中止並保留設定 | HH 觀察續行 |
| U07 | STOP | 同一輪 U06 | 保持 block，記錄自動續行事件 | 第二次終止 | active、理由、兩張收據 | U06 首次 | 重複迴圈或靜默完成 | 手動中止，關閉對話 | HH 控制中止 |
| U08 | 持久化 | 已退出宿主 | 比對快照、ACL、唯一 invocation、檔名與位元組 | 每事件對應一份私密檔案 | 前後清冊與摘要 | 離線副本少一份 | 任一遺漏或錯權限 | 封存原件，停用該批證據 | HH 核對 ACL |
| U09 | 獨立關聯 | 已有獨立 trace 和 pins | 對副本執行 correlate，逐件核對 | 輸出已驗與缺失欄位 | 批次結果與完整差集 | 修改副本的 session | 誤配或缺證仍報通過 | 退回未驗收 | 獨立審查人核對 |
| U10 | 核准缺失 | 另一個從未核准的隔離根 | 在不變更核准庫下送出，另測過期 proof 的隔離副本 | 無治理 PASS | 核准狀態及終止事件 | 正常 U04 | 意外執行 checker | 退出並隔離副本 | HH 監看，不代批 |
| U11 | 多次執行 | 已保存 U06、U07 | 將整輪收據一起關聯，另用副本製造相同候選 | 唯一逐件配對或明確歧義 | 全批次、排除理由 | 重播 invocation | 擇優或一檔重用 | 保留批次，停判 | HH 核對時間順序 |
| U12 | 關閉與重啟 | 已完成一輪 | 關閉所有相關工作階段，確認無進行中程序，再開新對話，修復 fixture 後送出 | 新事件及新收據 | 前後 session、pin、信任與差集 | 舊收據 | 仍使用舊程序 | 全關，保留紀錄 | HH 重開及審查 |
| U13 | 還原 | 另獲隔離回滾授權且已靜止 | 依 §4.3 以原 CLI 還原，重驗 U01–U05 | 舊版本、設定、權限、行為符合備份 | 快照、日誌、功能結果 | 另一筆待恢復交易 | 活躍對話或獨立變更 | 停寫，交 HH 處理 | HH 授權與信任複核 |
| U14 | 回收 | 已封存驗收及還原證據 | 逐筆核對兩機程序、工作區、收據、備份與 Lease | 未知資源保留 | 處置清冊及未回收原因 | 不明 Lease | 未知寫入者或唯一副本 | 保留並移交 | HH 確認保留期與清理 |

未取得全套證據前停止提升驗收層級。U08、U09、U11 可在前項阻擋時唯讀分析已保存樣本。發現異常不要繼續依賴該項的寫入步驟。

## 人工驗收與子代理

U04 首次通過後跑 U05，再跑 U06、U07，修復後另取一份 U04。每步執行 U08、U09，U10 單獨成批，預期 INCOMPLETE，必須另證核准缺失及未放行。U12 在拋棄式副本另驗 Core 缺失及身分錯誤。依[取證步驟及人工驗收表](rc4-evidence.md)分欄，缺原始請求時由 HH 決定是否接受受限行為證據。禁止改寫工具裁定。未授權前所有案例維持 NOT RUN。

原 56 格只測 Stop。另用 `pwsh -NoProfile -File tools/deploy/Prepare-Rc4Uat.ps1 -SubagentStop` 產生兩機、兩宿主各兩格的獨立計畫。下列案例共用 U01、U13、U14，另逐項檢查 U02 至 U12 中適用的事件身分、核准、持久化、隔離及重啟條件。僅 HH 額外授權的原生子工作階段可實測。不支援或缺親子證據時停判，Stop 不能替代。

| ID | 案例 | 前提 | 操作 | 預期 | 必要證據 | 負控 | 停止條件 | 恢復 | 人工動作 |
|---|---|---|---|---|---|---|---|---|---|
| S01 | 子代理通過 | 已核准隔離 allow 與直接子代理 | 從已核對的根委派一次固定無工具 fixture，逐事件擷取 | 唯一 SubagentStop 收據記錄 PASS | 根、父子來源、子代理、turn 或 prompt、時窗、proof、回覆及完整差集 | 另一子代理或錯 parent | 身分缺漏或誤配 | 封存該批並退出 | HH 授權與獨立複核 |
| S02 | 子代理違規攔截 | 同範圍 block 且已獲授權 | 再委派一次，保留所有續行與根 Stop，核對首次阻擋及可能的重複終止 | REMEDIATE，有續行時核對 STOP，修復後另測 S01 | 子工作明確阻擋、收據、回覆、控制組、未放行證明 | 混入舊 child 及對調 Stop | 靜默放行、重複或缺件 | 人工中止，保留證據 | HH 觀察與控制停止 |
