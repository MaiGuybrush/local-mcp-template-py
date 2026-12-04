# 以官方 embeddable Python 交付，不用 PyInstaller

使用者電腦的防毒軟體常誤判或隔離程式（可申請例外），且使用者沒有 Python、沒有管理員權限。決定以官方 Windows embeddable Python 加預裝相依套件組成全量更新包，用該包內已簽章的 `python.exe` 執行，模版不產生自製 `.exe`。否決 PyInstaller onedir / onefile：每次發版都產生新的未簽章執行檔，onefile 另有啟動解壓與暫存目錄殘留問題。

## Consequences

- 原始碼在使用者電腦上看得到。
- embeddable 版預設不執行 `import site`，依賴 `.pth` 的套件要另外處理。pywin32 已實測可載入（#28，Python 3.12.10）：核心套件用 `site.addsitedir` 處理版本包的 `site-packages`，它的 `.pth` 才會生效；不需要跑 postinstall。
- 尚未驗證：第三方套件的原生檔未必有簽章；公司沒有 code signing 憑證、防毒例外只能按檔案雜湊開時，自動更新可能失效。
