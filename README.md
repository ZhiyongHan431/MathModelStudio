# MathModel Studio

本地优先的数学建模多 Agent 桌面软件（支持 **Windows 64 位** 与 **macOS Apple Silicon / Intel**）——**零积分、零登录、零 Redis，直连任意大模型厂商 API Key 即可使用**。

---

## 一、一键下载安装（零环境准备）

直接前往本仓库右侧 **Releases** 页面下载对应系统安装包，**无需提前安装 Python、Homebrew 或 Typst**（安装包已内置 `uv` 自动配置隔离 Python 3.12 环境与 `Typst` 秒级 PDF 编译引擎）：

### Windows 64 位
1. 下载 `MathModelStudio-*-Setup-x64.exe` 并双击按向导安装（支持自选安装目录，自动创建桌面与开始菜单快捷方式）。
2. 因个人学习版未使用商业代码签名证书，首次运行若弹出 Windows SmartScreen 提示，点击 **「更多信息」→「仍要运行」** 即可。
3. 启动后点击左下角 **「配置大模型 API Key」**，选择厂商（如阿里百炼 / DeepSeek / OpenAI / Claude / 本地 Ollama 等），填入自己的 API Key 测试保存即可开始建模。

### macOS（Apple Silicon M 系列 / Intel）
1. Apple Silicon (M1 / M2 / M3 / M4) 下载 `MathModelStudio-*-arm64.dmg`；Intel Mac 下载 `MathModelStudio-*-x64.dmg`。
2. 双击 `.dmg` 将 `MathModel Studio.app` 拖入「应用程序」。
3. 若首次双击被 macOS 拦截，打开「终端」运行一行命令放行即可：
   ```bash
   xattr -cr "/Applications/MathModel Studio.app"
   ```

---

## 二、卸载更新不丢历史 & 一键备份迁移

- **永久数据目录**：历史任务、对话修改记录、论文产物与配置默认存放在系统「文档」目录中：
  - **Windows**：`C:\Users\<用户名>\Documents\MathModelStudio`
  - **macOS**：`~/Documents/MathModelStudio`
- **卸载重装无损继承**：卸载旧版本后再安装新版本，不会清除「文档」中的数据目录，启动新版后原有历史会话全部自动恢复。
- **整库 ZIP 备份与迁移**：点击左侧边栏 **「数据备份与迁移」**，可一键导出完整备份 ZIP 或导入还原（支持更换电脑或 macOS ↔ Windows 跨系统迁移）。

---

## 三、核心功能一览

- **直连 11 家主流大模型与本地模型**：内置阿里百炼（支持 `deepseek-v4-pro` / `qwen-plus` 等）、DeepSeek、OpenAI、Anthropic Claude、智谱 GLM、Kimi、硅基流动、Gemini、OpenRouter、本地离线 Ollama 及任意 OpenAI 兼容 API。
- **极简 / 进阶双模式**：支持 1 个 API Key 通用全流程，也支持按拆题、建模、编程、写作四个角色自由混搭模型。
- **6 阶段全自动数学建模流水线**：
  1. 自动数据探查（`.csv`/`.xlsx`/`.txt`/`.json`）与题意拆解
  2. 数学建模方案推导（可选 **人机确认 HIL 暂停**，审阅/修改方案后再执行代码）
  3. 持久化本地 Jupyter 内核运行 Python，内置完整中西文字体与 Seaborn 字体保护，报错自动修复，输出高清图表与 `notebook.ipynb`
  4. 学术论文并发撰写（严格依据真实运行结果与真实图片路径）
  5. 多格式导出：`paper.docx`（内嵌高清图）、`paper.md`、`paper.typ` + `paper.pdf`、`paper.tex`、ZIP 一键打包
  6. 自动成稿质量验收（检查失效图片引用、未替换占位符、字数与产出完整性）
- **成稿后多轮对话修改 & 一键撤销**：论文生成后可在底部持续下达修改指令（如补充灵敏度分析、重绘图表、润色摘要与结论），支持按需重跑代码、自动重新编译 Word / PDF / LaTeX，并保留历史版本快照随时一键撤销。
- **100% 本地隐私**：所有 API Key、数据文件与论文产物全部保存在你自己的电脑本地，不经过任何第三方中转服务器。
