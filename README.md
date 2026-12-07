# 去 AI 味

一个面向中文技术文档、手册和文章的开源 Agent Skill。它把重复铺垫、写稿过程和防御性说明从正文里拿掉，保留技术条件、证据强度和原有文体。

## 安装

在 Windows PowerShell 中将本仓库克隆到 Codex 的技能目录：

```powershell
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
New-Item -ItemType Directory -Force (Join-Path $codexHome 'skills') | Out-Null
git clone https://github.com/isWANGBIAO/zh-plainwriting.git (Join-Path $codexHome 'skills/zh-plainwriting')
```

打开新的 Codex 聊天后输入：

> 用 $zh-plainwriting 审阅这份稿件，标出多余的副标题、重复免责和模板句。先不要修改文件。

直接润色时，把操作要求改成“在原文件中清理这些表达，保留公式、数字和引用”。其他支持 Agent Skills 的工具可以按各自的安装方式加载这个目录。

## 只读工具

从仓库根目录运行。需要 Python 3.10 或以上，不需要安装第三方包。

```powershell
python scripts/plainwriting.py scan draft.tex
python scripts/plainwriting.py scan chapters --json
python scripts/plainwriting.py verify before.tex after.tex --json
```

- `scan` 接受 UTF-8 的 `.tex`、`.md`、`.txt` 文件或目录。输出文件、行、列和规则名。扫描跳过已识别的公式、代码、TeX 注释和 Markdown 引用正文；带「说明」等标签的引用块仍可提示人工复核。目录扫描跳过隐藏目录、构建产物目录和符号链接。
- `verify` 比较同格式的两个文件。报告常见数学环境和行内公式、TeX 引用命令、Markdown 链接目标和引用键、代码块、可见阿拉伯数字及部分常见单位的增加、删除或替换，附原稿和改后行号。
- 两个命令不写入文件或上传文本。默认输出可读报告，`--json` 输出结构化结果。退出码 `0` 表示扫描完成或未发现受保护内容变动，`1` 表示校验发现变动，`2` 表示未能完成检查。

扫描结果是审阅候选，不是改写指令或 AI 评分。校验是轻量词法检查，不展开自定义宏、不解析外部文件，也不能发现数字与对象在自然语言里的错误对应。校验通过后，仍需复核技术含义和文献归因；TeX 按项目要求编译。

跑测试：`python -B -m unittest discover -s tests -v`。

## 编辑边界

- 主规则在 [SKILL.md](SKILL.md)，易误删内容的正反例在 [示例](references/examples.md)。
- 不使用词表做无差别替换，也不判断文章由谁撰写。
- 普通润色可以只用规则和示例，不必运行脚本、注册服务或传给第三方润色站。稿件仍按宿主工具自身的数据处理方式处理。

规则为独立编写。设计时参考了 [Humanizer](https://github.com/blader/humanizer)、[Humanizer-zh](https://github.com/op7418/Humanizer-zh)、[Lieflat Less AI Tone](https://github.com/larashero3-dotcom/lieflat-less-ai-tone) 和 [Academic Humanizer](https://github.com/AIScientists-Dev/academic-humanizer) 的公开思路，本仓库不包含这些项目的代码、数据或样例。

按 [MIT License](LICENSE) 发布。
