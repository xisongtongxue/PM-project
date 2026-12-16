# AiSoft L3

把需求和 Bug 交给编码 Agent，按项目约定完成澄清、实现、测试、修复、构建和交接。GitHub Issue 记录目标与验收条件，PR 关联代码、实测结果和评审意见。生产发布由用户掌管。

## 一句话开始

在 Codex 中打开项目目录，输入

> 使用 AiSoft L3 接管当前项目。

向导会检查现状，按需初始化、接入或升级。已经接入时直接沿用。只说接管会返回检查结果，附上需求即可开始讨论。例如「使用 AiSoft L3 接管当前项目，帮我评审首版方案」。

- **有向导**　直接在空目录或已有项目使用。若未自动识别，输入「用 $aisoft-l3-workpack 接管当前项目」。
- **新电脑没有向导**　新项目可[使用模板创建仓库](https://github.com/ahairsoft/aisoft-l3/generate)，克隆后打开。已有项目可让 Codex「从 https://github.com/ahairsoft/aisoft-l3 安装 .agents/skills/aisoft-l3-workpack 到本机，再用它接管当前项目」。
- **日常开发**　直接提出需求、描述故障或指定 Issue。按[交付流程](docs/l3/README.md)执行，已有项目不需要重复初始化。

## 什么时候开始开发

新项目和重大功能按「需求 → 设计方向 → 原型 → 明确开工」确认，无界面时略过设计阶段。普通界面迭代可在看过原型后一起确认方案和开工。只认可界面、未回复或要求调整时，Agent 应停在当前评审阶段。明确小缺陷可按项目约定直修。详见[评审与开工](.agents/skills/aisoft-l3-workpack/references/review.md)。

版本检查只提示差异。已接入的项目可说「使用 AiSoft L3 接管当前项目，升级到最新规则」。共享模板更新不会自动覆盖各仓库。

## 集中升级

维护者可使用[集中升级工具](maintenance/README.md)先预演、再试点和分批升级。真实项目清单、评审内容、日志、测试数据和备份一律留在各自项目或受控的本机目录。公开模板只保留通用流程、工具和合成样例，公开提交、Issue 与 PR 也遵循相同边界。

<details>
<summary>手动配置与检查</summary>

## 从模板开始

1. 在 GitHub 点击 **Use this template → Create a new repository**，选择所有者、名称和可见性。克隆新仓库。在仓库根目录通过向导或 `python -B -m tooling.branch_policy --apply` 开启并核实 [合并后自动删除源分支](CONTRIBUTING.md#分支设置)。
2. 将本页标题和简介改成新项目的名称与用途。在 [开发与验证](docs/DEVELOPMENT.md) 填写环境、命令和验收方法，在 [当前状态](docs/status.md) 写下基线。按团队实际成员填写审核职责。
3. 在新仓库根目录运行 `git config --local commit.template .gitmessage`。每次重新克隆后执行一次。使用 `git commit -m` 或网页提交时，按 [提交规范](CONTRIBUTING.md) 自行填写。
4. 在 **Issues → New issue → 开发任务** 填写目标、范围和可验证的验收条件。给执行者 Issue 链接，或在 AI 聊天中下达“执行 Issue #42，按 AGENTS.md 开发并提交 PR”。这里的 42 替换为实际编号。
5. 按 [协作流程](CONTRIBUTING.md) 完成交付。在新的 AI 会话中提供同一 Issue 链接和已有 PR，即可从最近的记录接续。
6. 每次同步代码后运行 `python tooling/check_template_updates.py`。它读取 `.template-source.json`，检查模板规则版本，并只提示需要审阅的更新。规则更新需要在本项目内通过 Issue 和 PR 按需移植，不会自动覆盖项目内容。
7. 小型、局部、低风险的需求或修复可以按项目规则直接提交 `main`。大型需求、特性、高风险缺陷和跨模块改动使用 Issue、分支和 PR，具体分流条件见 [开发协作](CONTRIBUTING.md)。
8. 无论是否创建开发分支，每个 commit 都应写清具体变化、原因、实现逻辑、影响、验证和 Issue 关联。小型修改可以缩短流程，不省略提交上下文。
9. PR 合并后确认主线已包含变更，保存任务证据，再删除远端开发分支并清理本地 worktree。仍需后续工作的分支保留到任务完成。

仓库自检命令为 `python tooling/check_repo.py`，模板规则检查命令为 `python tooling/check_template_updates.py`，两者需要 Git 和 Python 3.9+。项目自身可使用任意工具链。协作流程的改进也通过本仓库的 Issue 和 PR 维护。已从模板创建的项目按需选择并移植后续改进。

</details>
