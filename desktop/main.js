const { app, BrowserWindow, Menu, ipcMain, shell, dialog } = require("electron");
const path = require("node:path");
const fs = require("node:fs");
const net = require("node:net");
const { spawn, execFileSync } = require("node:child_process");

let mainWindow = null;
let splashWindow = null;
let backendProcess = null;
let backendUrl = "http://127.0.0.1:8000";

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
  const appDataDir = path.join(app.getPath("userData"), "runtime");
  fs.mkdirSync(appDataDir, { recursive: true });
  return { isPackaged, backendDir, frontendDist, bundledBinDir, appDataDir };
}

function buildRuntimeEnv(bundledBinDir, extra = {}) {
  const home = process.env.HOME || "";
  const extraPaths = [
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
  return {
    ...process.env,
    PATH: `${extraPaths.join(":")}:${process.env.PATH || ""}`,
    ...extra,
  };
}

function updateSplashStatus(msg) {
  if (splashWindow && !splashWindow.isDestroyed()) {
    splashWindow.webContents
      .executeJavaScript(`window.setStatus && window.setStatus(${JSON.stringify(msg)})`)
      .catch(() => {});
  }
}

function setupMacMenu() {
  const template = [
    ...(process.platform === "darwin" ? [{ role: "appMenu" }] : []),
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
  const home = process.env.HOME || "";
  const candidates = [
    path.join(bundledBinDir, "uv"),
    "/opt/homebrew/bin/uv",
    "/usr/local/bin/uv",
    `${home}/.local/bin/uv`,
    "uv",
  ];
  for (const uvBin of candidates) {
    try {
      if (uvBin.includes(path.sep) && !fs.existsSync(uvBin)) continue;
      execFileSync(uvBin, ["--version"], { stdio: "ignore" });
      return uvBin;
    } catch {
      // try next
    }
  }
  return null;
}

function findSystemPython() {
  const home = process.env.HOME || "";
  const candidates = [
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
    "/usr/bin/python3",
    "python3",
  ].filter(Boolean);

  for (const bin of candidates) {
    try {
      if (bin.includes(path.sep) && !fs.existsSync(bin)) continue;
      const ver = execFileSync(bin, ["-c", "import sys; print(sys.version_info >= (3, 10))"], {
        encoding: "utf-8",
        stdio: ["ignore", "pipe", "ignore"],
      }).trim();
      if (ver === "True") return bin;
    } catch {
      // try next candidate
    }
  }
  return null;
}

async function ensurePythonVenv(backendDir, bundledBinDir, appDataDir) {
  const devVenvPython = path.join(backendDir, ".venv", "bin", "python");
  if (!app.isPackaged && fs.existsSync(devVenvPython)) {
    return devVenvPython;
  }

  const venvDir = path.join(appDataDir, "venv");
  const venvPython = path.join(venvDir, "bin", "python");
  const reqFile = path.join(backendDir, "requirements.txt");
  const stampFile = path.join(venvDir, ".installed_v3");

  if (fs.existsSync(venvPython) && fs.existsSync(stampFile)) {
    return venvPython;
  }

  const uvPythonDir = path.join(appDataDir, "uv-python");
  const uvCacheDir = path.join(appDataDir, "uv-cache");
  const env = buildRuntimeEnv(bundledBinDir, {
    UV_PYTHON_INSTALL_DIR: uvPythonDir,
    UV_CACHE_DIR: uvCacheDir,
  });

  const uvBin = findUvBinary(bundledBinDir);

  if (uvBin) {
    // 优先使用内置 uv：即使本机完全没有 Python / Homebrew，也会自动下载独立 Python 3.12
    if (!fs.existsSync(venvPython)) {
      updateSplashStatus("首次启动：正在自动配置独立 Python 3.12 环境（无需手动安装）...");
      await runCommandAsync(uvBin, ["venv", "--python", "3.12", venvDir], { env });
    }
    updateSplashStatus("首次启动：正在安装科学计算与建模依赖（约 30~90 秒，仅需一次）...");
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

  // 回退路径：探测本机已有的 Python 3.10+
  updateSplashStatus("正在检测本机 Python 3.10+ 运行时...");
  const sysPy = findSystemPython();
  if (!sysPy) {
    throw new Error(
      "未检测到内置 uv 或本机 Python 3.10+。请下载最新的 GitHub Release 安装包，或安装 Python 3.12 后重试。"
    );
  }

  if (!fs.existsSync(venvPython)) {
    updateSplashStatus("首次启动：正在创建隔离 Python 虚拟环境...");
    await runCommandAsync(sysPy, ["-m", "venv", venvDir], { env });
  }

  updateSplashStatus("首次启动：正在安装科学计算与建模依赖（约 1~2 分钟，仅需一次）...");
  await runCommandAsync(venvPython, ["-m", "pip", "install", "--upgrade", "pip"], { env });
  await runCommandAsync(venvPython, ["-m", "pip", "install", "-r", reqFile], { env });

  fs.writeFileSync(stampFile, new Date().toISOString());
  return venvPython;
}

async function waitForHealth(url, timeoutMs = 40000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${url}/api/health`);
      if (res.ok) return true;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  return false;
}

async function startBackend() {
  const { backendDir, frontendDist, bundledBinDir, appDataDir } = getPaths();
  const port = await findFreePort();
  backendUrl = `http://127.0.0.1:${port}`;
  const pythonBin = await ensurePythonVenv(backendDir, bundledBinDir, appDataDir);

  updateSplashStatus("正在启动本地 FastAPI 建模引擎...");
  const env = buildRuntimeEnv(bundledBinDir, {
    MATHMODEL_DESKTOP: "1",
    MATHMODEL_DATA_DIR: appDataDir,
    MATHMODEL_FRONTEND_DIST: frontendDist,
    PYTHONUTF8: "1",
  });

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
      stdio: ["ignore", "pipe", "pipe"],
    }
  );

  backendProcess.stdout.on("data", (d) => process.stdout.write(`[backend] ${d}`));
  backendProcess.stderr.on("data", (d) => process.stderr.write(`[backend] ${d}`));

  const healthy = await waitForHealth(backendUrl, 40000);
  if (!healthy) {
    throw new Error("本地 Python 后端未能在 40 秒内启动就绪，请重试或检查网络。");
  }
}

function stopBackend() {
  if (backendProcess && !backendProcess.killed) {
    backendProcess.kill("SIGTERM");
    setTimeout(() => {
      if (backendProcess && !backendProcess.killed) {
        backendProcess.kill("SIGKILL");
      }
    }, 3000);
  }
}

function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 440,
    height: 270,
    frame: false,
    resizable: false,
    center: true,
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
    icon: path.join(__dirname, "assets", "icon.png"),
    titleBarStyle: process.platform === "darwin" ? "hiddenInset" : "default",
    trafficLightPosition: { x: 14, y: 12 },
    backgroundColor: "#f8fafc",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  const devUrl = process.env.ELECTRON_DEV_URL;
  mainWindow.loadURL(devUrl || backendUrl);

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
  if (url) await shell.openExternal(url);
});

app.whenReady().then(async () => {
  setupMacMenu();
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
  }

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
    }
  });
});

app.on("before-quit", () => {
  stopBackend();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    stopBackend();
    app.quit();
  }
});
