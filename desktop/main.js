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
  const appDataDir = path.join(app.getPath("userData"), "runtime");
  fs.mkdirSync(appDataDir, { recursive: true });
  return { isPackaged, backendDir, frontendDist, appDataDir };
}

function updateSplashStatus(msg) {
  if (splashWindow && !splashWindow.isDestroyed()) {
    splashWindow.webContents
      .executeJavaScript(`window.setStatus && window.setStatus(${JSON.stringify(msg)})`)
      .catch(() => {});
  }
}

function setupMacMenu() {
  // 在 macOS 上配置原生菜单，确保输入框内 Cmd+C / Cmd+V / Cmd+A / Cmd+Z / Cmd+Q 全部正常可用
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
      else reject(new Error(`${cmd} exited with code ${code}: ${stderrBuf.slice(-400)}`));
    });
  });
}

function findSystemPython() {
  const candidates = [
    process.env.MATHMODEL_PYTHON,
    "/opt/homebrew/bin/python3",
    "/usr/local/bin/python3",
    "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
    "/usr/bin/python3",
    "python3",
  ].filter(Boolean);

  for (const bin of candidates) {
    try {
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

function findUvBinary() {
  for (const uvBin of ["/opt/homebrew/bin/uv", "/usr/local/bin/uv", `${process.env.HOME}/.local/bin/uv`, "uv"]) {
    try {
      execFileSync(uvBin, ["--version"], { stdio: "ignore" });
      return uvBin;
    } catch {
      // continue
    }
  }
  return null;
}

async function ensurePythonVenv(backendDir, appDataDir) {
  const devVenvPython = path.join(backendDir, ".venv", "bin", "python");
  if (!app.isPackaged && fs.existsSync(devVenvPython)) {
    return devVenvPython;
  }

  const venvDir = path.join(appDataDir, "venv");
  const venvPython = path.join(venvDir, "bin", "python");
  const reqFile = path.join(backendDir, "requirements.txt");
  const stampFile = path.join(venvDir, ".installed_v2");

  if (fs.existsSync(venvPython) && fs.existsSync(stampFile)) {
    return venvPython;
  }

  updateSplashStatus("正在检测本机 Python 3.10+ 运行时...");
  const sysPy = findSystemPython();
  if (!sysPy) {
    throw new Error(
      "未检测到 Python 3.10+。请先打开「终端」运行 `brew install python@3.12` 后重新双击 MathModel Studio。"
    );
  }

  const env = {
    ...process.env,
    PATH: `/opt/homebrew/bin:/usr/local/bin:${process.env.HOME}/.local/bin:${process.env.PATH || ""}`,
  };

  if (!fs.existsSync(venvPython)) {
    updateSplashStatus("首次启动：正在创建隔离 Python 虚拟环境...");
    await runCommandAsync(sysPy, ["-m", "venv", venvDir], { env });
  }

  updateSplashStatus("首次启动：正在安装科学计算与建模依赖（约 1~2 分钟，仅需一次）...");
  const uvBin = findUvBinary();
  if (uvBin) {
    await runCommandAsync(uvBin, ["pip", "install", "--python", venvPython, "-r", reqFile], { env });
  } else {
    await runCommandAsync(venvPython, ["-m", "pip", "install", "--upgrade", "pip"], { env });
    await runCommandAsync(venvPython, ["-m", "pip", "install", "-r", reqFile], { env });
  }

  fs.writeFileSync(stampFile, new Date().toISOString());
  return venvPython;
}

async function waitForHealth(url, timeoutMs = 35000) {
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
  const { backendDir, frontendDist, appDataDir } = getPaths();
  const port = await findFreePort();
  backendUrl = `http://127.0.0.1:${port}`;
  const pythonBin = await ensurePythonVenv(backendDir, appDataDir);

  updateSplashStatus("正在启动本地 FastAPI 建模引擎...");
  const env = {
    ...process.env,
    PATH: `/opt/homebrew/bin:/usr/local/bin:${process.env.HOME}/.local/bin:${process.env.PATH || ""}`,
    MATHMODEL_DESKTOP: "1",
    MATHMODEL_DATA_DIR: appDataDir,
    MATHMODEL_FRONTEND_DIST: frontendDist,
    PYTHONUTF8: "1",
  };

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

  const healthy = await waitForHealth(backendUrl, 35000);
  if (!healthy) {
    throw new Error("本地 Python 后端未能在 35 秒内启动就绪，请检查本机 Python 环境。");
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
