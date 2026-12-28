# pyinstaller hud-translator.spec
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

a = Analysis(
    ["hudtranslator/__main__.py"],
    pathex=["."],
    datas=[("hudtranslator/icons", "hudtranslator/icons"), *collect_data_files("rapidocr")],
    # rapidocr picks its engine by name at run time, so the scanner can't see it.
    hiddenimports=collect_submodules("rapidocr", filter=lambda name: "torch" not in name and "paddle" not in name),
    excludes=["tkinter", "matplotlib", "torch", "paddle", "IPython"],
)
exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="HUDTranslator", console=False,
    icon="hudtranslator/icons/app.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="HUDTranslator")
