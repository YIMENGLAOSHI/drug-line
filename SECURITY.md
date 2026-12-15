# 安全策略 / Security Policy

## 报告漏洞

请**不要**在公开 issue 里报告安全漏洞。使用 GitHub 的私有漏洞报告：

1. 打开仓库的 **Security** 标签页 → **Report a vulnerability**（GitHub Private Vulnerability Reporting）；
2. 或在仓库 **Settings → Security → Private vulnerability reporting** 开启后提交。

我们会在 7 天内确认收到，并在 30 天内给出处理结论（修复、缓解或说明不修复的理由）。

## 范围

本仓库是科研工程仓库，范围包括：

- `src/` 下的化学信息学脚本；
- `.github/workflows/` 下的 CI 配置；
- `env/` 下的依赖钉版。

**不在范围内**：上游数据集本身的数据质量问题（请向 TDC / Harvard Dataverse 反馈）、第三方依赖的漏洞（请向对应上游反馈，Dependabot 会提示我们升级）。

## 凭据与令牌

- 本仓库**不包含任何访问令牌**，也不应该在代码、日志、提交信息、issue、PR 中出现任何令牌。
- CI 只使用 GitHub Actions 自带的 `GITHUB_TOKEN`，权限在 workflow 中显式收敛为 `contents: read`。
- `tests/test_no_secrets.py` 会在每次 CI 运行中扫描仓库文件与提交信息，发现令牌形态的字符串即失败。
- 如果你不小心提交了令牌：请立刻撤销该令牌（在对应服务侧），然后联系维护者；不要仅靠 force-push 掩盖。

## 支持的版本

| 版本 | 状态 |
| --- | --- |
| `main` | 支持 |
| 其它分支 / 标签 | 不支持 |
