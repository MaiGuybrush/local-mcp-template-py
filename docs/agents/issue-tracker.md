# Issue tracker: GitHub

- **Repo**: `MaiGuybrush/local-mcp-template-py`，用 `gh` CLI 操作。
- **公開 repo**：issue、comment、branch、程式一律不寫內部主機名稱、IP、API 端點路徑、認證細節。用 placeholder，真實值放不 commit 的本機設定檔。

## Wayfinding operations

- **Map**: label `wayfinder:map` 的單一 issue。
- **Child ticket**: map 的 sub-issue，label `wayfinder:<research|prototype|grilling|task>`。
  建立: `gh api repos/{owner}/{repo}/issues/<map>/sub_issues -F sub_issue_id=<child database id>`
- **Database id**: `gh api repos/{owner}/{repo}/issues/<n> --jq .id`
- **Blocking**: 原生 issue dependencies。
  `gh api repos/{owner}/{repo}/issues/<blocked>/dependencies/blocked_by -F issue_id=<blocker database id>`
- **Frontier**: map 的 sub-issue 中 open、無 assignee、`issue_dependencies_summary.blocked_by == 0` 者，編號小者優先。
  `gh api repos/{owner}/{repo}/issues/<map>/sub_issues`
- **Claim**: `gh issue edit <n> --add-assignee @me`，開工前先做。
- **Resolve**: `gh issue comment <n>` 寫答案，`gh issue close <n>`，再把一行 gist 加連結寫進 map 的 Decisions so far。
