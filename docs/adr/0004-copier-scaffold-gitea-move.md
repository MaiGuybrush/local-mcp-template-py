# 用 copier 做 scaffold 與模版升級，正本日後搬到內部 Gitea

模版改版後，既有產出專案要能把改動合併回來，且這件事事後很難補：沒有記下來源版本的專案無從做三方合併。決定用 copier，模版與核心套件放同一 repo（根目錄 `copier.yml`、模版檔在 `template/`、模版 tag `v<版本>`、核心套件 tag `core-v<版本>`），開發者主動執行 `copier update`。否決 cookiecutter 與自寫腳本：只能產生一次，或要自己實作合併。否決 Gitea 的 Template Repository：只複製檔案，沒有升級。

本 repo 現在公開於 GitHub，之後整個搬到公司內部 Gitea，GitHub 停用。否決 GitHub 正本加 Gitea 鏡像（核心套件相依位址得開放覆寫）與兩邊各自維護。

## Consequences

- 開發者電腦需要 git 與 uv。
- 產出專案記住來源模版位址，搬家前產生的專案指向 GitHub；第一個正式產出專案要在搬家後才 scaffold。
- 核心套件 repo 位址只定義在 `copier.yml` 一個不詢問開發者的變數，搬家時改一次；搬家前用本 repo 的公開 URL。
- 公開期間任何檔案都不寫 Gitea 主機名稱。
