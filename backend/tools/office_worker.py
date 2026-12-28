"""Isolated Windows worker. Only opens checked, disposable local copies."""
from contextlib import suppress
import json
from pathlib import Path
import sys


def export(kind, folder):
    import pythoncom
    from win32com.client import dynamic

    names = {"docx": "Word.Application", "pptx": "PowerPoint.Application", "xlsx": "Excel.Application"}
    source = str(folder / ("source." + kind))
    app = document = sheet = None
    security = None
    pages = []
    pythoncom.CoInitialize()
    try:
        # Create a new COM instance instead of attaching to an open document.
        instance = pythoncom.CoCreateInstance(names[kind], None, pythoncom.CLSCTX_LOCAL_SERVER,
                                             pythoncom.IID_IDispatch)
        app = dynamic.Dispatch(instance)
        security = app.AutomationSecurity
        app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
        if kind == "docx":
            app.Visible = False
            app.DisplayAlerts = 0
            # ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False.
            document = app.Documents.Open(source, False, True, False, Visible=False)
            document.ExportAsFixedFormat(str(folder / "0.pdf"), 17)
            pages.append("Word")
        elif kind == "pptx":
            # WithWindow=False. PowerPoint may share its application object.
            document = app.Presentations.Open(source, -1, 0, 0)
            document.SaveAs(str(folder / "0.pdf"), 32)
            pages.append("PowerPoint")
        else:
            app.Visible = False
            app.DisplayAlerts = False
            app.EnableEvents = False
            app.AskToUpdateLinks = False
            # UpdateLinks=0, ReadOnly=True.
            document = app.Workbooks.Open(source, 0, True)
            for index in range(1, document.Sheets.Count + 1):
                sheet = document.Sheets.Item(index)
                if sheet.Visible != -1:
                    continue
                if len(pages) >= 40:
                    raise ValueError("Too many worksheets")
                sheet.ExportAsFixedFormat(0, str(folder / f"{len(pages)}.pdf"))
                pages.append(str(sheet.Name))
        (folder / "parts.json").write_text(json.dumps(pages), encoding="utf-8")
    finally:
        sheet = None
        if document is not None:
            with suppress(Exception):
                if kind == "pptx":
                    document.Close()
                else:
                    document.Close(False)
            document = None
        if app is not None:
            if security is not None:
                with suppress(Exception):
                    app.AutomationSecurity = security
            # Do not terminate a shared PowerPoint instance or other users' files.
            if kind != "pptx":
                with suppress(Exception):
                    app.Quit()
        app = instance = None
        pythoncom.CoUninitialize()


if __name__ == "__main__":
    export(sys.argv[1], Path.cwd())
