"""Makes the Start-menu shortcut "Wnemosyne" (with --desktop: on the desktop): pythonw app.py, with the app's icon. It carries the
taskbar identity that app.py gives its window, so that a pinned taskbar button and the running
window are the same button. Run again after moving the app folder or Python.
Run: python tools/make_shortcut.py [--desktop]      (needs pywin32)
"""
import os
import sys

import pythoncom
from win32com.propsys import propsys, pscon
from win32com.shell import shell, shellcon

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_ID = "Wnemosyne"        # = app.APP_ID


def main():
    where = shellcon.CSIDL_DESKTOPDIRECTORY if "--desktop" in sys.argv else shellcon.CSIDL_PROGRAMS
    path = os.path.join(shell.SHGetFolderPath(0, where, None, 0), "Wnemosyne.lnk")
    link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
                                      pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    link.SetPath(os.path.join(os.path.dirname(sys.executable), "pythonw.exe"))
    link.SetArguments(f'"{os.path.join(ROOT, "app.py")}"')
    link.SetWorkingDirectory(ROOT)
    link.SetIconLocation(os.path.join(ROOT, "static", "favicon.ico"), 0)
    link.SetDescription("Mnemosyne flashcards")
    store = link.QueryInterface(propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID))
    store.Commit()
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(path, 0)
    print(path)


if __name__ == "__main__":
    main()
