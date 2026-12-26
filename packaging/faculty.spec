# PyInstaller build spec — run from the repository root:
#   pyinstaller packaging/faculty.spec
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [(os.path.join(ROOT, "templates"), "templates"), (os.path.join(ROOT, "static"), "static")]
datas += collect_data_files("django", includes=["contrib/admin/templates/**", "contrib/admin/static/**",
                                                "conf/locale/ar/**", "contrib/admin/locale/ar/**",
                                                "contrib/auth/locale/ar/**", "forms/templates/**",
                                                "views/templates/**"])
hidden = (collect_submodules("core") + collect_submodules("config") + collect_submodules("django")
          + collect_submodules("waitress") + collect_submodules("whitenoise") + ["openpyxl"])

a = Analysis([os.path.join(ROOT, "run.py")], pathex=[ROOT], datas=datas, hiddenimports=hidden, excludes=["tkinter"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="FacultyAffairs", console=True, icon=os.path.join(SPECPATH, "app.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="FacultyAffairs")
