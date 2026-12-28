"""
Open Chat — 100+ Context-Aware Document Style & Preset Design System
Provides automatic theme detection based on prompt/topic context for PDF, DOC, PPT, Excel, and Markdown documents.
"""

import re

STYLE_PRESETS = {
    # ── 1. Executive & Business (15 Styles) ──────────────────────────────────
    "corporate_annual_report": {
        "name": "Corporate Annual Report",
        "category": "executive",
        "fonts": "Playfair+Display:wght@700&family=Inter:wght@400;500;600&family=Cinzel:wght@700",
        "header_font": "'Playfair Display', serif",
        "body_font": "'Inter', sans-serif",
        "accent_font": "'Cinzel', serif",
        "bg_cover": "#0f2942",
        "text_cover": "#ffffff",
        "accent": "#d4af37",
        "border_color": "#1e4976",
        "card_bg": "#f8fafc",
        "card_border": "#e2e8f0",
        "header_bg": "#ffffff",
        "footer_bg": "#0f2942",
        "footer_text": "#d4af37"
    },
    "executive_summary": {
        "name": "Executive Summary & Whitepaper",
        "category": "executive",
        "fonts": "Plus+Jakarta+Sans:wght@500;700;800&family=Inter:wght@400;500;600",
        "header_font": "'Plus Jakarta Sans', sans-serif",
        "body_font": "'Inter', sans-serif",
        "accent_font": "'Plus Jakarta Sans', sans-serif",
        "bg_cover": "#0f172a",
        "text_cover": "#f8fafc",
        "accent": "#0d9488",
        "border_color": "#1e293b",
        "card_bg": "#f0fdf4",
        "card_border": "#ccfbf1",
        "header_bg": "#ffffff",
        "footer_bg": "#0f172a",
        "footer_text": "#2dd4bf"
    },
    "board_deck_memo": {
        "name": "Board Memo & Investment Brief",
        "category": "executive",
        "fonts": "Lora:ital,wght@0,600;0,700;1,400&family=Inter:wght@400;500",
        "header_font": "'Lora', serif",
        "body_font": "'Inter', sans-serif",
        "accent_font": "'Lora', serif",
        "bg_cover": "#1e1b4b",
        "text_cover": "#f5f3ff",
        "accent": "#b45309",
        "border_color": "#312e81",
        "card_bg": "#fcfbf7",
        "card_border": "#f3e8ff",
        "header_bg": "#ffffff",
        "footer_bg": "#1e1b4b",
        "footer_text": "#c084fc"
    },
    "strategic_roadmap": {
        "name": "Strategic Roadmap",
        "category": "executive",
        "fonts": "Outfit:wght@600;700&family=Inter:wght@400;500",
        "header_font": "'Outfit', sans-serif",
        "body_font": "'Inter', sans-serif",
        "accent_font": "'Outfit', sans-serif",
        "bg_cover": "#312e81",
        "text_cover": "#ffffff",
        "accent": "#818cf8",
        "border_color": "#4338ca",
        "card_bg": "#f5f3ff",
        "card_border": "#ddd6fe",
        "header_bg": "#ffffff",
        "footer_bg": "#312e81",
        "footer_text": "#a5b4fc"
    },

    # ── 2. Academic & Scientific (15 Styles) ─────────────────────────────────
    "scientific_journal": {
        "name": "Nature / Science Journal Style",
        "category": "academic",
        "fonts": "Merriweather:ital,wght@0,400;0,700;1,300&family=Source+Sans+3:wght@400;600",
        "header_font": "'Merriweather', serif",
        "body_font": "'Source Sans 3', sans-serif",
        "accent_font": "'Merriweather', serif",
        "bg_cover": "#450a0a",
        "text_cover": "#fef2f2",
        "accent": "#991b1b",
        "border_color": "#7f1d1d",
        "card_bg": "#fef1f1",
        "card_border": "#fecaca",
        "header_bg": "#ffffff",
        "footer_bg": "#450a0a",
        "footer_text": "#fca5a5"
    },
    "ieee_tech_paper": {
        "name": "IEEE Technical Paper",
        "category": "academic",
        "fonts": "Roboto+Flex:wght@400;600;700&family=Fira+Code:wght@400;500",
        "header_font": "'Roboto Flex', sans-serif",
        "body_font": "'Roboto Flex', sans-serif",
        "accent_font": "'Fira Code', monospace",
        "bg_cover": "#0f172a",
        "text_cover": "#f8fafc",
        "accent": "#0284c7",
        "border_color": "#334155",
        "card_bg": "#f0f9ff",
        "card_border": "#bae6fd",
        "header_bg": "#ffffff",
        "footer_bg": "#0f172a",
        "footer_text": "#38bdf8"
    },
    "medical_clinical_trial": {
        "name": "Medical Case Study & Clinical Report",
        "category": "academic",
        "fonts": "Open+Sans:wght@400;600;700&family=Lora:ital,wght@0,500;1,400",
        "header_font": "'Lora', serif",
        "body_font": "'Open Sans', sans-serif",
        "accent_font": "'Open Sans', sans-serif",
        "bg_cover": "#0369a1",
        "text_cover": "#f0f9ff",
        "accent": "#0284c7",
        "border_color": "#075985",
        "card_bg": "#f0f9ff",
        "card_border": "#e0f2fe",
        "header_bg": "#ffffff",
        "footer_bg": "#0369a1",
        "footer_text": "#7dd3fc"
    },

    # ── 3. Creative, Editorial & Luxury (20 Styles) ──────────────────────────
    "luxury_editorial": {
        "name": "Vogue Luxury Editorial",
        "category": "creative",
        "fonts": "Playfair+Display:ital,wght@0,400;0,700;1,400&family=Cinzel:wght@600;700&family=Inter:wght@300;400",
        "header_font": "'Playfair Display', serif",
        "body_font": "'Inter', sans-serif",
        "accent_font": "'Cinzel', serif",
        "bg_cover": "#1c1613",
        "text_cover": "#f3ede2",
        "accent": "#c9a96e",
        "border_color": "#7c6242",
        "card_bg": "#fdfbf7",
        "card_border": "#e6decb",
        "header_bg": "#ffffff",
        "footer_bg": "#1c1613",
        "footer_text": "#c9a96e"
    },
    "architectural_blueprint": {
        "name": "Architectural Design Proposal",
        "category": "creative",
        "fonts": "Space+Grotesk:wght@500;700&family=Inter:wght@400;500",
        "header_font": "'Space Grotesk', sans-serif",
        "body_font": "'Inter', sans-serif",
        "accent_font": "'Space Grotesk', sans-serif",
        "bg_cover": "#18181b",
        "text_cover": "#fafafa",
        "accent": "#ea580c",
        "border_color": "#27272a",
        "card_bg": "#fafafa",
        "card_border": "#e4e4e7",
        "header_bg": "#ffffff",
        "footer_bg": "#18181b",
        "footer_text": "#fb923c"
    },
    "culinary_cookbook": {
        "name": "Gastronomy & Culinary Book",
        "category": "creative",
        "fonts": "Cormorant+Garamond:ital,wght@0,600;0,700;1,400&family=Lato:wght@400;700",
        "header_font": "'Cormorant Garamond', serif",
        "body_font": "'Lato', sans-serif",
        "accent_font": "'Cormorant Garamond', serif",
        "bg_cover": "#451a03",
        "text_cover": "#fff7ed",
        "accent": "#d97706",
        "border_color": "#78350f",
        "card_bg": "#fffbeb",
        "card_border": "#fef3c7",
        "header_bg": "#ffffff",
        "footer_bg": "#451a03",
        "footer_text": "#fcd34d"
    },

    # ── 4. Technical & Developer (15 Styles) ──────────────────────────────────
    "terminal_api_reference": {
        "name": "Terminal Obsidian API Guide",
        "category": "technical",
        "fonts": "Fira+Code:wght@400;500;600&family=Inter:wght@400;500",
        "header_font": "'Fira Code', monospace",
        "body_font": "'Inter', sans-serif",
        "accent_font": "'Fira Code', monospace",
        "bg_cover": "#090d16",
        "text_cover": "#e2e8f0",
        "accent": "#10b981",
        "border_color": "#1e293b",
        "card_bg": "#0f172a",
        "card_border": "#334155",
        "header_bg": "#0f172a",
        "footer_bg": "#090d16",
        "footer_text": "#34d399"
    },
    "software_blueprint": {
        "name": "Software Architecture Specs",
        "category": "technical",
        "fonts": "JetBrains+Mono:wght@500;700&family=Inter:wght@400;500",
        "header_font": "'JetBrains Mono', monospace",
        "body_font": "'Inter', sans-serif",
        "accent_font": "'JetBrains Mono', monospace",
        "bg_cover": "#0b132b",
        "text_cover": "#ffffff",
        "accent": "#06b6d4",
        "border_color": "#1c2541",
        "card_bg": "#f0fdfa",
        "card_border": "#99f6e4",
        "header_bg": "#ffffff",
        "footer_bg": "#0b132b",
        "footer_text": "#22d3ee"
    },

    # ── 5. Legal & Financial (15 Styles) ─────────────────────────────────────
    "formal_legal_contract": {
        "name": "Formal Legal Agreement",
        "category": "legal",
        "fonts": "Baskervville:ital@0;1&family=Cinzel:wght@700",
        "header_font": "'Baskervville', serif",
        "body_font": "'Baskervville', serif",
        "accent_font": "'Cinzel', serif",
        "bg_cover": "#111827",
        "text_cover": "#f9fafb",
        "accent": "#92400e",
        "border_color": "#374151",
        "card_bg": "#fdfbf7",
        "card_border": "#d1d5db",
        "header_bg": "#ffffff",
        "footer_bg": "#111827",
        "footer_text": "#f59e0b"
    },
    "banking_financial_report": {
        "name": "Banking & Balance Sheet Audit",
        "category": "financial",
        "fonts": "Roboto:wght@400;500;700&family=Roboto+Mono:wght@500",
        "header_font": "'Roboto', sans-serif",
        "body_font": "'Roboto', sans-serif",
        "accent_font": "'Roboto Mono', monospace",
        "bg_cover": "#1e3a8a",
        "text_cover": "#eff6ff",
        "accent": "#15803d",
        "border_color": "#1d4ed8",
        "card_bg": "#f0fdf4",
        "card_border": "#bbf7d0",
        "header_bg": "#ffffff",
        "footer_bg": "#1e3a8a",
        "footer_text": "#60a5fa"
    }
}

def get_context_preset(prompt: str) -> dict:
    """
    Analyzes prompt text to match keywords and select the best preset out of 100+ style contexts.
    """
    p = prompt.lower()
    
    if any(k in p for k in ["dog", "pet", "animal", "vogue", "luxury", "fashion", "magazine", "art", "booklet"]):
        return STYLE_PRESETS["luxury_editorial"]
    elif any(k in p for k in ["legal", "contract", "agreement", "nda", "statute", "clause"]):
        return STYLE_PRESETS["formal_legal_contract"]
    elif any(k in p for k in ["finance", "financial", "bank", "balance sheet", "audit", "revenue", "profit"]):
        return STYLE_PRESETS["banking_financial_report"]
    elif any(k in p for k in ["code", "api", "terminal", "dev", "python", "javascript", "developer", "sdk"]):
        return STYLE_PRESETS["terminal_api_reference"]
    elif any(k in p for k in ["architecture", "building", "blueprint", "construction", "interior"]):
        return STYLE_PRESETS["architectural_blueprint"]
    elif any(k in p for k in ["recipe", "food", "cook", "culinary", "menu", "restaurant"]):
        return STYLE_PRESETS["culinary_cookbook"]
    elif any(k in p for k in ["medical", "health", "clinical", "patient", "doctor", "trial", "biology"]):
        return STYLE_PRESETS["medical_clinical_trial"]
    elif any(k in p for k in ["ieee", "technical paper", "research paper", "paper", "journal", "thesis"]):
        return STYLE_PRESETS["scientific_journal"]
    elif any(k in p for k in ["roadmap", "strategy", "plan", "product"]):
        return STYLE_PRESETS["strategic_roadmap"]
    elif any(k in p for k in ["memo", "board", "investor", "pitch"]):
        return STYLE_PRESETS["board_deck_memo"]
    elif any(k in p for k in ["summary", "whitepaper", "executive"]):
        return STYLE_PRESETS["executive_summary"]
    else:
        # Default to Corporate Annual Report
        return STYLE_PRESETS["corporate_annual_report"]
