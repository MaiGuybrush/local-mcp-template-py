# Local MCP Template

Python MCP server 專案模版。名詞見 [GLOSSARY](GLOSSARY.md)，決策理由見 [docs/adr](docs/adr)。

## Scaffold

需要 git 與 [uv](https://docs.astral.sh/uv/)。在 PowerShell 執行，最後一個參數是新專案目錄：

```powershell
uvx copier copy -d owner=$env:USERNAME https://github.com/MaiGuybrush/local-mcp-template-py.git my-tools
```

完成訊息會列出後續步驟。`git init` 與首次 commit 不可省略，否則之後無法模版升級。

「內部套件 git 位址」填 `<git URL>@<版本 tag>`；留空的產出專案不能自動更新，也沒有上傳指令。常用值可寫在 copier 使用者層設定 `%LOCALAPPDATA%\copier\settings.yml`：

```yaml
defaults:
  internal_package_url: https://<內部 git 主機>/<repo>.git@<版本 tag>
```

## 模版升級

在已 commit 乾淨的產出專案目錄執行，之後解掉衝突、跑 `uv sync` 與 `uv run pytest`、commit：

```powershell
uvx copier update --defaults
```

## 產出專案如何相依核心套件

`pyproject.toml` 以 git 位址、tag `core-v<版本>`、子目錄 `local-mcp-core` 相依本 repo。位址與 tag 只寫在 `copier.yml` 的 `core_repo_url`、`core_tag`（不詢問開發者），模版升級時跟著新版走。

**該 tag 尚未發布時**（`uv sync` 會找不到）：clone 本 repo、在 clone 打上 tag，scaffold 時加 `-d core_repo_url=file:///C:/<clone 路徑>`。這種覆寫不會記錄下來，只供試用，不要拿來開發正式專案。自動測試不需要任何已發布的 tag：它用工作目錄組一個暫存 git repo，打上 tag，並把暫存 `copier.yml` 的 `core_repo_url` 指過去。

## 維護模版

測試（需要能下載相依套件）：

```powershell
uv run --no-project --python 3.12 --with "copier>=9.19" --with pytest pytest tests
uv run --directory local-mcp-core pytest
```

發版：

- 核心套件每次發版前**必須**跑完整更新循環測試並通過：`uv run --directory local-mcp-core pytest tests/blackbox/test_update.py`。
- 核心套件每次發版，在 [local-mcp-core/CHANGELOG.md](local-mcp-core/CHANGELOG.md) 加一節。
- 核心套件每次發版，同一次模版發版要更新 `copier.yml` 的 `core_tag`，並在 [CHANGELOG.md](CHANGELOG.md) 加一節。
- 核心套件的 embeddable Python 版本表在 `build.py` 的 `PYTHONS`，依產出專案的 `requires-python` 選用。
- 模版 tag `v<版本>` 用 annotated tag（`git tag -a`），核心套件 tag `core-v<版本>` 用 lightweight tag。兩者落在同一 commit 時，反過來做會讓產出專案把 `core-v*` 記成模版版本。
- `example/` 與 `template/` 有同一批產出專案檔案，改一邊要同步另一邊。例外：`upload_dist.sh`（範例專案沒有內部套件）與產出專案文件（`README.md`、`docs/`）只在 `template/`。
- 產出專案文件寫的指令、路徑與設定名取自核心套件與 `upload_dist.sh`，改那些行為時一起改文件。
- `local-mcp-core/tests/blackbox/launcher_0_1_0.py` 是舊啟動器樣本。`core-v0.1.0` 發版前啟動器若有改動要重新複製；發版後不再修改。
