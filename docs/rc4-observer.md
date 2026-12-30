# RC4-N01｜離線關聯與證據能力

依 [#30 獨立複審](https://github.com/GammaHH/Dune-Agent-Hooks/pull/30#issuecomment-8215503666) 的 Linux 觀察，Windows 雙機所有原生欄位仍為 NOT VERIFIED。下表為宿主外部可取用的資料。Hook stdin 欄位不保證出現在外部事件。

| 欄位 | Claude Code 2.1.351 | Codex 0.179.0 |
|---|---|---|
| Session | AVAILABLE session_id | AVAILABLE threadId |
| Turn | NOT VERIFIED | AVAILABLE turnId |
| Prompt | PARTIAL prompt_id | NOT VERIFIED |
| Subagent ID | PARTIAL agent_id | NOT VERIFIED |
| Stop | AVAILABLE hook_event | AVAILABLE run.eventName |
| SubagentStop | AVAILABLE | NOT VERIFIED |
| stop_hook_active | PARTIAL | PARTIAL |
| root | PARTIAL 獨立清冊 | PARTIAL 獨立清冊 |
| 起訖 | PARTIAL written_at 另補開始時間 | PARTIAL 獨立記錄起訖 |
| exit | PARTIAL exit_code | NOT VERIFIED |
| Host observation | AVAILABLE hook_response | AVAILABLE hook/completed |
| Response | PARTIAL 保持 stdout 原文 | UNAVAILABLE 原始回覆 |
| Raw request | UNAVAILABLE | UNAVAILABLE |
| Core 與核准 proof | PARTIAL 獨立取得 | PARTIAL 獨立取得 |

## 輸入

維持 [嚴格模式](rc4.md)。僅在 ACL 受限、無連結及寫入者的私人副本執行。用 `python -I -B -X utf8 tools/observe_decisions.py snapshot DIRECTORY` 分別輸出完整前後清冊。每個 key 是 32 位小寫十六進位 invocation，值為原檔 SHA-256。核對原始檔名與檔案，不能只挑有利結果。單檔最多 4 MiB，目錄最多 4096 項。禁止包含登入資料或完整對話。

`python -I -B -X utf8 tools/observe_decisions.py correlate observer.json DELTA_DIRECTORY` 讀取完整新增檔案。observer.json 採 UTF-8，含 schemaVersion 整數 1、before 和 after 清冊、history 已處理 invocation 陣列和 events 陣列（1 至 256 筆）。外部保存重播歷史，工具無法自行證明輸入完整性。

每個事件有唯一 eventId（英數、底線、連字號），agent 為 codex 或 claude，root 為絕對專案根，start、end 為附時區 ISO 時間，exit 為整數或未知時 null，coreSha256 和 proofSha256 由核准版本與政策獨立計算。只有已確認未治理範圍才用 null proof。不得從收據回填預期值。

Codex 的 native 物件保留 method=hook/completed、params.threadId、params.turnId、params.run.eventName 和 params.run.status。Claude 的 native 物件保留 subtype=hook_response、hook_event、session_id、written_at、stdout 及可用的 exit_code，外層提供 observation。不要修改 stdout 換行。

也可用平面欄位 session_id、hook_event_name（Stop 或 SubagentStop）、observation（unknown、completed、blocked、stopped），另附獨立可得的 turn_id、prompt_id、agent_id、布林 stop_hook_active。Codex 需要 turn。Claude 需要 prompt、子代理識別或精確回覆。不得依順序猜 active。可選 request、response 為同目錄 EVENTID.request、EVENTID.response 原始檔的 SHA-256。不得重新序列化 JSON 冒充原始輸入。

## 裁定

比對完整時間窗、獨立身分、範圍、Core 及可用回覆。保留所有收據、候選和排除理由。禁止靠最近時間、PID 或裁定偏好消歧。重複候選、重用、缺件、未配對及證據矛盾均阻斷整批正向結果。核對 verified、unverified、recordedDecision 和 correlatedDecision。

- exit 0 STRICT_CORRELATION_ONLY 表示每筆也通過原嚴格核對。仍需逐筆查看結果。
- exit 2 LIMITED 表示只有 IDENTITY_ONLY 或 RESPONSE_MATCHED 等受限關聯。必須有有效 JSON 報告。
- exit 1 INCOMPLETE 表示缺件或歧義。無有效輸出同樣停止。

RC4-N02 依回覆顯示 LIMITED、NOTICE 或 UNKNOWN，無法證明完整覆蓋。nativeAcceptance 永遠 UNVERIFIED。宿主完成、空物件及關聯成功均不能代替治理驗收。詳見 [Windows 計畫](rc4-windows-uat.md) 和[部署 SOP](../CROSS-MACHINE-DEPLOYMENT-SOP.md)。
