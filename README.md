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

## 编辑边界

- 主规则在 [SKILL.md](SKILL.md)，易误删内容的正反例在 [示例](references/examples.md)。
- 不使用词表做无差别替换，也不判断文章由谁撰写。
- 纯文本技能，无需额外运行脚本、注册服务或传给第三方润色站。稿件仍按宿主工具自身的数据处理方式处理。

规则为独立编写。设计时参考了 [Humanizer](https://github.com/blader/humanizer)、[Humanizer-zh](https://github.com/op7418/Humanizer-zh)、[Lieflat Less AI Tone](https://github.com/larashero3-dotcom/lieflat-less-ai-tone) 和 [Academic Humanizer](https://github.com/AIScientists-Dev/academic-humanizer) 的公开思路，本仓库不包含这些项目的代码、数据或样例。

按 [MIT License](LICENSE) 发布。
