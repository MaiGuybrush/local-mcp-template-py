# MCP server 生命週期、傳輸與 client 設定（Windows x64、自我更新情境）

調查日期：2026-11-30。方括號是出處連結（清單在文末）。標記說明：

- **[文件]**：規格或官方文件明載（未另標記者皆屬此類）。
- **[原始碼]**：讀 SDK / VS Code 原始碼所得，非公開承諾，改版可能變動。
- **[實測]**：本次在 Windows 上跑實驗所得（方法見第 7 節）。
- **[推論]**：本文的設計判斷，非出處原文。
- **未文件化**：本次查閱的來源中找不到，不猜。

## 0. 版本基準與必須先知道的事

| 項目 | 版本 |
|---|---|
| MCP 規格 | **2026-07-28**（前一版 2025-11-25）[[changelog]] |
| Python SDK `mcp` | **2.3.0**（2026-10-02）；1.x 最新 1.30.0 [[pypi]]；1.x 僅維護模式 [[rel200]] |
| Claude Code | 文件 changelog 最新 2.1.332（2026-11-25）[[cc-log]] |
| VS Code | 原始碼查閱 tag 1.148.0（2026-11-25 發布）[[vsc-tag]] |

1. **2026-07-28 是破壞性改版**：移除 `initialize` 握手與 `Mcp-Session-Id` session，改為每個請求在 `_meta` 帶版本與能力；伺服器 MUST 實作 `server/discover`；移除 HTTP GET 串流與 `Last-Event-ID` 續傳，變更通知改走 `subscriptions/listen`；移除 `ping`；Roots、Sampling、Logging 標為 Deprecated。[[changelog]]
2. 舊版（≤2025-11-25）client 連只支援新版的 server 會失敗；要兩者通吃，server 需做 dual-era。[[versioning]] Python SDK 2.x 預設就同時服務兩個世代。[[rel200]]
3. **VS Code 現在有兩套 MCP client**：預設方向是 **Copilot harness**（Copilot SDK runtime）；舊的 **Local harness**（VS Code 內建 client）已棄用，**2027 年 2 月移除**。[[vs-harness]] 兩者讀的設定檔、啟動控制都不同。[[vs-cfg]] 驗收條件應寫明是哪一個。[推論]

## 1. stdio 模式

### 1.1 規格要求

- client 把 server 當子行程啟動。[[stdio]]
- 2026-07-28：server 非預期結束時，client **SHOULD** 重啟；進行中請求遺失、可重送；`subscriptions/listen` 要重建。[[stdio]]
- 啟動時機、啟動逾時、同時實例數：規格未規定。雙世代 client 用 `server/discover` 探測，「合理逾時內無回應」即當舊版退回 `initialize`（秒數未定）。[[stdio]]

### 1.2 何時啟動、重啟

**Claude Code** [[cc-mcp]]

- session 開始時連線 [[cc-sdk]]；預設非阻塞、背景連線。[[cc-env]] 本機 stdio server 預設一次平行連 3 個（`MCP_SERVER_CONNECTION_BATCH_SIZE`）。[[cc-env]] `-p`／Agent SDK 第一回合可能等待連線，規則見 [[cc-sdk]]。
- 中途行程結束：**互動 session 標為 failed，不自動重啟**，需在 `/mcp` 選 Reconnect。`claude -p` 與 Agent SDK 則在下次呼叫該 server 工具時重啟。[[cc-mcp]]
- 首次連線失敗：stdio 不自動重試。[[cc-mcp]]（plugin 提供的 stdio server 失敗後 15 分鐘內新 session 會略過連線。[[cc-mcp]]）
- plugin server 隨啟用／停用／reload 連線與斷線。[[cc-mcp]]
- v2 runtime 會先探測新協定。未設 `MCP_PROTOCOL_NEGOTIATION` 時，可能對某 stdio server 7 天內不再探測（例如 server 一被探測就退出）。[[cc-mcp]] changelog 2.1.318：3 秒內因自身原因死掉的 server 也會被固定用舊握手 7 天。[[cc-log]] 文件另提示啟動超過 3 秒的 stdio server 可能看不到新協定（建議改用已安裝程式而非 `npx`）。[[cc-mcp]]

**VS Code：Copilot harness**

- 有 Start / Stop / Restart / Enable / Disable。Stop 只結束本次執行，「之後的請求可再次啟動」；Restart 對 Copilot runtime server 是先 Stop 再 Start。[[vs-manage]]
- `chat.mcp.autostart` **不**控制 Copilot runtime；要阻止啟動請 Disable。[[vs-manage]]
- workspace 的 `.mcp.json`／`.vscode/mcp.json` 受 Workspace Trust 控管；受信任後可直接啟動，設定變更後也不另外詢問。[[vs-manage]]
- 確切啟動時點、崩潰後是否自動重啟：**未文件化**。

**VS Code：Local harness（編輯器內建 client）**

- 送出 chat 訊息時依 `chat.mcp.autostart` 啟動：`never`／`onlyNew`／`newAndOutdated`（預設：從未跑過或設定有變）。disabled 與 error 狀態的 server 排除。[[vs-manage]]
- [原始碼] 呼叫工具時若 server 未執行會先啟動；Stopped 與 Error 都可再啟動，所以崩潰後是「下次使用時」重啟，非立即重啟。[[vsc-server]]（`callOn`、`start`）
- [原始碼] 設定定義改變時停止 server，之後按需重啟。[[vsc-service]]
- `dev.watch` 可在檔案變更時重啟（僅 editor-managed 格式）。[[vs-cfg]]

### 1.3 關閉訊號

| 誰 | 順序 |
|---|---|
| 規格 [[stdio]] | 關閉 server 的 stdin → 等待 → 逾時則強制終止（Windows：`TerminateProcess` 或 Job Object）。server **SHOULD** 在 stdin EOF 時盡快結束，這是唯一可攜的優雅關閉訊號 |
| Claude Code（Windows，≥2.1.296）[[cc-mcp]] | 關 stdin → **300 ms** 後仍存活就結束**整個行程樹**。更早版本直接砍行程樹。（macOS/Linux：SIGINT → 100 ms → SIGTERM → 400 ms → SIGKILL） |
| VS Code Local 1.148.0 [原始碼] [[vsc-stop]] | `stdin.end()` → 10 秒 → polite 階段（Windows 上有 pid 時不做任何事）→ 再 10 秒 → 強制 `killTree` |
| VS Code Copilot harness | **未文件化** |
| Python SDK client 2.3.0 [原始碼] [[sdk-client]] [[sdk-win]] | 關 stdin → 2 秒 → 終止 Job Object（Windows 為硬砍整棵樹） |

[推論] 以最嚴的 300 ms 為預算：收到 stdin EOF 立即結束，清理與更新套用不要放在關閉路徑上。Windows 上不要依賴任何 POSIX signal。
[實測] `MCPServer`（2.3.0）閒置時關 stdin，約 0.17 秒以 exit code 0 結束。有長時間工具正在執行時的退出時間未測。

### 1.4 stdout／stderr

- stdout 只能是 MCP 訊息：UTF-8、一行一則、訊息內不得換行。stderr 可寫任何 UTF-8 日誌；client 可擷取、轉送或忽略，且不應把 stderr 當成錯誤。[[stdio]] [[transports-old]]
- Claude Code：`claude --debug=mcp` 後可在 `~/.claude/debug/<session-id>.txt` 讀 server stderr。[[cc-debug]]
- VS Code Local [原始碼]：stderr 逐行寫入該 server 輸出頻道（Warning 等級，前綴 `[server stderr]`）。[[vsc-node]] UI 用 **Show Output** 查看。[[vs-manage]]
- Copilot CLI：會過濾掉非 JSON 行，但仍要求診斷輸出寫 stderr；超過 1 MB 的行不做檢查直接轉送。[[gh-ref]]（VS Code 內的 Copilot harness 是否相同：未文件化。）
- Python SDK 2.3.0 [原始碼]：`stdio_server()` 服務期間把 fd 0 指向 null、fd 1 指向 stderr，工具內的 `print` 與子行程輸出不會汙染協定通道；離開時還原。[[sdk-stdio]] [實測] 工具內 `print`（含 `flush=True`）出現在 stderr。**服務開始前與結束後**的輸出不在保護範圍。1.x 的 `stdio_server` 沒有這層轉向 [原始碼] [[sdk1-stdio]]。

### 1.5 啟動逾時

| Client | 值 |
|---|---|
| Claude Code | `MCP_TIMEOUT`，預設 **30000 ms**。[[cc-env]] `MCP_CONNECT_TIMEOUT_MS`（預設 5000）只是阻塞式啟動（`MCP_CONNECTION_NONBLOCKING=0` 或 `alwaysLoad`）等待整批的時間，逾時者續在背景連。[[cc-env]] stdio 工具呼叫閒置逾時預設 30 分鐘；呼叫總時限 `MCP_TOOL_TIMEOUT` 預設約 28 小時。[[cc-env]] |
| VS Code Local | [原始碼] `initialize` 路徑上未見逾時，只每 5 秒記錄「Waiting for server…」。[[vsc-rh]] 文件未載。 |
| Copilot（CLI 文件） | server 欄位 `timeout`（工具探索與呼叫），預設 30000 ms；同頁又寫連線預算「下限 60000 ms」。`slowConnectionThresholdMs` 預設 10000 只影響警告。[[gh-ref]] VS Code 文件把 runtime 專屬選項指向 CLI 文件 [[vs-cfg]]，但 VS Code 內的實際值**未文件化**。 |

### 1.6 能否同時多個實例

- **可以，必須假設會發生。** VS Code 文件明載：Copilot runtime 與編輯器可**各自獨立**連到同一個設定的 server。[[vs-manage]]
- stdio 的定義是 client 啟動自己的子行程 [[stdio]]；[推論] 所以 VS Code、Claude Code、多個 session／視窗各有各的行程。規格與兩個 client 都沒有提供單一實例保證。[實測] 同一支 server 兩個 stdio 實例可並存。
- Claude Code subagent 的 inline `mcpServers` 會在 subagent 啟動時另行連線、結束時斷線；以名稱引用者共用父 session 連線。[[cc-sub]]
- `claude mcp list`／`get` 會做健康檢查連線。[[cc-mcp]] [推論] 對 stdio 即會短暫啟動一個實例。
- 同一 session 內是否保證單一行程：**未文件化**。

## 2. Streamable HTTP 模式（localhost）

### 2.1 誰啟動

- 規格：server 是**獨立行程**，可服務多個 client。[[http]]
- 兩個 client 的 HTTP 設定只有 `url`／`headers` 等欄位，沒有啟動指令 [[cc-mcp]] [[vs-cfg]]；VS Code 文件的分法是「URL 用於遠端 server，command 用於啟動本機行程」。[[vs-add]] **client 代為啟動 HTTP server 的機制未文件化**；[推論] 需由使用者、安裝程式、工作排程器或啟動器自行啟動，並處理開機自啟與更新後重啟。

### 2.2 規格的本機安全要求

[[http]]（2025-11-25 版同樣要求 [[transports-old]]）

- server **MUST** 驗證所有連入連線的 `Origin`；有帶且無效時 **MUST** 回 403。
- 本機執行時 **SHOULD** 只綁 `127.0.0.1`，不綁 `0.0.0.0`。
- **SHOULD** 對所有連線做認證。

2026-07-28 另要求：單一 endpoint 收 POST；每個請求帶 `MCP-Protocol-Version`、`Mcp-Method`（`tools/call` 等另帶 `Mcp-Name`），與 body 不符回 400 / `-32020`；只支援新版的 server 對 GET／DELETE **SHOULD** 回 405；關閉回應串流即代表取消。[[http]]

### 2.3 Python SDK 2.3.0 預設

- `mcp.run(transport="streamable-http")` 預設 `127.0.0.1:8000/mcp`。[[sdk-mcpserver]]
- 當 `host` 為 `127.0.0.1`／`localhost`／`::1` 且未傳 `transport_security`，自動啟用 DNS rebinding 防護：Host 允許 `127.0.0.1:*`、`localhost:*`、`[::1]:*`，Origin 允許對應的 `http://…:*`。[[sdk-mcpserver-sec]] **換成其他 host 值就不會自動啟用**。[原始碼] [[sdk-sec]]
- [實測]：無 Origin → 200；`http://localhost:1234` → 200；`http://localhost`（無埠）、`vscode-file://vscode-app`、`null`、外部網域 → 403；外部 Host → 421。
- 舊版（≤2025-11-25）有狀態 session 預設閒置 30 分鐘過期、上限 10000；過期或不認得的 session ID 回 404。[[sdk-mgr]] [[rel220]] 新版請求無 session。[[changelog]]
- 內建認證預設未啟用（需設 `auth`）。[原始碼] [[sdk-mcpserver]]
- [實測] 同一埠啟動第二個 HTTP 實例會啟動失敗退出（exit code 3）。[推論] HTTP 模式天然單一實例，但要處理埠衝突（含舊版本尚未退出）。

兩個 client 實際送出什麼 `Origin`：**未文件化**（VS Code Local 的 HTTP 傳輸原始碼未見自行設定 `Origin` [[vsc-http]]）。[推論] 保留 SDK 預設即可，驗收時用兩個 client 實測。

### 2.4 client 斷線與重連

**Claude Code** [[cc-mcp]]

- 中途斷線：指數退避重連最多 5 次（1 秒起每次加倍）；之後標 failed，部分情況背景續試最長約一天。
- 首次連線遇暫時性錯誤（5xx、拒絕連線、逾時）最多重試 3 次；認證或 not-found 錯誤不重試。
- 新協定連線的 `list_changed` 串流關閉後會重開，但有上限：10 秒內又關閉最多重開 3 次即停；撐超過 10 秒才關者，一小時內重開 5 次後下次約等 6 小時。要立刻取得新清單用 `/mcp` Reconnect。
- HTTP 有 per-request 首位元組計時（至少 60 秒）；工具閒置逾時預設 5 分鐘。
- 「discovery cache」可讓遠端 server 用上一 session 的工具清單、首次呼叫才連線；預設關閉（除非 gradual rollout 開啟），`MCP_DISCOVERY_CACHE` 控制。

**VS Code Local** [原始碼]

- 協定版本固定送 `2025-11-25` 的 `initialize`（未見 2026-07-28 支援）。[[vsc-proto]] [[vsc-rh]] 只支援新版的 server 會連不上。[[versioning]]
- 帶 session ID 的請求收到 400／404 時以新 session 重試。[[vsc-http]] [[vsc-server]]
- 首次請求收到非認證類 4xx 會退回嘗試舊 HTTP+SSE。[[vsc-http]]

**VS Code Copilot harness**：重連行為與支援的協定版本**未文件化**。

## 3. client 設定檔

### 3.1 位置

| Client | 範圍 | 檔案 | 頂層鍵 |
|---|---|---|---|
| Claude Code [[cc-mcp]] | local（預設，僅目前專案、私人） | `~/.claude.json` 內 `projects.<路徑>.mcpServers` | `mcpServers` |
| | project（版控共享） | 專案根 `.mcp.json` | `mcpServers` |
| | user（所有專案） | `~/.claude.json` | `mcpServers` |
| VS Code Copilot harness [[vs-cfg]] | user | `~/.copilot/mcp-config.json`（或 `$COPILOT_HOME/mcp-config.json`） | `mcpServers` |
| | workspace | workspace 根 `.mcp.json` | `mcpServers` |
| VS Code Local（棄用）[[vs-cfg]] | workspace | `.vscode/mcp.json` | `servers` |
| | user profile | profile 的 `mcp.json`（用指令 **MCP: Open User Configuration** 開啟；所查頁面未給磁碟路徑） | `servers` |

- Windows 上 Claude Code 文件的 `~/.claude` 指 `%USERPROFILE%\.claude`；可用 `CLAUDE_CONFIG_DIR` 改位置。[[cc-settings]]
- Claude Code 同名優先序：local > project > user > plugin > claude.ai connector，整筆覆蓋不合併。專案 `.mcp.json` 在互動 session 需使用者核准（`-p`／SDK 直接載入）。[[cc-mcp]]
- VS Code Extension 版 Claude Code 與 CLI 存同一份 MCP 設定，變更對**之後開始的對話**生效。[[cc-vscode]]
- Copilot CLI 另會從工作目錄往上到 repo 根讀 `.mcp.json` 與 `.github/mcp.json`，不讀 `.vscode/mcp.json`。[[gh-add]]
- Editor 可把符合條件的 `servers` 格式定義轉發給 Copilot；含 `${input:…}`／`${command:…}` 者會被拒絕。[[vs-cfg]]

### 3.2 格式

**一份根目錄 `.mcp.json` 兩邊都讀**（[推論]：範本首選；需兩個 client 實測）：

```json
{
  "mcpServers": {
    "my-server": {
      "type": "stdio",
      "command": "C:\\path\\to\\my-server.exe",
      "args": ["--transport", "stdio"],
      "env": { "MY_SETTING": "${MY_SETTING:-default}" },
      "tools": ["*"]
    }
  }
}
```

HTTP：

```json
{
  "mcpServers": {
    "my-server": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp",
      "tools": ["*"]
    }
  }
}
```

（`--transport` 參數、路徑與名稱是示意。）

- 欄位：`type`（`stdio`／`http`／`sse`）、`command`、`args`、`env`、`cwd`、`url`、`headers`、`tools`、`oauthClientId`。[[vs-cfg]] Copilot CLI 文件把 `tools` 列為必填。[[gh-ref]]
- `${VAR}`／`${VAR:-default}` 兩邊都支援。[[vs-cfg]] [[cc-mcp]] 可用位置略有差異：VS Code 文件列出 stdio 的 `command`／`args`／`env` 與 HTTP 的 `headers`；Claude Code 另含 `url`。
- Claude Code：有 `url` 沒 `type` 是設定錯誤；`streamable-http` 是 `http` 別名；`timeout`（ms）是每次工具呼叫上限。[[cc-mcp]] Claude Code 如何處理它不認得的 `tools` 欄位：**未文件化**。
- CLI 新增：`claude mcp add --transport stdio <name> -- <command> [args…]`；`claude mcp add --transport http <name> <url>`（`--scope local|project|user`、`--header`、`--env`）。[[cc-mcp]]

Local harness 格式（過渡期）：

```json
{ "servers": { "my-server": { "type": "http", "url": "http://127.0.0.1:8000/mcp" } } }
```

stdio 另支援 `cwd`、`envFile`、`dev`；變數語法是 `${env:NAME}`、`${input:id}`。[[vs-cfg]]

## 4. 與自我更新 server 相關事項

### 4.1 Windows 檔案鎖

- `DeleteFile` 在檔案另有一般 I/O 或 memory-mapped handle（且未以 `FILE_SHARE_DELETE` 開啟）時會失敗。[[ms-delete]]
- [實測]（行程仍在使用該檔時）：

| 對象 | 原地覆寫 | 改名 | 刪除 |
|---|---|---|---|
| 已載入的 `.pyd`（pydantic_core） | 失敗 | 成功 | 失敗（拒絕存取） |
| 執行中的 venv `python.exe` | 失敗 | 成功 | 失敗（拒絕存取） |
| 已 import 的 `.py` | 成功 | 成功 | 成功 |
| 含已載入 `.pyd` 的資料夾 | — | 成功 | 未測 |

- [推論] 原地 `pip install -U` 或覆蓋安裝不安全：二進位檔鎖住，而 `.py` 可換會造成執行中行程的延遲 import 混到新版。建議版本並排目錄（每版一個資料夾）加固定路徑啟動器／指標檔，下次啟動才切換，舊版於無人使用時清除。client 設定指向固定啟動器路徑，更新不必改設定。啟動器須把 stdin／stdout 原樣交給 server、自身不寫 stdout，並注意 3 秒探測與 30 秒啟動逾時（見 1.2、1.5）；啟動時不要同步下載更新。
- [推論] 多實例（1.6）代表更新器需要跨行程鎖。

### 4.2 行程樹與更新子行程

- Claude Code（Windows）逾時後結束整個行程樹 [[cc-mcp]]；VS Code Local 最後 `killTree` [[vsc-stop]]。
- Python SDK client 把 server 放進只設 `KILL_ON_JOB_CLOSE` 的 Job Object，正常退出後關閉 job 也會砍掉殘留子行程。[原始碼] [[sdk-win]]
- 子行程預設加入父行程的 job；只有 job 允許（`BREAKAWAY_OK` 等）才能脫離。[[ms-job]]
- [推論] **不要假設 server 生出的背景更新器能活過 client 關閉**。更新要可中斷、原子切換，或由獨立於 server 行程樹的元件（如工作排程器）執行。Claude Code 與 VS Code 的 job 旗標：未文件化。

### 4.3 工具清單變更通知

- 舊版協定：server 以 `tools.listChanged` 能力宣告是否會送 `notifications/tools/list_changed`。[[tools-old]]
- 2026-07-28：只送給以 `subscriptions/listen` 訂閱 `toolsListChanged` 的 client；斷線後須重訂，server 不保存訂閱狀態、無重播。server 主動結束時 SHOULD 先回該請求的完成結果。[[subs]]
- `tools/list` 等結果必須帶 `ttlMs`、`cacheScope`；通知會使快取立即失效。[[caching]] SDK 2.3.0 [實測] 預設 `ttlMs: 0`、`private`；Claude Code 曾修正「server 漏帶這些欄位導致看不到工具」。[[cc-log]]
- **SDK 2.3.0 `MCPServer` 陷阱**：
  - [實測]+[原始碼] 舊版握手回報 `tools.listChanged: false`（`run_stdio_async` 與 HTTP manager 用預設 `NotificationOptions`）；新版 `server/discover` 回報 `true`。[[sdk-caps]] [[sdk-mcpserver]]
  - [原始碼] `add_tool`／`remove_tool` 不自動發通知。[[sdk-mcpserver]] 新版用 `ctx.notify_tools_changed()` [[sdk-ctx]]（請求外發布可自備 `SubscriptionBus` 傳入 `MCPServer(subscriptions=…)`）[[sdk-subs]]；舊版連線用 `ctx.session.send_tool_list_changed()` [[sdk-session]]，新版連線上這種裸通知會被丟棄 [[sdk-conn]]。
- Claude Code：收到 `list_changed` 會重抓（互動模式含 prompts／resources；`-p`／SDK 只重抓 tools）；重抓失敗保留舊清單。[[cc-mcp]] 舊版連線若能力為 `false` 是否仍處理：未文件化。
- VS Code Local [原始碼]：收到 `tools/list_changed` 即重抓（未見以能力旗標過濾）[[vsc-server]] [[vsc-rh]]；另有工具快取（指令 **MCP: Reset Cached Tools**）[[vs-cfg]]。
- Copilot：VS Code 要求逐一驗證各 client 的清單更新行為 [[vs-ext]]。Copilot CLI 對本機 server 存工具快照，啟動先用、背景探索後取代（`disableToolCache`）。[[gh-ref]] VS Code 內是否相同：未文件化。

### 4.4 重連行為對更新策略的含意 [推論]

- stdio：**更新完不要自行 exit 逼 client 重啟**。Claude Code 互動 session 不會自動重啟（1.2）。下次 client 啟動 server 時自然用新版，屆時重新 `tools/list`。
- HTTP：重啟會中斷進行中請求（新版無續傳 [[changelog]]）。選閒置時重啟、保持同一 URL／埠、停機遠短於 Claude Code 約 31 秒的快速重試窗（由 1+2+4+8+16 推算），並避免頻繁重啟耗盡其串流重開上限（2.4）。
- 工具改版保持向後相容：client 可能在一段時間內拿舊快取呼叫新 server。
- 跨呼叫狀態用顯式 handle 當工具參數（新版建議作法）[[changelog]]，且持久化到磁碟才撐得過重啟。

### 4.5 執行期切換 stdio／HTTP

- 傳輸由 client 設定決定（`command` 對 `url`，3.2）。[推論]「可切換」實務上＝同一程式支援兩種啟動參數；切換時要改 client 設定、（HTTP）另行啟動 server，再重新連線。server 端沒有協定機制能要求 client 改傳輸（規格未定義）。
- HTTP+SSE（2024-11-05）為 Deprecated，不要實作。[[changelog]]

## 5. 範本建議摘要 [推論]

1. 用 `mcp>=2.3,<3`，沿用 dual-era 預設。
2. 日誌一律 stderr／檔案；`run()` 前後也不得寫 stdout。
3. stdin EOF 後 300 ms 內退出；任何時刻被硬砍都不損壞狀態。
4. 版本並排安裝＋固定啟動器；跨行程更新鎖。
5. HTTP 固定綁 `127.0.0.1`、保留 SDK 的 Host／Origin 防護；考慮加 bearer token（client 以 `headers` 帶入）。
6. 驗收矩陣：Claude Code、VS Code Copilot harness（Local 視需要至 2027-02）× stdio、HTTP × 舊／新協定。

## 6. 未文件化清單（建議實測）

- VS Code Copilot harness：啟動時點、關閉訊號與寬限、崩潰重啟、啟動逾時實際值、stderr 去向、協定版本、HTTP 重連、工具快取。
- VS Code 或 Claude Code 結束／當掉時對 stdio 子行程的保證行為；Agent Host 在視窗關閉後保留 MCP 行程多久（文件只說 session 可在視窗關閉後繼續 [[vs-host]]）。
- 兩個 client 的 Job Object 設定、HTTP 送出的 `Origin`。
- client 代啟 HTTP server。
- Claude Code 同一 session 是否保證單一 server 行程；對舊版 `listChanged: false` 的處理；對 `.mcp.json` 未知欄位的處理。

## 7. 實測方法

Windows 11（build 26200）、Python 3.14.8、`mcp` 2.3.0、pydantic_core 2.50.5、pywin32 312。最小 `MCPServer`（一個含 `print` 的工具）：以管線送 JSON-RPC 測舊／新握手與兩個並行實例；行程存活時對 `.pyd`、venv `python.exe`、`.py` 做覆寫／改名／刪除；關 stdin 量退出時間；起 HTTP 後以不同 `Origin`／`Host` POST `server/discover`，再於同埠起第二實例。限制：單機單次、未含防毒軟體干擾與忙碌中關閉；兩個 client 本身未實測。

## 出處

[changelog]: https://modelcontextprotocol.io/specification/2026-07-28/changelog
[versioning]: https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning
[stdio]: https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio
[http]: https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
[subs]: https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions
[caching]: https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/caching
[transports-old]: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
[tools-old]: https://modelcontextprotocol.io/specification/2025-11-25/server/tools
[pypi]: https://pypi.org/project/mcp/#history
[rel200]: https://github.com/modelcontextprotocol/python-sdk/releases/tag/v2.0.0
[rel220]: https://github.com/modelcontextprotocol/python-sdk/releases/tag/v2.2.0
[sdk-stdio]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/stdio.py#L161-L217
[sdk1-stdio]: https://github.com/modelcontextprotocol/python-sdk/blob/v1.30.0/src/mcp/server/stdio.py
[sdk-client]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/client/stdio.py#L249-L268
[sdk-win]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/os/win32/utilities.py#L197-L285
[sdk-mcpserver]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/mcpserver/server.py
[sdk-mcpserver-sec]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/lowlevel/server.py#L752-L758
[sdk-caps]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/lowlevel/server.py#L567-L618
[sdk-sec]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/transport_security.py#L43-L123
[sdk-mgr]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/streamable_http_manager.py
[sdk-ctx]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/mcpserver/context.py#L136-L138
[sdk-subs]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/subscriptions.py
[sdk-session]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/session.py#L461-L463
[sdk-conn]: https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/connection.py#L160-L182
[cc-mcp]: https://code.claude.com/docs/en/mcp
[cc-env]: https://code.claude.com/docs/en/env-vars
[cc-log]: https://code.claude.com/docs/en/changelog
[cc-sdk]: https://code.claude.com/docs/en/agent-sdk/mcp
[cc-debug]: https://code.claude.com/docs/en/debug-your-config
[cc-sub]: https://code.claude.com/docs/en/sub-agents
[cc-settings]: https://code.claude.com/docs/en/settings
[cc-vscode]: https://code.claude.com/docs/en/vs-code
[vs-add]: https://code.visualstudio.com/docs/agent-customization/mcp-servers
[vs-cfg]: https://code.visualstudio.com/docs/agents/reference/mcp-configuration
[vs-manage]: https://code.visualstudio.com/docs/agents/run/manage-mcp-servers
[vs-harness]: https://code.visualstudio.com/docs/agents/run/agent-harnesses
[vs-host]: https://code.visualstudio.com/docs/agents/concepts/agent-host
[vs-ext]: https://code.visualstudio.com/api/extension-guides/ai/mcp
[vsc-tag]: https://github.com/microsoft/vscode/releases/tag/1.148.0
[vsc-stop]: https://github.com/microsoft/vscode/blob/1.148.0/src/vs/workbench/contrib/mcp/node/mcpStdioStateHandler.ts#L28-L91
[vsc-node]: https://github.com/microsoft/vscode/blob/1.148.0/src/vs/workbench/api/node/extHostMcpNode.ts#L117-L160
[vsc-server]: https://github.com/microsoft/vscode/blob/1.148.0/src/vs/workbench/contrib/mcp/common/mcpServer.ts
[vsc-service]: https://github.com/microsoft/vscode/blob/1.148.0/src/vs/workbench/contrib/mcp/common/mcpService.ts#L190-L202
[vsc-rh]: https://github.com/microsoft/vscode/blob/1.148.0/src/vs/workbench/contrib/mcp/common/mcpServerRequestHandler.ts
[vsc-http]: https://github.com/microsoft/vscode/blob/1.148.0/src/vs/workbench/api/common/extHostMcp.ts
[vsc-proto]: https://github.com/microsoft/vscode/blob/1.148.0/src/vs/platform/mcp/common/modelContextProtocol.ts#L43
[gh-ref]: https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference#mcp-server-configuration
[gh-add]: https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers
[ms-delete]: https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-deletefilew
[ms-job]: https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects
