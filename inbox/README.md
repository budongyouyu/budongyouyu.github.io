# 网站发布接口（inbox）

外部工作流（市场量化、arXiv 导读）把**发布包**放到这里，网站不关心工作流代码，只认目录结构。

## 放什么

```text
inbox/
  <workflow>-<runId>/
    manifest.json
    post.md
    assets/
```

`manifest.json` 必须符合契约 [`plugins/contract/publication.schema.json`](G:/Project/plugins/contract/publication.schema.json)。

## 怎么发布

```powershell
cd G:\Project\personal-site

# 校验 + 复制到 content/static + 构建
node scripts/publish.mjs --inbox --build

# 再推送到 Git 触发云端构建
node scripts/publish.mjs --inbox --build --push
```

发布成功后，bundle 会被移动到 `inbox/_published/`，避免重复发布。

## 或者直接指定 bundle

```powershell
node scripts/publish.mjs --bundle G:\DeepSeekWorkSpace\plugins\workflows\market-quant\outbox\20261212_142408 --build
```

工作流也可以在自己的 `run.mjs` 里调用这个命令；网站只暴露 `publish.mjs` 和 inbox 两个接口。
