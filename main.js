const { app, BrowserWindow, ipcMain } = require('electron');
const path = require('path');
const { spawn } = require('child_process');
const isDev = !app.isPackaged;

let mainWindow;
let pythonProcess = null;

function createWindow() {
    mainWindow = new BrowserWindow({
        width: 1240,
        height: 850,
        show: false, // Don't show until ready to prevent blank screen
        icon: path.join(__dirname, 'frontend/dist/vite.svg'),
        webPreferences: {
            nodeIntegration: true,
            contextIsolation: false,
        },
        backgroundColor: '#0f172a',
    });

    // Load the web app
    if (isDev) {
        mainWindow.loadURL('http://localhost:5173');
    } else {
        // Correctly resolve index.html path in packaged app
        const indexPath = path.join(__dirname, 'frontend/dist/index.html');
        mainWindow.loadFile(indexPath);
    }

    // Only show when content is ready
    mainWindow.once('ready-to-show', () => {
        mainWindow.show();
    });

    // Hide menu bar
    mainWindow.setMenuBarVisibility(false);
}

// Start Python Backend
function startPython() {
    // Try to find Python or the built exe
    const venvPath = path.join(__dirname, 'api/venv/Scripts/python.exe');
    let pythonPath = isDev ? (require('fs').existsSync(venvPath) ? venvPath : 'py') : path.join(process.resourcesPath, 'api/index.exe');
    let args = (isDev && pythonPath === 'py') ? ['-3.11', path.join(__dirname, 'api/index.py')] : (isDev ? [path.join(__dirname, 'api/index.py')] : []);

    // In production, we might just use the bundled script if exe build failed
    if (!isDev && !require('fs').existsSync(pythonPath)) {
        pythonPath = 'python'; // Fallback to system python
        args = [path.join(__dirname, 'api/index.py')];
    }

    try {
        pythonProcess = spawn(pythonPath, args, {
            env: { ...process.env, PYTHONIOENCODING: 'utf-8' }
        });

        pythonProcess.stdout.on('data', (data) => console.log(`[Python]: ${data}`));
        pythonProcess.stderr.on('data', (data) => console.error(`[Python Err]: ${data}`));
    } catch (e) {
        console.error("Failed to start Python backend:", e);
    }
}

app.whenReady().then(() => {
    startPython();
    createWindow();

    app.on('activate', () => {
        if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
});

app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
        if (pythonProcess) pythonProcess.kill();
        app.quit();
    }
});
