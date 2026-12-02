# OpenWork（引擎 OpenCode）作為 MCP client 的行為（Windows x64）

調查日期：2026-12-02。方括號是出處連結（清單在文末）。標記說明：

- **[原始碼]**：讀原始碼所得，非公開承諾，改版可能變動（行號對應文末釘住的 commit）。
- **[文件]**：官方文件或規格明載。
- **[推論]**：本文由原始碼推得的判斷，非出處原文。
- **[實測]**：實際執行所得。**本次沒有任何實測**：未安裝 OpenWork、未執行 OpenCode；所有結論都是讀原始碼。
- **未驗證**：本次查閱的來源中找不到，不猜。

## 0. 版本基準與必須先知道的事

| 項目 | 版本 |
|---|---|
| OpenWork | 最新 release `v0.18.75`（2026-12-01，有 Windows x64 安裝檔）[[ow-rel]]；原始碼讀 `dev` 分支 commit `f77ce2d`（2026-12-02）[[ow]]。release tag 與 `dev` 的 `constants.json`、`resolveFreshInstallEngine`、`ENGINE_V2_UPKEEP_WAITS` 一致 [原始碼] |
| 內含 OpenCode | v1 引擎 `v1.18.33`、v2 引擎 `2.2.6`，兩者都打包進安裝檔 [[ow-const]] [[ow-prep2]] |
| OpenCode v2 讀取的 MCP SDK | `@modelcontextprotocol/client` 2.3.1 [[oc2-pkg]]（SDK 原始碼 tag `v2.3.1`）|
| OpenCode v1 讀取的 MCP SDK | `@modelcontextprotocol/sdk` 1.29.0 [[oc1-pkg]] |
| Effect（OpenCode v2 spawn 子行程用） | 4.1.0 [[oc2-root]] |

1. **issue #19 的線索大多成立，但有三處要修正**：
   - 「預設看起來是 v2」只對**全新安裝**成立；既有安裝先跑 v1，閒置時才背景升級到 v2（第 1 節）。
   - 「stdio 關閉 SIGTERM／SIGKILL」在 Windows 上實際是 `taskkill /T /F`（整棵樹強制終止），不是 POSIX 訊號（第 3 節）。
   - 「HTTP session 過期會重連」成立，但範圍很窄，只涵蓋舊世代協定（第 7 節）。
2. **OpenCode v2 預設協定在 2.4.0 由 `legacy` 改成 `auto`**。OpenWork 釘在 2.2.6，所以預設仍是 `legacy`；但 OpenCode 官方文件頁現在寫的是 `auto`（default），與 OpenWork 實際行為不符，讀文件會誤判（第 2 節）。
3. **OpenWork 不是只把設定檔交給 OpenCode**：它自己維護每個工作區的 MCP 設定（存在它的 runtime 資料庫，不是 `opencode.json`），再用本機管理 API 推給引擎，並每 60 秒檢查、重連失敗的 server（第 4、8 節）。
4. **根目錄 `.mcp.json` 兩邊都不讀**（第 8 節）。#3 研究把「一份根目錄 `.mcp.json` 兩個 client 都讀」列為範本首選，對 OpenWork 不成立。

## 1. 預設實際啟動哪個 OpenCode 引擎

**結論：新安裝是 v2 `2.2.6`；既有安裝先 v1 `1.18.33`，之後背景升級到 v2 `2.2.6`。兩個引擎行程都會被打包，v1 一律在伺服器啟動時就被啟動。**

啟動路徑（[原始碼]，皆為 `dev` `f77ce2d`）：

1. 安裝檔內含兩支引擎：`opencode`（v1，由 `constants.json` 的 `opencodeVersion` 下載）與 `opencode2`（v2，驗證雜湊後取自 npm 封裝，由 `opencodeV2Version` 釘住）。[[ow-prep]] [[ow-prep2]]
2. 桌面程式啟動內嵌伺服器前，把兩支打包好的執行檔絕對路徑放進環境變數（`OPENWORK_OPENCODE_BIN`、`OPENWORK_OPENCODE2_BIN`），不走 PATH／下載。[[ow-rt]] 行 612-625、1947-1952
3. 同一段程式在寫入任何狀態之前先判斷「是否全新安裝」：記號檔（伺服器設定、runtime 資料庫、`engine-v2-preview.json` 等）都不存在 → 全新安裝 → 要求 v2。`OPENWORK_ENGINE_V2_PREVIEW` 有設則不走此路。[[ow-rt]] 行 273-306、1492-1494
4. 內嵌伺服器一律先啟動 v1 引擎（`createManagedOpencodeServer`）。[[ow-emb]] 行 241-247
5. v2 預覽模組啟動時：全新安裝直接寫入「v2 啟用、聊天走 v2」的狀態檔；既有安裝若自動升級開啟（桌面預設開，`resolveDesktopEngineAutoUpgrade` 回傳 `true`），就等引擎閒置（最多檢查 60 次、每次 5 秒）後切換，失敗以指數退避重試（1 分鐘起、上限 1 天）。使用者手動選過 v1 則不升級。[[ow-v2]] 行 241-277、1444-1470、1517-1526；[[ow-rt]] 行 293-296；[[ow-up]]
6. v2 引擎的執行檔解析順序：`OPENWORK_OPENCODE2_BIN` → PATH 上的 `opencode2` → 下載並驗證。桌面版透過步驟 2 一律用打包版。[[ow-v2]] 行 303-323
7. 切換後聊天走 v2；以 `opencode2 serve` 啟動，一個 OpenWork 伺服器一個 v2 行程。[[ow-mv2]] 行 522-534

[推論] 手動驗收時用的是「新安裝 → v2 2.2.6」；若機器上已有舊 OpenWork 資料，可能還在 v1 或升級途中。要確認實際跑哪個，看 OpenWork 內的引擎切換畫面（`engine-switch.tsx`）或引擎行程的 `--version`；本次未實跑。

**未驗證**：聊天改走 v2 之後，v1 行程是否仍存活、其 MCP 設定是否也被載入（若是，同一個 server 會同時被兩個引擎各啟動一次）。v1 的 MCP 設定由 OpenWork 的 runtime 設定檔提供（`OPENCODE_CONFIG`）[[ow-pool]]，但 v1 何時實際連線未追。

## 2. 為使用者自行新增的 server 協商哪個協定版本

**結論（OpenWork 0.18.75 + OpenCode 2.2.6）：local 與 remote 都是 `legacy`，即傳統 `initialize` 握手，向 server 提出的版本是 SDK 預設清單中第一個 2026-07-28 之前的版本（`2025-11-25`）。不會送 `server/discover`，不會協商 2026-07-28。**

證據：

- OpenCode 2.2.6：`protocol` 未設定視為 legacy，SDK 不送 discover 探測。[[oc2-client]] 行 600-605；schema 說明「`legacy` (default)」[[oc2-schema]] 行 19-24。
- 同一 SDK 版本的 legacy 握手送出清單第一個舊版本號。[[sdk2-client]] 行 1039-1056；清單開頭是 `2025-11-25` [[sdk2-const]] 行 1-3。**[推論]**：清單在 client 內的完整推導（`legacyProtocolVersions`）未逐行追，結論是 `2025-11-25`；server 可以回覆更低的版本。
- OpenWork 轉換設定時只對名為 `openwork-cloud` 的 remote server 加 `protocol: "auto"`，其他都不帶 `protocol`。[[ow-v2]] 行 576-602；UI 新增的設定不含 `protocol` 欄位 [[ow-store]] 行 834-867
- 2.4.0 起預設改為 `auto`（探測 2026-07-28，不支援再退回 legacy）。[[oc2-schema-240]] 行 23；對照 2.3.2 仍是 legacy [[oc2-schema-232]] 行 23。OpenCode 官方文件頁現在寫「probes every server for the 2026-07-28 revision by default」[[oc-docs]]，這是 ≥2.4.0 的行為，**不適用 OpenWork 目前釘的 2.2.6**。
- v1 引擎（1.18.33，SDK 1.29.0）：只有舊版協定。HTTP 先試 Streamable HTTP，失敗再退回 SSE。[[oc1-mcp]] 行 269-283

要讓 OpenWork 用 2026-07-28 做**手動**測試：[原始碼] 引擎讀專案 `opencode.json` 的原生格式 `mcp.servers.<name>.protocol`（`auto` 或 `2026-07-28`）[[oc2-schema]] 行 26-43、[[oc2-cfgmcp]] 行 46-55；舊格式（v1 的 `mcp.<name>`）沒有 `protocol` 欄位 [[oc2-v1cfg]]。**未驗證**：專案層設定在 OpenWork 預設下是否被載入（沙箱強制時專案設定會被關閉，見第 8 節），以及與 OpenWork 自己推送的同名設定誰優先。

**協商結果在哪看**：OpenCode 內部有 `protocolVersion`，但狀態 API 只有 `connected／failed／…`，不含版本。[[oc2-schema]] 行 77-96；[[oc2-conn]] [推論] 驗收時要靠**範本 server 自己記錄**收到的 `initialize` 版本（或 HTTP 的 `MCP-Protocol-Version`），不能從 OpenWork 畫面讀。

## 3. stdio 關閉順序與寬限（Windows）

### 3.1 OpenCode v2 2.2.6（OpenWork 預設）

[原始碼] [[oc2-stdio]]、[[eff-spawner]]：

| 步驟 | 行為 |
|---|---|
| 1 | 結束 stdin（輸出佇列結束，`endOnDone`）。行 54-88、108 |
| 2 | 等行程結束最多 **2 秒**（`CLOSE_GRACE`）。行 10-11、71 |
| 3 | 呼叫 `kill(SIGTERM, forceKillAfter 2 秒)`。行 13-14、72 |
| 4（Windows） | Effect 4.1.0 的 spawner 在 Windows **不送任何訊號**，改執行 `taskkill /pid <pid> /T /F`（整棵行程樹、強制）。所以 SIGTERM 與 SIGKILL 在 Windows 上沒有區別，沒有「禮貌」階段。[[eff-spawner]] 行 152-166、503-525、584-613 |
| 4（POSIX） | SIGTERM 給行程群組，2 秒後 SIGKILL |

- 子行程在 Windows 不是 `detached`（`detached` 預設 `platform !== "win32"`），也不另用 Job Object。[[eff-spawner-opts]] 行 9-14。[推論] 這意味著**引擎行程本身若被硬殺，子行程不會自動連帶結束**（見 3.3）。
- Effect 文件註解：Windows 上 `taskkill` 殺整棵樹，只等 leader 結束，**比 leader 活得久的後代會留下**。[[eff-spawner]] 行 18-26
- 範圍：只有 OpenCode 自己走這條路徑時（關閉一個 server、設定移除／更新、工作區釋放、引擎正常結束）。
- **[推論]** OpenCode 實際執行環境是 Bun；它使用的 spawner 是 `NodeChildProcessSpawner`（`platform-bun` 套件只是轉出同一個模組）[[eff-bun]]，`taskkill` 行為不因 runtime 而異。引擎內是否真的掛 Node 版 layer 只確認到 `NodeServices` 被使用 [[oc2-pkg]]，本次未追到最終 `Layer`。

### 3.2 OpenCode v1 1.18.33（既有安裝升級前）

[原始碼] [[sdk1-stdio]] 行 205-240：`stdin.end()` → 2 秒 → `kill('SIGTERM')` → 2 秒 → `kill('SIGKILL')`。在 Windows，Node 的 `kill()` 一律強制終止，但**只殺直接子行程，不殺樹**（Node 文件）[[node-signal]]。若啟動指令被 `cross-spawn` 包成 `cmd.exe /c`，被殺的是 `cmd.exe`，其下的 server 可能留下。[推論]（v1 用 `cross-spawn`：[[sdk1-stdio]] 行 2、127-128。）

### 3.3 OpenWork 自己終止引擎時（影響最大）

[原始碼] [[ow-mv2]] 行 664-683：OpenWork 以 Node 的 `child.kill("SIGTERM")` 終止 `opencode2`，2 秒後 `SIGKILL`。在 Windows，Node 文件載明這是**立即強制終止**、不會執行行程內的收尾邏輯 [[node-signal]]。[推論] 結果：

- 引擎收不到「請關閉」的機會，**不會**對各 MCP server 執行第 3.1 節的 stdin 關閉＋2 秒＋`taskkill`。
- MCP server 只會因為管線另一端消失而看到 **stdin EOF**，沒有任何寬限或強制終止。server 必須自己在 EOF 時退出，否則留成孤兒。
- 觸發情境：結束 OpenWork、引擎崩潰後的重啟、套用沙箱設定時重啟引擎（`stopRuntime` → `start`，[[ow-v2]] 行 945-983）、切換引擎。

### 3.4 與 #6 的 300 ms 假設

OpenWork 的正常路徑給 **2 秒**，不是 300 ms；#6 取的 300 ms 來自 Claude Code，對 OpenWork 偏嚴但無害。真正要守的是：**stdin EOF 必須讓整條鏈（啟動器與其子行程）都退出，且不能依賴任何收尾時間**。

## 4. 崩潰重啟

**MCP server 崩潰**：

- OpenCode v2 本身**不自動重啟**。stdout 結束 → 回報「process exited with code …」＋ stderr 末 1000 字 → 該 server 狀態標為 `failed`，並關閉連線。[[oc2-stdio]] 行 17-19、200-221；[[oc2-index]] 行 465-470
- OpenWork 補了一層：每 **60 秒**（`mcpHealthMs`）對它記得的每個工作區目錄做一次比對，狀態為 `failed`／`disabled` 的 server 會呼叫「連線」重新啟動；同一份設定的重試至少間隔 **60 秒**（`mcpRetryMs`），所以崩潰到恢復約 **0–120 秒**。[[ow-v2]] 行 82-89、842-880、1011-1015、1268；比對規則行 644-677
- 設定變更、工作區就緒、UI 的重新連線也會觸發同一個比對。[[ow-v2]] 行 795-823、1259-1267
- 在恢復前，對 `failed` 的 server 呼叫工具會得到「not connected … Reconnect it from /mcps」之類錯誤。[[oc2-index]] 行 87
- 啟動失敗（例如啟動逾時、立即退出）：同樣標為 `failed`，OpenCode 內**不重試 stdio**；HTTP 才有暫時性錯誤重試（第 5、7 節）。[[oc2-client]] 行 356-370

**引擎崩潰**：OpenWork 的 `engineExited` 關閉後以 `2 秒 × 2^次數` 退避重啟，上限 300 秒；穩定運作滿 300 秒歸零。[[ow-v2]] 行 1316-1334。重啟後各工作區的 MCP 要等下次比對／使用才重新註冊（`mcpLocations` 保留，但引擎端是空的）。**[推論]**

## 5. 啟動逾時與工具清單逾時

OpenCode v2 2.2.6 的預設值（毫秒）：[原始碼] [[oc2-client]] 行 35-39、295、395-397

| 逾時 | 預設 | 作用 |
|---|---|---|
| `startup` | 30000 | `connect`（含 `initialize`）；HTTP 另以此作為整體重試期限（行 358） |
| `catalog` | 30000 | `tools/list`、`prompts/list`、`resources/list` |
| `execution` | 12 小時 | 工具呼叫與提示（不因進度通知重設）|
| 工作階段終止（HTTP DELETE） | 1000 | 關閉時 |

可設定：`opencode.json` 的 `mcp.timeout`（全域）與每個 server 的 `timeout.{startup,catalog,execution}`。[[oc2-schema]] 行 7-17；[[oc2-cfgmcp]] 行 41-54；[文件] [[oc-docs]]「Timeouts」。

**OpenWork 的限制**：

- UI 新增的 server **沒有**逾時欄位。[[ow-modal]]
- OpenWork 推給引擎的設定，若 server 設定有 `timeout`（單一數字），就把同一個數字同時套到 `startup`、`catalog`、`execution`。[[ow-v2]] 行 579-583
- OpenWork 自己另有等待：註冊一個 server 的請求逾時 30 秒；新增後「等工具就緒」最多 30 秒，逾時即回「tools not ready」錯誤（連線已存檔）。[[ow-v2]] 行 861-866、902-906
- v1：預設 30000 ms 連線；工具清單的逾時用 `mcp.timeout` 或 `experimental.mcp_timeout`。[[oc1-mcp]] 行 38、286、661-672

[推論] **首次啟動超過 30 秒就會失敗**。啟動器的首次解壓／殺毒掃描要在 30 秒內回應 `initialize`；#6 的 15 秒就緒上限在這個預算內。注意 stdio 啟動逾時後 OpenCode 會關閉連線（stdin EOF → 2 秒 → 殺樹），此時啟動器若正在回滾，會被打斷。

## 6. 多實例

- OpenCode v2 的 `Mcp` 服務是**每個 Location（工作區目錄）一份**；每份各自啟動自己的 stdio 行程，各自建立自己的 HTTP 連線與工作階段。[[oc2-index]] 行 203-210、387-420
- 目前預設**不共用**：`pool` 預設 `false`，且只有協商到 2026-07-28 的連線才能共用；未設 `protocol` 時開啟 `pool` 會改用 `auto`。[[oc2-schema]] 行 39-42；[[oc2-index]] 行 387-395、419。OpenWork 在 2.2.6 預設是 legacy，所以**不會共用**。
- 啟動時機：Location 啟動時對所有未停用的 server 並行啟動（非同步，不擋啟動）。[[oc2-index]] 行 656-675
- OpenWork 為每個工作區目錄各呼叫一次同步，所以**多個工作區 ＝ 多個實例**；使用者開著多個資料夾、或對話在不同目錄（如 git worktree），都各有一份。[[ow-v2]] 行 795-823、1011-1015
- 閒置回收：OpenWork 有「引擎實例回收器」，非作用中目錄閒置超過 **15 分鐘**會被釋放（`OPENWORK_ENGINE_INSTANCE_IDLE_TTL_MS` 可改）。[[ow-reap]] 行 24-28、108-140。**未驗證**：這是否作用在 v2 的目錄實例（它以 v1 的 `engineBaseUrl` 比對），以及釋放時 MCP 連線是否關閉。
- 同時存在 v1 與 v2 兩個引擎行程（第 1 節）：**未驗證**是否都載入 MCP 設定。
- 外部：使用者同時開 Claude Code、VS Code、OpenWork 時，還會有它們各自的實例（#3 結論不變）。

[推論] **#6 的「多實例」假設不但成立，而且常態化**：同一台機器同時有 N 個工作區 × （可能的）2 個引擎。

## 7. HTTP 模式

### 7.1 重連

OpenCode v2 2.2.6：[原始碼]

- **連線建立**：每次嘗試開新傳輸；暫時性錯誤（HTTP 408／429／5xx 但非 501、或 fetch 的網路錯誤）再試**兩次**，間隔 250 ms、1 秒，超過 `startup` 期限就不再試。[[oc2-client]] 行 56-62、237-249、358-370
- **工具清單**也會重試（同樣兩次，唯讀）；**工具呼叫不重試**。[[oc2-client]] 行 398-407
- **SDK 層的串流重連**：SSE 串流中斷以 1 秒起、×1.5、上限 30 秒、**最多 2 次**重連。[[sdk2-http]] 行 49-55
- **舊世代 session 過期**：帶 `Mcp-Session-Id` 的請求收到 **404**，或 **400 且內文含「Bad Request: Server not initialized」**，視為 server 已不認得這個連線 → 關閉並重新連線，原請求重送一次。新世代連線沒有 session，不適用。[[oc2-client]] 行 301-323；[[oc2-conn]] 行 130-150
- 連線**自行關閉**（`onclose`）→ 狀態 `failed`，不自動重連；靠 OpenWork 的 60 秒比對（第 4 節）。[[oc2-index]] 行 465-470
- [推論] 閒置時 server 重啟、用同一個埠：下一次請求若帶舊 session ID，Python SDK 對不認得的 session 回 404，OpenCode 會自動重連並重送一次；但若請求落在**重啟空窗**（連線被拒），工具呼叫直接失敗、不會觸發重連，因為此時狀態仍是 `connected`，OpenWork 的比對看不到問題。要等下一個請求命中已起來的 server 才恢復。
- v1（SDK 1.29.0）：串流重連同為 `maxRetries 2`、初始 1 秒。[[sdk1-http]]

### 7.2 送出的 `Origin`

- OpenCode 只設定使用者在 `headers` 填的內容；SDK 的 Streamable HTTP 傳輸程式碼**沒有**設定 `Origin`（搜尋整份只有 same-origin 轉址策略相關）。[[oc2-client]] 行 349-353；[[sdk2-http]]（`origin` 僅出現在轉址相關）
- [推論] 它用 runtime 的 `fetch`（非瀏覽器），一般不會自動加 `Origin`，所以 **應該不送 `Origin`**，對只綁 `127.0.0.1` 並驗證 `Origin` 的 server（無 `Origin` → 允許）不會被擋。**未實測**：Bun 的 `fetch` 實際行為需在 server 端記錄請求標頭確認。
- 本機 URL 不會被加 `?codemode=false`（`localhost`、`::1`、`127.x.x.x` 例外）。[[oc2-client]] 行 345-347、591-598。非本機位址會被加這個查詢參數，必要時再重試原網址。

### 7.3 能否由 client 代啟 HTTP server

**不能**。remote 設定只有 `url`、`headers`、`oauth` 等，沒有啟動指令；local 設定只做 stdio。[[oc2-schema]] 行 26-72。OpenWork 的 UI 也只有「URL」或「stdio 指令」兩種。[[ow-modal]]（OpenWork 內的「managed MCP」是 OpenWork 自己的 OAuth 轉接閘道，不是代啟使用者的 server。[[ow-srv]] 行 4366-4374）HTTP server 必須由使用者／安裝程式／工作排程器／啟動器自行啟動。

### 7.4 OAuth 探測

UI 新增 URL 時預設不帶 `oauth`；引擎只在收到 401 時進入 `needs_auth`（無儲存 token 且不開瀏覽器）。[[oc2-client]] 行 566；[[ow-store]] 行 848-854。本機免認證 server 不受影響。**[推論]**

## 8. 設定檔位置與格式

### 8.1 OpenWork 實際使用的來源

| 層 | 位置與格式 | 備註 |
|---|---|---|
| OpenWork 工作區層（UI 新增走這裡） | OpenWork 的 runtime 資料庫（SQLite）內，每個工作區一筆 JSON，鍵 `mcp.<name>`。[[ow-rocs]] 行 15-26、68-73、94-96；[[ow-mcp]] 行 646-662 | 不是 `opencode.json`；使用者看不到檔案 |
| 專案層 | 工作區根（含往上各層）的 `opencode.json`／`opencode.jsonc`，以及 `.opencode/`、`.claude/`、`.agents/` 目錄中的同名檔 [[oc2-disc]] 行 12、82-83；OpenWork 的清單功能也讀它 [[ow-mcpfile]] 行 526-558 | 沙箱「專案設定隔離」開啟時，引擎以 `OPENCODE_CONFIG_PROJECT_DISABLE=1` 啟動，專案層被忽略。[[ow-mv2]] 行 527 |
| 全域層 | 引擎全域設定目錄（`OPENCODE_CONFIG_DIR` 覆寫）；OpenWork 把此變數指向它自己的私有目錄。[[ow-mv2]] 行 530；[[oc2-global]] 行 79 | Windows 實際目錄**未驗證** |
| 系統層 | `%ProgramData%\opencode`。[[oc2-disc]] 行 27-32 | |

- **`.mcp.json` 不讀**：在 OpenWork `dev`（`apps`、`packages`）與 OpenCode 2.2.6／1.18.33 的 `packages` 搜尋 `.mcp.json` 都沒有任何讀取。[原始碼] OpenCode 的相容載入只讀 `.claude`、`.agents` 的 **skills**。[[oc2-compat]] 行 41-58、84
- **兩套格式**：
  - OpenWork／v1 風格：`mcp.<name> = { type: "local", command: [..], environment, cwd, enabled, timeout(單一數字) }`，或 `{ type: "remote", url, headers, oauth }`。[[ow-valid]] 行 78-103；[[ow-v2]] 行 576-602
  - OpenCode v2 原生：`mcp = { timeout?, servers: { <name>: {type, command, cwd, environment, disabled, timeout:{startup,catalog,execution}, protocol, pool, codemode} } }`，同時接受 v1 風格並轉換。[[oc2-schema]]；[[oc2-norm]] 行 250-315
- `command` 是**陣列**：第一個元素是執行檔，其餘是引數，**不經 shell**。[[oc2-client]] 行 328-337
- `environment` **只加在引擎的環境上**（見第 10 節）；`cwd` 相對路徑從工作區目錄解析，預設就是工作區目錄。[[oc2-stdio]] 行 27-44；[文件] [[oc-docs]]
- 官方文件 [[oc-docs]] 另列 `{env:NAME}` 變數替換（JSON 內不展開 `$NAME`）。

### 8.2 對範本的含意

- 不能用「根目錄放一份 `.mcp.json`」讓 OpenWork 自動發現。手動驗收需在 OpenWork UI 加（stdio 只能填一行指令；HTTP 填 URL），或在專案放 `opencode.json`（可帶 `cwd`、`environment`、`timeout`、`protocol`）。
- 範本若要提供「給 OpenWork 用的設定片段」，格式是 OpenCode 的 `mcp` 區塊，不是 `mcpServers`。

## 9. UI 新增 server 的限制

[原始碼] [[ow-modal]]、[[ow-store]]：

| 項目 | 行為 |
|---|---|
| 指令 | 單一文字欄位，`trim().split(/\s+/)` 切成陣列。行 145 |
| 含空白的路徑 | **無法表達**：`C:\Program Files\x\y.exe` 會被切成三段。沒有引號處理 |
| 引數 | 與指令同一欄位，同樣以空白切割；含空白的引數同樣無法表達 |
| 環境變數 | **沒有欄位**（只有 OpenWork 內建的 `openwork-ui` 項目會帶）。[[ow-store]] 行 434-448 |
| `cwd` | 沒有欄位，用工作區目錄 |
| 逾時／`protocol`／`pool` | 沒有欄位 |
| HTTP | 只有 URL、可展開的 OAuth 進階欄位；沒有自訂標頭欄位 |
| 名稱 | 只允許字母數字（不得以 `-` 開頭），且不得與 OpenWork Connect 保留名衝突。[[ow-valid]] 行 38-76 |
| 新增後 | 寫入工作區設定 → 同步到引擎 → 最多等 30 秒等工具就緒，失敗仍留下設定。[[ow-srv]] 行 4376-4411；[[ow-v2]] 行 895-908 |
| 更新同名設定 | 先移除再註冊 → 會**重啟**該 server。[[ow-v2]] 行 884 |

[推論] 因此**範本的啟動指令必須是不含空白的單一路徑加（也不含空白的）引數**，才能被 UI 輸入。範本安裝根目錄若落在 `C:\Program Files`，手動驗收就必須改用專案 `opencode.json`（陣列格式，無此問題），或安裝到不含空白的路徑。

## 10. Windows 細節

### 10.1 指令解析（`.cmd`／`.exe`／PATHEXT）

- **v2（預設）**：以 Node 風格的 `spawn(command, args, { shell: undefined })` 啟動，不經 shell；沒有任何 `.cmd` 或 PATHEXT 補強。[[eff-spawner]] 行 649-678；[[eff-spawner-opts]]。[推論] Node 文件載明 Windows 上 `.bat`／`.cmd` 不經 shell 無法直接執行 [[node-bat]]，所以 `npx`、`uvx` 這類實為 `.cmd` 的指令可能直接失敗；`.exe` 可以，PATH 上的 `.exe` 可不寫副檔名。引擎在 Bun 執行，Bun 對 `child_process` 的實作可能不同，**未實測**，建議一律寫**含 `.exe` 的絕對路徑**。
- **v1**：用 `cross-spawn`，會處理 `.cmd`。[[sdk1-stdio]] 行 2
- PATHEXT 會被傳進引擎環境（見 10.2），但 v2 沒有利用它。

### 10.2 環境變數繼承

- OpenWork 啟動引擎時**只傳白名單**：`PATH`、`PATHEXT`、`SystemRoot`、`COMSPEC`、`USERPROFILE`、`APPDATA`、`LOCALAPPDATA`、`TEMP/TMP`、`ProgramData`、`ProgramFiles*`、`LANG` 等、proxy 相關變數，以及 CA 憑證變數。使用者自設的其他環境變數**不會**傳給引擎。[[ow-mv2]] 行 356-365、393-405、462
- OpenCode v2 啟動 stdio server 時 `extendEnv: true`：環境 ＝ 引擎行程環境（上述白名單）＋設定檔的 `environment`。[[oc2-stdio]] 行 104-112；[[eff-spawner]] 行 181-189
- [推論] **MCP server 看不到使用者在 Windows 設的環境變數**（除白名單外）。UI 又沒有 `environment` 欄位，所以範本不能依賴環境變數取得設定（例如更新來源、除錯開關）；要走自己的設定檔，或在專案 `opencode.json` 的 `environment` 設。
- Windows 環境變數名稱大小寫不敏感，但 Effect 把 `process.env` 展開成一般物件後再覆寫；若設定檔的 `environment` 與繼承的鍵只差大小寫（`Path` 對 `PATH`）會並存。**[推論]**，本次未驗證其後果，建議避免覆寫 `PATH`。

### 10.3 含空白路徑

- stdio：指令與引數是陣列，每個元素直接傳給 `spawn`，沒有 shell，所以**檔案層面**含空白的路徑沒問題；問題只在 UI 的空白切割（第 9 節）。
- `cwd`：由 `resolveCwd` 解析，`~` 展開為主機 home。[[oc2-stdio]] 行 38-44
- 工作區目錄本身含空白、非 ASCII：**未驗證**。

### 10.4 輸出與編碼

- stdout 逐行（換行 `\n`）解析，單行上限 16 MiB（超過關閉連線）；空白行忽略；`\r\n` 容忍。[[oc2-stdio]] 行 15-16、136-165
- stderr 只進除錯日誌（level debug），不是錯誤；程序非預期結束時附 stderr 末 1000 字。[[oc2-stdio]] 行 175-189、200-221。**沒有**把 stderr 顯示在 OpenWork UI 的明確證據（未驗證）。

## 11. 結果是否推翻 #6 的假設

**沒有推翻，但有五處要補強或改寫驗收條件。**

| #6 的假設 | 對 OpenWork 的結論 |
|---|---|
| 固定路徑啟動器、client 設定永遠指向它 | **成立，附帶限制**：UI 輸入的路徑不能有空白；v2 不處理 `.cmd`，啟動器要是 `.exe`（或手動驗收改用專案 `opencode.json`）；環境變數不會傳到 server |
| stdio：下次啟動才生效、server 不自行結束 | **成立**。OpenWork 只在三種時機重啟 server：同名設定被更新（先移除再註冊）、server 失敗後 60 秒內的健康比對、引擎／Location 重啟。長時間不關 OpenWork 就會一直跑舊版；這是預期內 |
| HTTP：閒置時退出、啟動器同一埠重啟 | **大致成立，有空窗**。舊世代連線帶舊 session 會 404 → 自動重連一次。但請求落在重啟空窗會直接失敗且**不觸發重連**；OpenWork 只重啟狀態為 `failed` 的 server，不會因為這個失敗介入。因此「閒置 10 分鐘才重啟」是對的，空窗要短。**需實測**（#6「未驗證」第 1 項） |
| 就緒前失敗由啟動器回滾（15 秒） | **成立**。OpenCode 的啟動逾時預設 30 秒，OpenWork 註冊逾時 30 秒，大於 15 秒；但啟動器已在回滾時若遇逾時，會被「stdin EOF → 2 秒 → `taskkill /T /F`」打斷，標記檔／狀態檔必須可被中斷 |
| 最壞情況：stdin EOF 後 300 ms 內結束、行程樹隨時可能被殺、多實例 | **全部成立，且 OpenWork 比假設更壞**：①OpenWork 硬殺引擎時（結束程式、套用沙箱設定重啟引擎），server 只看到 stdin EOF，**沒有**寬限也**不保證**被終止——必須自行退出，啟動器與其子行程都要隨 EOF 退出；②正常關閉是 2 秒＋整樹強制終止；③多實例是常態（每個工作區一個，可能 v1 與 v2 各一） |

**新增的假設與風險**：

1. **協定**：OpenWork 手動驗收只涵蓋舊世代 `initialize`（版本 `2025-11-25`）。#12 的修訂已預期此點，本次**證實**；新世代只能靠自動測試，或用專案 `opencode.json` 的 `protocol` 另行手動驗證（尚未驗證可行）。
2. **版本漂移**：OpenWork 一升到 OpenCode ≥2.4.0，預設就變 `auto`（先送 `server/discover`）。範本的 dual-era 預設在兩邊都應通過，但**驗收記錄必須寫下 OpenWork 版號與引擎版號**。
3. **環境變數**：不能依賴。
4. **探測失敗的風險**：`auto` 模式下，若 server 對 `server/discover` 的回應不合規，OpenCode 才會退回 legacy；範本的新舊雙世代路由要在 `auto` 下驗證一次（需自行設定 `protocol: "auto"`，見第 2 節）。

## 12. 手動驗收（OpenWork × stdio／HTTP）的含意 [推論]

1. **前置**：記錄 OpenWork 版號（目前 0.18.75）與引擎版號（2.2.6）。新安裝的機器以確保走 v2；舊機器要確認引擎。
2. **協定**：2 格都落在 `legacy`（2025-11-25）。範本 server 要自己把協商到的版本寫進日誌（OpenWork 不顯示）。新世代用自動測試，或另開一格 `protocol: "auto"`（專案 `opencode.json`）手動確認。
3. **stdio 設定方式**：UI 新增（路徑不得有空白，指令為 `.exe` 絕對路徑，無環境變數）；若安裝路徑有空白，改用專案 `opencode.json` 陣列格式。兩種都要試一次。
4. **要觀察的行為**（每項先寫好預期）：
   - 新增後 30 秒內工具出現；
   - 關閉 OpenWork：stdio 行程與其子行程全部消失（工作管理員／`tasklist`），注意**硬殺**路徑（結束程式）看是否有孤兒；
   - 刪除或更新該 server 設定：行程在約 2 秒內結束；
   - 手動殺掉 server：約 0–2 分鐘內自動恢復，期間工具呼叫得到「未連線」錯誤；
   - 同時開兩個資料夾：確認出現兩個實例，更新鎖行為正確；
   - 同時存在 v1／v2 引擎時是否有重複實例（目前**未驗證**）。
5. **HTTP**：需自行先啟動 server；用 `127.0.0.1`。伺服端記錄 `Origin`、`Host`、`MCP-Protocol-Version`、session ID，確認 `Origin` 是否出現。測重啟：閒置後讓啟動器重啟同一埠，下一次呼叫是否自動恢復（舊 session → 404 → 重連）。
6. **不要把 #3 的「根目錄 `.mcp.json`」當驗收前提**；OpenWork 不讀。

## 13. 未驗證清單（建議實測）

- 實際安裝後引擎版本與是否同時有 v1／v2 行程；v1 是否也啟動 MCP server。
- Windows 上 Bun 的 `child_process.spawn` 對 `.cmd`、PATHEXT 的處理；`taskkill /T /F` 在 OpenCode 實際執行環境下的結果。
- Bun `fetch` 是否送 `Origin`。
- HTTP server 重啟時 OpenWork 的實際恢復時間（含 60 秒比對與 `backedOff` 的互動）。
- 專案 `opencode.json` 在 OpenWork 預設下是否被載入、與 OpenWork 推送的同名設定誰優先。
- OpenWork 硬殺引擎後 stdio 子行程（含啟動器子行程）是否殘留。
- 引擎實例回收器是否影響 v2、釋放時是否關閉 MCP 連線。
- UI 是否顯示 server 的 stderr；Windows 全域設定目錄的實際路徑。
- OpenCode 2.4.0 以後（`auto` 為預設）的其他 MCP 行為差異，只確認了協定預設與 stdio／逾時常數相同。

## 出處

釘住的 commit：OpenWork `dev` `f77ce2d4b0017d5adf451dcc1ae2760c062628e1`（行號依此）；OpenCode `v2.2.6` = `dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06`、`v1.18.33` = `51ef4be1d3c122f18fefb510dca8d778571f4f18`；MCP TypeScript SDK `v2.3.1` = `fcef852f6cdafea07f36cf6fae69b37c8adf85be`、`v1.29.0` = `e12cbd7078db388152f6e839abdbe09ba01f3f32`；Effect `@effect/platform-node-shared@4.1.0` = `9a91b1926a5fbfaffd302a7a41a94d4d53a1154e`。

[ow]: https://github.com/different-ai/openwork/tree/f77ce2d4b0017d5adf451dcc1ae2760c062628e1
[ow-rel]: https://github.com/different-ai/openwork/releases/tag/v0.18.75
[ow-const]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/constants.json
[ow-prep]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/desktop/scripts/prepare-sidecar.mjs#L118-L151
[ow-prep2]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/desktop/scripts/prepare-opencode-v2.mjs#L15-L49
[ow-rt]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/desktop/electron/runtime.mjs
[ow-emb]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/embedded.ts#L241-L247
[ow-v2]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/engine-v2-preview.ts
[ow-up]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/engine-auto-upgrade.ts
[ow-mv2]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/managed-opencode-v2.ts
[ow-pool]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/engine-pool.ts#L1149-L1162
[ow-reap]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/engine-instance-reaper.ts
[ow-srv]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/server.ts
[ow-mcp]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/mcp.ts#L646-L662
[ow-mcpfile]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/mcp.ts#L522-L572
[ow-rocs]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/runtime-opencode-config-store.ts
[ow-valid]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/server/src/validators.ts
[ow-modal]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/app/src/react-app/domains/connections/modals/add-mcp-modal.tsx#L133-L147
[ow-store]: https://github.com/different-ai/openwork/blob/f77ce2d4b0017d5adf451dcc1ae2760c062628e1/apps/app/src/react-app/domains/connections/store.ts
[oc2-pkg]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/package.json#L98-L107
[oc2-root]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/package.json#L44-L81
[oc2-client]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/mcp/client.ts
[oc2-stdio]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/mcp/stdio.ts
[oc2-conn]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/mcp/connection.ts
[oc2-index]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/mcp/index.ts
[oc2-schema]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/schema/src/mcp.ts
[oc2-cfgmcp]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/config/plugin/mcp.ts
[oc2-norm]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/config/normalize.ts#L250-L315
[oc2-disc]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/config/discovery.ts
[oc2-compat]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/config/plugin/compatibility.ts
[oc2-global]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/util/src/global.ts#L79
[oc2-v1cfg]: https://github.com/anomalyco/opencode/blob/dc2ffcf8bf26f9e669b6aa22b95f50e12be15e06/packages/core/src/v1/config/mcp.ts
[oc2-schema-232]: https://github.com/anomalyco/opencode/blob/v2.3.2/packages/schema/src/mcp.ts#L19-L24
[oc2-schema-240]: https://github.com/anomalyco/opencode/blob/v2.4.0/packages/schema/src/mcp.ts#L19-L24
[oc1-pkg]: https://github.com/anomalyco/opencode/blob/51ef4be1d3c122f18fefb510dca8d778571f4f18/packages/opencode/package.json#L83
[oc1-mcp]: https://github.com/anomalyco/opencode/blob/51ef4be1d3c122f18fefb510dca8d778571f4f18/packages/opencode/src/mcp/index.ts
[oc-docs]: https://opencode.ai/docs/mcp-servers/
[sdk2-client]: https://github.com/modelcontextprotocol/typescript-sdk/blob/fcef852f6cdafea07f36cf6fae69b37c8adf85be/packages/client/src/client/client.ts#L1039-L1056
[sdk2-const]: https://github.com/modelcontextprotocol/typescript-sdk/blob/fcef852f6cdafea07f36cf6fae69b37c8adf85be/packages/core/src/constants.ts#L1-L3
[sdk2-http]: https://github.com/modelcontextprotocol/typescript-sdk/blob/fcef852f6cdafea07f36cf6fae69b37c8adf85be/packages/client/src/client/streamableHttp.ts
[sdk1-stdio]: https://github.com/modelcontextprotocol/typescript-sdk/blob/e12cbd7078db388152f6e839abdbe09ba01f3f32/src/client/stdio.ts
[sdk1-http]: https://github.com/modelcontextprotocol/typescript-sdk/blob/e12cbd7078db388152f6e839abdbe09ba01f3f32/src/client/streamableHttp.ts#L8-L11
[eff-spawner]: https://github.com/Effect-TS/effect/blob/9a91b1926a5fbfaffd302a7a41a94d4d53a1154e/packages/platform/node-shared/src/NodeChildProcessSpawner.ts
[eff-spawner-opts]: https://github.com/Effect-TS/effect/blob/9a91b1926a5fbfaffd302a7a41a94d4d53a1154e/packages/platform/node-shared/src/internal/nodeChildProcessSpawner.ts
[eff-bun]: https://github.com/Effect-TS/effect/blob/9a91b1926a5fbfaffd302a7a41a94d4d53a1154e/packages/platform/bun/src/BunChildProcessSpawner.ts
[node-signal]: https://nodejs.org/api/process.html#signal-events
[node-bat]: https://nodejs.org/api/child_process.html#spawning-bat-and-cmd-files-on-windows
