"""Generate neutral Office base files without user data. Used at build time only."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from io import BytesIO
from pptx import Presentation
from docx import Document
from pptx.util import Inches
from openpyxl import Workbook
import re

assets=Path(__file__).parent/'assets'
deck=Presentation()
deck.slide_width=Inches(13+1/3)
deck.slide_height=Inches(7.5)
deck.slides.add_slide(deck.slide_layouts[6])
for app,name in [(deck,'pptx'),(Document(),'docx'),(Workbook(),'xlsx')]:
    buf=BytesIO()
    app.save(buf)
    with ZipFile(buf) as src, ZipFile(assets/(name+'.zip'),'w',ZIP_DEFLATED) as out:
        for file in src.namelist():
            if file.endswith(('thumbnail.jpeg','thumbnail.wmf')):continue
            b=src.read(file)
            if file=='_rels/.rels':b=re.sub(rb'<Relationship [^>]*thumbnail[^>]*/>',b'',b)
            if file=='docProps/core.xml':
                b=re.sub(rb'(<dc:(creator|description)>)[^<]*',rb'\1OpenChat',b)
            out.writestr(file,b)
