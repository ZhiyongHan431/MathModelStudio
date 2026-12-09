const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("mathmodelDesktop", {
  isElectron: true,
  platform: process.platform,
  getBackendUrl: () => ipcRenderer.invoke("get-backend-url"),
  revealInFinder: (dirPath) => ipcRenderer.invoke("reveal-in-finder", dirPath),
  openExternal: (url) => ipcRenderer.invoke("open-external", url),
});
