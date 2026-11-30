# Local MCP Template

Python MCP server 專案模版：CIM 部門開發者用它產生新的 MCP server，這些 server 在使用者的 Windows 電腦上執行並自動更新。

## Language

**模版 (Template)**:
用來產生新 MCP server 專案的來源。
_Avoid_: 範本專案, boilerplate

**Scaffold**:
由模版產生一個新專案的動作。
_Avoid_: 複製專案, fork

**產出專案 (Generated Project)**:
Scaffold 出來、由開發者接手開發的單一 MCP server 專案。
_Avoid_: 子專案, instance

**開發者 (Developer)**:
開發產出專案的 CIM 部門同仁。

**使用者 (End User)**:
在自己的電腦上執行產出專案的人。

**MCP client**:
連接 MCP server 並呼叫其工具的程式，例如 VS Code、Claude Code。

**stdio 模式**:
由 MCP client 啟動 server 行程，經 pipeline 通訊。
_Avoid_: pipeline 模式

**HTTP 模式**:
Server 以 MCP Streamable HTTP 協定在本機提供連線。
_Avoid_: TCP/IP 模式, SSE 模式

**發布 (Release)**:
開發者把產出專案的新版本交給更新來源，供使用者的電腦取得。
_Avoid_: 部署, 上版
