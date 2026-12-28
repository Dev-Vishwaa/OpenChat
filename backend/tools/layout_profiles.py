"""
Open Chat — Validated Layout Profile Templates
Generates HTML & CSS layouts for the 7 core document taxonomy types.
Enforces hardcoded margin alignments and zero green color domination.
"""

from tools.doc_classifier import LayoutProfile

def render_profile_html(profile: LayoutProfile, title: str, subtitle: str, sections: list) -> str:
    """
    Compiles content into a validated HTML document enforcing profile layout rules,
    hardcoded margin alignments, Google Fonts, cover page, running headers, and footers.
    """
    disp_font = profile.display_font.replace(" ", "+")
    body_font = profile.body_font.replace(" ", "+")
    
    font_import = f"https://fonts.googleapis.com/css2?family={disp_font}:wght@400;600;700;800&family={body_font}:wght@300;400;500;600;700&display=swap"
    
    # Hardcoded Page CSS
    page_css = f"""
    @page {{
        size: {profile.page_size} {profile.orientation};
        margin: 0 !important;
    }}
    """
    
    # Build HTML sections
    sections_html = ""
    for sec in sections:
        sec_title = sec.get("title", "")
        sec_content = sec.get("content", "")
        sec_img = sec.get("image_url", "")
        sec_caption = sec.get("caption", "")
        
        img_html = ""
        if sec_img:
            img_html = f'''
            <div class="figure-block" style="margin-bottom: 12px;">
                <img class="hero-img" src="{sec_img}" alt="{sec_title}">
                {f'<div class="img-caption">{sec_caption}</div>' if sec_caption else ''}
            </div>
            '''
            
        sections_html += f'''
        <div class="page chapter-page">
            <div class="page-header">
                <span>{title}</span>
                <span>{sec_title}</span>
            </div>
            <div class="page-content">
                <h1 class="chapter-title">{sec_title}</h1>
                <div class="divider-line"></div>
                {img_html}
                <div class="chapter-body">{sec_content}</div>
            </div>
            <div class="page-footer">
                <span>Open Chat • Classified Layout Engine</span>
                <span class="page-num"></span>
            </div>
        </div>
        '''

    cover_html = ""
    if profile.has_cover:
        cover_html = f'''
        <div class="page cover-page">
            <div class="cover-frame"></div>
            <div class="cover-frame-inner"></div>
            <div class="cover-content">
                <div>
                    <div class="cover-header-tag">{profile.type.upper()} REFERENCE</div>
                    <h1 class="cover-title">{title}</h1>
                    <p class="cover-subtitle">{subtitle}</p>
                </div>
                <div class="cover-footer">Compiled via Open Chat Deterministic Document Architecture</div>
            </div>
        </div>
        '''

    html_template = f'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>{title}</title>
    <style>
        @import url('{font_import}');
        {page_css}
        
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: '{profile.body_font}', sans-serif;
            color: #1f2937;
            background: #ffffff;
            -webkit-print-color-adjust: exact;
        }}
        
        /* ── Hardcoded Page Container Alignment ── */
        .page {{
            width: 210mm;
            height: 297mm;
            position: relative;
            page-break-after: always;
            break-after: page;
            background: #ffffff;
            overflow: hidden;
            box-sizing: border-box;
        }}
        
        /* ── Hardcoded Cover Page Alignment & Palette ── */
        .cover-page {{
            background: #1c1613;
            color: #f3ede2;
            padding: 30mm 20mm;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            align-items: center;
            text-align: center;
        }}
        
        .cover-frame {{
            position: absolute;
            top: 10mm; left: 10mm; right: 10mm; bottom: 10mm;
            border: 1px solid #7c6242;
            pointer-events: none;
        }}

        .cover-frame-inner {{
            position: absolute;
            top: 12mm; left: 12mm; right: 12mm; bottom: 12mm;
            border: 1px solid #4a3a27;
            pointer-events: none;
        }}

        .cover-content {{
            height: 100%;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            align-items: center;
            width: 100%;
        }}
        
        .cover-header-tag {{
            font-family: '{profile.display_font}', serif;
            font-size: 11px;
            letter-spacing: 3px;
            color: #c9a96e;
            text-transform: uppercase;
            margin-top: 20px;
        }}
        
        .cover-title {{
            font-family: '{profile.display_font}', serif;
            font-size: 38px;
            font-weight: 700;
            line-height: 1.2;
            color: #ffffff;
            margin: 20px 0;
        }}
        
        .cover-subtitle {{
            font-family: '{profile.display_font}', serif;
            font-style: italic;
            font-size: 16px;
            color: #d1c0a5;
            max-width: 80%;
            margin: 0 auto;
            line-height: 1.5;
        }}
        
        .cover-footer {{
            font-size: 11px;
            color: #8c765c;
        }}
        
        /* ── Hardcoded Header Alignment ── */
        .page-header {{
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 16mm;
            padding: 0 20mm;
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 9.5px;
            font-family: '{profile.display_font}', serif;
            letter-spacing: 1.5px;
            color: #777777;
            border-bottom: 1px solid #e8e3d9;
            text-transform: uppercase;
            box-sizing: border-box;
        }}
        
        /* ── Hardcoded Footer Alignment ── */
        .page-footer {{
            position: absolute;
            bottom: 0; left: 0; right: 0;
            height: 14mm;
            padding: 0 20mm;
            background: #1c1613;
            color: #c9a96e;
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 10px;
            font-family: '{profile.body_font}', sans-serif;
            box-sizing: border-box;
        }}
        
        /* ── Hardcoded Content Margins & Spacing ── */
        .page-content {{
            position: absolute;
            top: 16mm;
            bottom: 14mm;
            left: 0;
            right: 0;
            padding: 18mm 20mm 12mm 20mm;
            overflow: hidden;
            box-sizing: border-box;
        }}
        
        .chapter-title {{
            font-family: '{profile.display_font}', serif;
            font-size: 32px;
            font-weight: 700;
            color: #1a1a1a;
            margin-bottom: 6px;
        }}
        
        .divider-line {{
            width: 50px; height: 3px;
            background: #c9a96e;
            margin-bottom: 18px;
        }}
        
        .hero-img {{
            width: 100%;
            max-height: 65mm;
            object-fit: cover;
            border-radius: 4px;
            box-shadow: 0 6px 18px rgba(0,0,0,0.12);
            margin-bottom: 6px;
        }}
        
        .img-caption {{
            font-size: 10.5px;
            font-style: italic;
            color: #666666;
            margin-bottom: 14px;
            line-height: 1.35;
        }}
        
        .chapter-body {{
            font-size: 12.5px;
            line-height: 1.65;
            color: #2c2c2c;
            text-align: justify;
        }}
    </style>
</head>
<body>
    {cover_html}
    {sections_html}
</body>
</html>
'''
    return html_template
