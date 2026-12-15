const { app, BrowserWindow, Menu, ipcMain, shell, dialog } = require("electron");
const crypto = require("node:crypto");
const path = require("node:path");
const fs = require("node:fs");
const net = require("node:net");
const { spawn, execFileSync } = require("node:child_process");

const IS_WIN = process.platform === "win32";
const IS_MAC = process.platform === "darwin";

if (IS_WIN) {
  app.setAppUserModelId("com.local.mathmodelstudio");
}

let mainWindow = null;
let splashWindow = null;
let backendProcess = null;
let backendExited = true;
let backendExitInfo = "";
let backendUrl = "http://127.0.0.1:8000";
let isQuitting = false;

function getVenvPythonPath(venvDir) {
  return IS_WIN
    ? path.join(venvDir, "Scripts", "python.exe")
    : path.join(venvDir, "bin", "python");
}

function getPaths() {
  const isPackaged = app.isPackaged;
  const backendDir = isPackaged
    ? path.join(process.resourcesPath, "backend")
    : path.resolve(__dirname, "..", "backend");
  const frontendDist = isPackaged
    ? path.join(process.resourcesPath, "frontend-dist")
    : path.resolve(__dirname, "..", "frontend", "dist");
  const bundledBinDir = isPackaged
    ? path.join(process.resourcesPath, "bin")
    : path.resolve(__dirname, "bundled-bin");

  // 1. Python 虚拟环境与 uv 缓存放在本机应用运行目录（无空格，且不污染用户的“文稿/文档”）
  const runtimeBase = IS_WIN
    ? process.env.LOCALAPPDATA || app.getPath("appData")
    : app.getPath("appData");
  const runtimeDir = path.join(runtimeBase, "MathModelStudio", "runtime");
  fs.mkdirSync(runtimeDir, { recursive: true });

  // 2. 历史会话数据库与论文/图表优先存在 ~/Documents/MathModelStudio（卸载/重装不丢失）
  let userDataDir = path.join(app.getPath("documents"), "MathModelStudio");
  try {
    fs.mkdirSync(userDataDir, { recursive: true });
    const probe = path.join(userDataDir, ".write_test");
    fs.writeFileSync(probe, "ok");
    fs.unlinkSync(probe);
  } catch {
    userDataDir = path.join(runtimeBase, "MathModelStudio", "data");
    fs.mkdirSync(userDataDir, { recursive: true });
  }

  // 3. 自动平滑迁移旧版本数据库与工作区到新目录
  const newDb = path.join(userDataDir, "mathmodel_studio.db");
  if (!fs.existsSync(newDb)) {
    const legacyCandidates = [
      runtimeDir,
      path.join(app.getPath("userData"), "runtime"),
      path.join(app.getPath("appData"), "MathModel Studio", "runtime"),
    ];
    for (const oldDir of legacyCandidates) {
      if (oldDir === userDataDir) continue;
      const oldDb = path.join(oldDir, "mathmodel_studio.db");
      if (!fs.existsSync(oldDb)) continue;
      try {
        fs.copyFileSync(oldDb, newDb);
        for (const suffix of ["-wal", "-shm"]) {
          if (fs.existsSync(oldDb + suffix)) {
            fs.copyFileSync(oldDb + suffix, newDb + suffix);
          }
        }
        const oldWs = path.join(oldDir, "workspaces");
        const newWs = path.join(userDataDir, "workspaces");
        if (fs.existsSync(oldWs) && !fs.existsSync(newWs)) {
          fs.cpSync(oldWs, newWs, { recursive: true });
        }
        break;
      } catch (err) {
        console.error("[migrate] legacy data migration skipped:", err);
      }
    }
  }

  return { isPackaged, backendDir, frontendDist, bundledBinDir, runtimeDir, userDataDir };
}

function buildRuntimeEnv(bundledBinDir, extra = {}) {
  const home = process.env.HOME || process.env.USERPROFILE || "";
  const extraPaths = IS_WIN
    ? [
        bundledBinDir,
        path.join(home, ".local", "bin"),
        path.join(home, ".cargo", "bin"),
        path.join(process.env.LOCALAPPDATA || "", "Programs", "Python", "Python312"),
        path.join(process.env.LOCALAPPDATA || "", "Programs", "Python", "Python312", "Scripts"),
      ].filter(Boolean)
    : [
        bundledBinDir,
        "/opt/homebrew/bin",
        "/usr/local/bin",
        `${home}/.local/bin`,
        `${home}/miniconda3/bin`,
        `${home}/anaconda3/bin`,
        "/opt/anaconda3/bin",
        `${home}/miniforge3/bin`,
        `${home}/.pyenv/shims`,
      ].filter(Boolean);

  const env = { ...process.env, ...extra };
  let existingPath = "";
  for (const key of Object.keys(env)) {
    if (key.toLowerCase() === "path") {
      if (!existingPath && env[key]) existingPath = env[key];
      delete env[key];
    }
  }
  const mergedPath = [...extraPaths, existingPath].filter(Boolean).join(path.delimiter);
  env[IS_WIN ? "Path" : "PATH"] = mergedPath;
  return env;
}

function updateSplashStatus(msg) {
  if (splashWindow && !splashWindow.isDestroyed()) {
    splashWindow.webContents
      .executeJavaScript(`window.setStatus && window.setStatus(${JSON.stringify(msg)})`)
      .catch(() => {});
  }
}

function setupAppMenu() {
  const template = [
    ...(IS_MAC ? [{ role: "appMenu" }] : []),
    { role: "fileMenu" },
    { role: "editMenu" },
    { role: "viewMenu" },
    { role: "windowMenu" },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function findFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      server.close(() => resolve(addr.port));
    });
    server.on("error", reject);
  });
}

function runCommandAsync(cmd, args, options = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, {
      ...options,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stderrBuf = "";
    child.stdout.on("data", (d) => process.stdout.write(d));
    child.stderr.on("data", (d) => {
      stderrBuf += d.toString();
      process.stderr.write(d);
    });
    child.on("error", reject);
    child.on("close", (code) => {
      if (code === 0) resolve();
      else reject(new Error(`${cmd} exited with code ${code}: ${stderrBuf.slice(-500)}`));
    });
  });
}

function findUvBinary(bundledBinDir) {
  const home = process.env.HOME || process.env.USERPROFILE || "";
  const uvName = IS_WIN ? "uv.exe" : "uv";
  const candidates = IS_WIN
    ? [
        path.join(bundledBinDir, uvName),
        path.join(home, ".local", "bin", uvName),
        path.join(home, ".cargo", "bin", uvName),
        uvName,
      ]
    : [
        path.join(bundledBinDir, uvName),
        "/opt/homebrew/bin/uv",
        "/usr/local/bin/uv",
        `${home}/.local/bin/uv`,
        uvName,
      ];

  for (const uvBin of candidates) {
    try {
      if (uvBin.includes(path.sep) && !fs.existsSync(uvBin)) continue;
      if (!IS_WIN && uvBin.startsWith(bundledBinDir)) {
        try {
          fs.chmodSync(uvBin, 0o755);
        } catch {
          // ignore read-only bundle
        }
      }
      execFileSync(uvBin, ["--version"], { stdio: "ignore", windowsHide: true });
      return uvBin;
    } catch {
      // try next
    }
  }
  return null;
}

function hasXcodeClt() {
  if (!IS_MAC) return true;
  try {
    execFileSync("xcode-select", ["-p"], { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

function findSystemPython() {
  const home = process.env.HOME || process.env.USERPROFILE || "";
  const localAppData = process.env.LOCALAPPDATA || "";
  const candidates = IS_WIN
    ? [
        process.env.MATHMODEL_PYTHON,
        path.join(localAppData, "Programs", "Python", "Python313", "python.exe"),
        path.join(localAppData, "Programs", "Python", "Python312", "python.exe"),
        path.join(localAppData, "Programs", "Python", "Python311", "python.exe"),
        path.join(localAppData, "Programs", "Python", "Python310", "python.exe"),
        path.join(home, "miniconda3", "python.exe"),
        path.join(home, "anaconda3", "python.exe"),
        "C:\\ProgramData\\miniconda3\\python.exe",
        "C:\\ProgramData\\anaconda3\\python.exe",
        "python.exe",
      ].filter(Boolean)
    : [
        process.env.MATHMODEL_PYTHON,
        "/opt/homebrew/bin/python3.13",
        "/opt/homebrew/bin/python3.12",
        "/opt/homebrew/bin/python3.11",
        "/opt/homebrew/bin/python3.10",
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3.13",
        "/usr/local/bin/python3.12",
        "/usr/local/bin/python3.11",
        "/usr/local/bin/python3.10",
        "/usr/local/bin/python3",
        "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3",
        "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3",
        "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3",
        "/Library/Frameworks/Python.framework/Versions/3.10/bin/python3",
        `${home}/miniconda3/bin/python3`,
        `${home}/anaconda3/bin/python3`,
        "/opt/anaconda3/bin/python3",
        `${home}/miniforge3/bin/python3`,
        `${home}/mambaforge/bin/python3`,
        `${home}/.pyenv/shims/python3`,
        ...(hasXcodeClt() ? ["/usr/bin/python3"] : []),
      ].filter(Boolean);

  for (const bin of candidates) {
    try {
      if (bin.includes(path.sep) && !fs.existsSync(bin)) continue;
      const ver = execFileSync(
        bin,
        ["-c", "import sys; print(sys.version_info >= (3, 10))"],
        {
          encoding: "utf-8",
          stdio: ["ignore", "pipe", "ignore"],
          windowsHide: true,
        }
      ).trim();
      if (ver === "True") return bin;
    } catch {
      // try next candidate
    }
  }
  return null;
}

function computeReqHash(reqFile) {
  const content = fs.readFileSync(reqFile);
  return crypto.createHash("sha256").update(content).digest("hex").slice(0, 12);
}

async function ensurePythonVenv(backendDir, bundledBinDir, runtimeDir) {
  const devVenvPython = getVenvPythonPath(path.join(backendDir, ".venv"));
  if (!app.isPackaged && fs.existsSync(devVenvPython)) {
    return devVenvPython;
  }

  const venvDir = path.join(runtimeDir, "venv");
  const venvPython = getVenvPythonPath(venvDir);
  const reqFile = path.join(backendDir, "requirements.txt");
  const reqHash = computeReqHash(reqFile);
  const stampFile = path.join(venvDir, `.installed_${reqHash}`);

  if (fs.existsSync(venvPython) && fs.existsSync(stampFile)) {
    return venvPython;
  }

  const uvPythonDir = path.join(runtimeDir, "uv-python");
  const uvCacheDir = path.join(runtimeDir, "uv-cache");
  const env = buildRuntimeEnv(bundledBinDir, {
    UV_PYTHON_INSTALL_DIR: uvPythonDir,
    UV_CACHE_DIR: uvCacheDir,
  });

  const uvBin = findUvBinary(bundledBinDir);

  if (uvBin) {
    if (!fs.existsSync(venvPython)) {
      updateSplashStatus("首次启动：正在自动配置独立 Python 3.12 环境...");
      try {
        await runCommandAsync(uvBin, ["venv", "--python", "3.12", venvDir], { env });
      } catch (uvVenvErr) {
        const sysPy = findSystemPython();
        if (!sysPy) {
          throw new Error(
            `自动拉取 Python 3.12 失败且本机未找到 Python 3.10+。请检查网络后重试，或先安装 Python 3.12。\n详情：${uvVenvErr.message}`
          );
        }
        updateSplashStatus("已切换使用本机 Python 创建虚拟环境...");
        await runCommandAsync(uvBin, ["venv", "--python", sysPy, venvDir], { env });
      }
    }
    updateSplashStatus("正在同步科学计算与建模依赖（首次约 30~90 秒）...");
    try {
      await runCommandAsync(
        uvBin,
        ["pip", "install", "--python", venvPython, "-r", reqFile],
        { env }
      );
    } catch {
      updateSplashStatus("正在切换国内清华大学镜像源加速安装依赖...");
      await runCommandAsync(
        uvBin,
        [
          "pip",
          "install",
          "--python",
          venvPython,
          "--index-url",
          "https://pypi.tuna.tsinghua.edu.cn/simple",
          "-r",
          reqFile,
        ],
        { env }
      );
    }
    fs.writeFileSync(stampFile, new Date().toISOString());
    return venvPython;
  }

  updateSplashStatus("正在检测本机 Python 3.10+ 运行时...");
  const sysPy = findSystemPython();
  if (!sysPy) {
    throw new Error(
      "未检测到内置 uv 或本机 Python 3.10+。请安装 Python 3.12（https://www.python.org/downloads/）后重试。"
    );
  }

  if (!fs.existsSync(venvPython)) {
    updateSplashStatus("首次启动：正在创建隔离 Python 虚拟环境...");
    await runCommandAsync(sysPy, ["-m", "venv", venvDir], { env });
  }

  updateSplashStatus("正在同步科学计算与建模依赖（首次约 1~2 分钟）...");
  await runCommandAsync(venvPython, ["-m", "pip", "install", "--upgrade", "pip"], { env });
  await runCommandAsync(venvPython, ["-m", "pip", "install", "-r", reqFile], { env });

  fs.writeFileSync(stampFile, new Date().toISOString());
  return venvPython;
}

async function waitForHealth(url, timeoutMs = 45000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (backendExited) {
      throw new Error(`本地后端提前退出：${backendExitInfo || "未知错误"}`);
    }
    try {
      const res = await fetch(`${url}/api/health`);
      if (res.ok) return true;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  return false;
}

async function startBackend() {
  const { backendDir, frontendDist, bundledBinDir, runtimeDir, userDataDir } = getPaths();
  const port = await findFreePort();
  backendUrl = `http://127.0.0.1:${port}`;
  const pythonBin = await ensurePythonVenv(backendDir, bundledBinDir, runtimeDir);

  updateSplashStatus("正在启动本地 FastAPI 建模引擎...");
  const env = buildRuntimeEnv(bundledBinDir, {
    MATHMODEL_DESKTOP: "1",
    MATHMODEL_DATA_DIR: userDataDir,
    MATHMODEL_FRONTEND_DIST: frontendDist,
    PYTHONUTF8: "1",
    PYTHONIOENCODING: "utf-8",
  });

  let stderrTail = "";
  backendExited = false;
  backendExitInfo = "";

  backendProcess = spawn(
    pythonBin,
    [
      "-m",
      "uvicorn",
      "app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(port),
    ],
    {
      cwd: backendDir,
      env,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    }
  );

  backendProcess.stdout.on("data", (d) => process.stdout.write(`[backend] ${d}`));
  backendProcess.stderr.on("data", (d) => {
    const text = d.toString();
    stderrTail = (stderrTail + text).slice(-1200);
    process.stderr.write(`[backend] ${text}`);
  });
  backendProcess.on("exit", (code, signal) => {
    backendExited = true;
    backendExitInfo = `code=${code}, signal=${signal}\n${stderrTail}`;
    backendProcess = null;
  });

  const healthy = await waitForHealth(backendUrl, 45000);
  if (!healthy) {
    throw new Error(`本地 Python 后端未能在 45 秒内启动就绪。\n${stderrTail}`);
  }
}

function stopBackendGracefully() {
  return new Promise((resolve) => {
    if (!backendProcess || backendExited) {
      resolve();
      return;
    }
    const proc = backendProcess;
    const pid = proc.pid;

    if (IS_WIN && pid) {
      // Windows 使用 taskkill /T /F 整棵树终止后端与子 Jupyter 内核进程
      try {
        execFileSync("taskkill", ["/pid", String(pid), "/T", "/F"], {
          stdio: "ignore",
          windowsHide: true,
        });
      } catch {
        try {
          proc.kill();
        } catch {
          // ignore
        }
      }
      resolve();
      return;
    }

    const timer = setTimeout(() => {
      if (!backendExited) {
        try {
          proc.kill("SIGKILL");
        } catch {
          // ignore
        }
      }
      resolve();
    }, 3000);

    proc.once("exit", () => {
      clearTimeout(timer);
      resolve();
    });
    try {
      proc.kill("SIGTERM");
    } catch {
      clearTimeout(timer);
      resolve();
    }
  });
}

function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 440,
    height: 270,
    frame: false,
    resizable: false,
    center: true,
    icon: path.join(__dirname, "assets", IS_WIN ? "icon.ico" : "icon.png"),
    backgroundColor: "#f8fafc",
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
    },
  });
  splashWindow.loadFile(path.join(__dirname, "splash.html"));
}

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1320,
    height: 860,
    minWidth: 1040,
    minHeight: 680,
    title: "MathModel Studio",
    icon: path.join(__dirname, "assets", IS_WIN ? "icon.ico" : "icon.png"),
    autoHideMenuBar: IS_WIN,
    titleBarStyle: IS_MAC ? "hiddenInset" : "default",
    ...(IS_MAC ? { trafficLightPosition: { x: 14, y: 12 } } : {}),
    backgroundColor: "#f8fafc",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  const devUrl = process.env.ELECTRON_DEV_URL;
  const targetUrl = devUrl || backendUrl;

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      if (url.startsWith(backendUrl)) {
        mainWindow.webContents.downloadURL(url);
      } else {
        shell.openExternal(url);
      }
    }
    return { action: "deny" };
  });

  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(targetUrl) && !url.startsWith(backendUrl)) {
      event.preventDefault();
      if (/^https?:\/\//i.test(url)) {
        shell.openExternal(url);
      }
    }
  });

  mainWindow.loadURL(targetUrl);

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

ipcMain.handle("get-backend-url", () => backendUrl);
ipcMain.handle("reveal-in-finder", async (_evt, dirPath) => {
  if (dirPath && fs.existsSync(dirPath)) {
    await shell.openPath(dirPath);
  }
});
ipcMain.handle("open-external", async (_evt, url) => {
  if (typeof url === "string" && /^https?:\/\//i.test(url)) {
    await shell.openExternal(url);
  }
});

app.whenReady().then(async () => {
  setupAppMenu();
  createSplashWindow();
  try {
    await startBackend();
    createMainWindow();
    if (splashWindow) {
      splashWindow.close();
      splashWindow = null;
    }
  } catch (err) {
    if (splashWindow) {
      splashWindow.close();
      splashWindow = null;
    }
    dialog.showErrorBox("MathModel Studio 启动失败", String(err.message || err));
    app.quit();
    return;
  }

  app.on("activate", async () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      if (backendExited) {
        try {
          createSplashWindow();
          await startBackend();
        } catch (err) {
          dialog.showErrorBox("后端重启失败", String(err.message || err));
          return;
        } finally {
          if (splashWindow) {
            splashWindow.close();
            splashWindow = null;
          }
        }
      }
      createMainWindow();
    }
  });
});

app.on("before-quit", (event) => {
  if (isQuitting) return;
  if (backendProcess && !backendExited) {
    event.preventDefault();
    isQuitting = true;
    stopBackendGracefully().finally(() => {
      app.exit(0);
    });
  }
});

app.on("window-all-closed", () => {
  if (!IS_MAC) {
    app.quit();
  }
});
