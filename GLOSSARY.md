# Local MCP Template

Python MCP server 專案模版：CIM 部門開發者用它產生新的 MCP server，這些 server 在使用者的 Windows 電腦上執行並自動更新。

## Language

**模版 (Template)**:
用來產生新 MCP server 專案的來源。
_Avoid_: 範本專案, boilerplate

**Scaffold**:
由模版產生一個新專案的動作。
_Avoid_: 複製專案, fork

**模版升級 (Template Update)**:
開發者把模版後來的改版合併進既有產出專案的動作。只改原始碼，使用者的電腦要等下次發布。
_Avoid_: 同步, 更新（指使用者電腦上的更新）

**產出專案 (Generated Project)**:
Scaffold 出來、由開發者接手開發的單一 MCP server 專案。
_Avoid_: 子專案, instance

**開發者 (Developer)**:
開發產出專案的 CIM 部門同仁。

**使用者 (End User)**:
在自己的電腦上執行產出專案的人。

**MCP client**:
連接 MCP server 並呼叫其工具的程式，例如 Codex、Claude Code。

**stdio 模式**:
由 MCP client 啟動 server 行程，經 pipeline 通訊。
_Avoid_: pipeline 模式

**HTTP 模式**:
Server 以 MCP Streamable HTTP 協定在本機提供連線。
_Avoid_: TCP/IP 模式, SSE 模式

**發布 (Release)**:
開發者把產出專案的新版本交給更新來源，供使用者的電腦取得。
_Avoid_: 部署, 上版

**上架**:
開發者在更新來源上把某個版本標記為可供使用者電腦取得。是發布中的一步，只上傳而未上架的版本不算可取得。
_Avoid_: 發布（指整個交付流程）, 上線

**撤回 (Withdraw)**:
開發者讓某個已發布版本不再提供給尚未安裝它的電腦。已安裝的電腦不受影響。
_Avoid_: 下架, 降版, 回滾

**模版驗收 (Template Acceptance)**:
模版維護者確認模版與核心套件可用的檢驗，以 scaffold 出的範例專案為受測樣本。不是開發者對自己產出專案做的檢驗。
_Avoid_: 產出專案驗收

**預設設定 (Default Settings)**:
開發者隨某個版本交付的設定值，換版時整份替換。
_Avoid_: config template, 範本設定

**使用者覆寫值 (User Override)**:
使用者電腦上蓋過預設設定的個別值，更新不改動它。
_Avoid_: 使用者設定檔（指整份設定）, 自訂設定

**核心套件 (Core Package)**:
產出專案共同相依的套件，提供啟動器、server 進入點、本機段更新行為與更新來源介面。
_Avoid_: runtime（指隨版本交付的 Python）, 框架, SDK

**啟動器 (Launcher)**:
使用者電腦上位置固定、負責挑選版本並執行 server 的程式。
_Avoid_: 守護程式, 更新器, updater

**更新來源 (Update Source)**:
告知有哪些版本並提供更新包的服務。不含使用者電腦上的套用與回滾。
_Avoid_: 更新伺服器, 更新機制

**AppManager**:
現有的應用版本管理服務，目前使用的更新來源。

**MCP Manager**:
後端日後建置、介面相容於 AppManager 的更新來源。

**版本包 (Version Package)**:
單一版本的完整 zip，含程式、Python、相依套件與預設設定。發布時上傳到更新來源，使用者的電腦自動更新時整包下載。
_Avoid_: 更新包, 安裝包（指首次安裝或重裝用的 zip）

**安裝包 (Installer Package)**:
開發者發布時組好、放在共用位置的 zip，含安裝入口與一個完整版本，供使用者首次安裝或重裝。
_Avoid_: 版本包（指自動更新下載的 zip）, installer
