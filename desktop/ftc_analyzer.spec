# PyInstaller build recipe for the desktop app.
# Build on the OS you want to ship for (Windows builds on Windows, Mac on Mac):
#   cd frontend && npm run build
#   cd ../desktop && pyinstaller ftc_analyzer.spec --noconfirm
# Output: desktop/dist/FTC Video Analyzer/   (and "FTC Video Analyzer.app" on macOS)
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
DIST = ROOT / "frontend" / "dist"
ICON = ROOT / "desktop" / "assets" / ("icon.ico" if sys.platform == "win32" else "icon.png")  # PyInstaller converts PNG for macOS
if not (DIST / "index.html").exists():
    raise SystemExit("Build the frontend first:  cd frontend && npm run build")

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("app")
    + ["multipart", "python_multipart", "sqlalchemy.dialects.sqlite", "imageio_ffmpeg"] + collect_submodules("rapidocr_onnxruntime")
)

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(ROOT / "backend")],
    datas=[
        (str(ROOT / "backend" / "seasons"), "seasons"),
        (str(DIST), "frontend_dist"),
    ] + collect_data_files("imageio_ffmpeg") + collect_data_files("rapidocr_onnxruntime"),  # the bundled ffmpeg: audio for match timing
    hiddenimports=hidden,
    # Training-only and unused heavy packages: never ship them in the app.
    excludes=["tkinter", "pytest", "torch", "torchvision", "onnx", "scipy", "pandas", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FTC Video Analyzer",
    console=False,  # no terminal window; logs go to app.log in the data folder
    upx=False,
    icon=str(ICON),
)
coll = COLLECT(exe, a.binaries, a.datas, name="FTC Video Analyzer", upx=False)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="FTC Video Analyzer.app",
        bundle_identifier="org.ftcvideoanalyzer.desktop",
        icon=str(ICON),
        version="0.4.0",
        info_plist={"NSHighResolutionCapable": True, "LSMinimumSystemVersion": "11.0",
                    "CFBundleShortVersionString": "0.4.0"},
    )
