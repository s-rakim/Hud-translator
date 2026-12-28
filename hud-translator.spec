# pyinstaller hud-translator.spec
#
# Builds a folder by default, or a single exe when HUD_ONE_FILE=1.
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ONE_FILE = os.environ.get("HUD_ONE_FILE") == "1"

# Large and never used: OpenCV's video codecs, Qt's software OpenGL, Pillow's AVIF.
UNUSED = ("opencv_videoio_ffmpeg", "opengl32sw", "_avif")

a = Analysis(
    ["hudtranslator/__main__.py"],
    pathex=["."],
    datas=[("hudtranslator/icons", "hudtranslator/icons"), *collect_data_files("rapidocr")],
    # rapidocr picks its engine by name at run time, so the scanner can't see it.
    hiddenimports=collect_submodules("rapidocr", filter=lambda name: "torch" not in name and "paddle" not in name),
    excludes=["tkinter", "matplotlib", "torch", "paddle", "IPython"],
)
a.binaries = [item for item in a.binaries if not any(name in item[0] for name in UNUSED)]
common = dict(name="HUDTranslator", console=False, icon="hudtranslator/icons/app.ico")
if ONE_FILE:
    exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, **common)
else:
    exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, name="HUDTranslator")
