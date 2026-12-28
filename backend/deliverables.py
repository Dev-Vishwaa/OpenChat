"""Cross-check numeric facts in native tables without guessing equivalent units."""
from decimal import Decimal
import re
from bs4 import BeautifulSoup

import generation_styles, pdf_styles


def rows(args):
    yield args.get("rows")
    for item in (args.get("sections") or []):
        if isinstance(item,dict):
            yield item.get("table")
    for item in (args.get("sheets") or []):
        if isinstance(item,dict):
            yield item.get("rows")
    html = args.get("html_content")
    if isinstance(html,str) and "<table" in html.lower():
        for table in BeautifulSoup(html,"html.parser").select("table")[:8]:
            yield [[cell.get_text(" ",strip=True) for cell in row.select("td,th")]
                   for row in table.select("tr")[:120]]


def facts(args):
    found = {}
    def label(v):
        return " ".join(str(v).split()).casefold()[:100]
    for table in rows(args):
        if not isinstance(table,list) or len(table)<2 or not isinstance(table[0],list):
            continue
        for row in table[1:121]:
            if not isinstance(row,list) or len(row)<2 or not row[0]:
                continue
            for header,value in zip(table[0][1:33],row[1:33]):
                value = str(value).strip()
                if header and re.fullmatch(r"-?\d{1,15}(?:\.\d{1,8})?",value):
                    key = (label(row[0]),label(header))
                    found.setdefault(key,set()).add(Decimal(value))
    return {key:str(next(iter(values))) for key,values in found.items() if len(values)==1}


class Bundle:
    def __init__(self, brief, queue):
        self.tools = set(queue) & (set(generation_styles.OFFICE) | {"generate_pdf"})
        self.reference = {}
        self.theme = None
        if len(self.tools)>1 and not re.search(r"\b(?:separate|different|distinct|custom) (?:themes?|styles?|designs?)\b",brief,re.I):
            theme = pdf_styles.explicit_style(brief) or pdf_styles.infer_style(brief)
            if theme!="custom":
                self.theme = theme if theme in pdf_styles.STYLES else "executive"

    def restore(self, result):
        for row, header, value in result.get("shared_values",[]):
            self.reference[(row,header)] = value

    def check(self, name, args):
        if len(self.tools)<2 or name not in self.tools or args.get("python_code"):
            return {}
        current = facts(args)
        for key,value in current.items():
            if key in self.reference and Decimal(value)!=Decimal(self.reference[key]):
                raise ValueError(f"Table mismatch for {key[0]} / {key[1]}. "
                                 f"The earlier file used {self.reference[key]}. Recheck the original data and units.")
        return current

    def commit(self, result, current):
        saved = []
        for (row,header),value in current.items():
            if (row,header) not in self.reference and len(self.reference)<50:
                self.reference[row,header]=value
                saved.append([row,header,value])
        if saved:
            result["shared_values"]=saved
