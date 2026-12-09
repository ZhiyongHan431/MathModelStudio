# MathModel Studio

本地优先的数学建模多 Agent macOS 桌面软件——**零积分、零登录、零 Redis，直连任意大模型厂商 API Key 即可使用**。

---

## 一、Mac 一键安装与使用（两种最简方式）

### 方式 1：下载压缩包后双击一键安装到 Mac「应用程序」（最直接）

1. 将 `MathModelStudio-Mac-Installer.zip` 下载到你的 Mac 并双击解压。
2. 打开解压后的 `MathModelStudio` 文件夹，**双击 `双击一键安装到Mac.command`**。
   - *(若 macOS 提示"无法打开，因为来自身份不明的开发者"，请**右键点击该文件 → 打开 → 仍要打开**即可。)*
3. 脚本会自动检测你的 Mac 芯片（M 系列 / Intel）、自动构建原生应用并安装到 **`/Applications/MathModel Studio.app`**，随后自动启动软件！
4. 打开软件后，点击左下角 **「配置大模型 API Key」**，选择厂商（如阿里百炼 / DeepSeek / OpenAI / Claude / 本地 Ollama），粘贴你自己的 API Key 点击「测试连接 → 保存」，即可开始全自动数学建模。

> **极速体验备选**：如果你不想安装 Node.js/Electron，也可以直接**双击 `双击直接启动（免打包快速版）.command`**，会自动初始化隔离 Python 环境并在浏览器中秒开完整工作台。

### 方式 2：推到 GitHub 自动云端生成 `.dmg` 安装包（无需本地编译）

1. 将 `MathModelStudio` 文件夹推送到你自己的 GitHub 仓库（公开或私有均可）。
2. 在 GitHub 仓库页面点击 **Actions → Build macOS DMG → Run workflow**（或推送 `v0.1.0` 标签自动发布 Release）。
3. 约 3 分钟后即可直接下载 **`MathModel Studio-0.1.0-arm64.dmg`**（Apple Silicon M 芯片）或 **`x64.dmg`**（Intel 芯片），像常规 Mac 软件一样双击拖进「应用程序」即可！

---

## 二、推荐在 Mac 上顺手安装 Typst（启用秒级 PDF 编译）

打开 Mac 终端运行一行命令即可启用自动生成高质量 `paper.pdf`（不装也能正常产出 Word `.docx`、Markdown `.md`、Typst `.typ` 和 LaTeX `.tex`）：

```bash
brew install typst
```

---

## 三、核心功能一览

- **直连 11 家主流大模型与本地模型**：内置阿里百炼（默认推荐 `deepseek-v4-pro` / `qwen-plus`）、DeepSeek、OpenAI、Anthropic Claude、智谱 GLM、Kimi、硅基流动、Gemini、OpenRouter、本地离线 Ollama 及任意自定义兼容 API。
- **极简 / 进阶双模式**：支持 1 个 API Key 通用全流程，也支持按拆题、建模、编程、写作四个角色自由混搭模型。
- **6 阶段全自动数学建模流水线**：
  1. 自动数据探查（`.csv`/`.xlsx`/`.txt`/`.json`）与题意拆解
  2. 数学建模方案推导（可选 **人机确认 HIL 暂停**，审阅/修改方案后再执行代码）
  3. 持久化本地 Jupyter 内核运行 Python，内置完整中西文字体与 Seaborn 字体保护，报错自动修复，输出高清图表与 `notebook.ipynb`
  4. 两批并发学术论文撰写（严格依据真实运行结果与真实图片路径）
  5. 多格式导出：`paper.docx`（内嵌高清图）、`paper.md`、`paper.typ`（+ `paper.pdf`）、`paper.tex`、ZIP 一键打包
  6. 自动成稿质量验收（检查失效图片引用、未替换占位符、字数与产出完整性）
- **隐私与数据存储**：所有 API Key、历史任务与产物文件全部保存在你 Mac 本机的 `~/Library/Application Support/MathModelStudio/`，不经过任何第三方中转服务器。
