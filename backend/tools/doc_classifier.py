"""
Open Chat — Document Classifier & Layout Profile Pipeline
Implements 3-layer priority classification (Explicit Intent -> Structural Content Signals -> Keyword NLP)
targeting 7 core document taxonomy types: flyer, brochure, report, reference, statement, form, deck.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
import re

@dataclass
class LayoutProfile:
    type: str # flyer, brochure, report, reference, statement, form, deck
    page_size: str = "A4" # A4 or Letter or Landscape 16:9
    orientation: str = "portrait" # portrait or landscape
    margins_mm: List[int] = field(default_factory=lambda: [18, 18, 22, 18])
    has_cover: bool = True
    has_toc: bool = True
    running_header: bool = True
    running_footer: bool = True
    display_font: str = "Playfair Display"
    body_font: str = "Inter"
    palette: str = "corporate_slate"
    columns: int = 1
    image_policy: str = "hero_per_chapter"
    table_style: str = "parchment_spec"
    confidence: float = 1.0


def extract_content_features(prompt: str, content: str = "") -> Dict[str, Any]:
    text = f"{prompt} {content}"
    words = re.findall(r'\b\w+\b', text)
    n_words = len(words)
    
    sections = re.findall(r'^#+\s+.*$', text, re.MULTILINE)
    n_sections = max(len(sections), 1)
    
    images = re.findall(r'<img|!\[|\b(photo|image|picture|fig|figure)\b', text, re.IGNORECASE)
    n_images = len(images)
    
    tables = re.findall(r'<table|\|.*\|', text)
    n_tables = max(len(tables) // 3, 0)
    
    avg_section_words = n_words // n_sections
    
    has_cover_request = bool(re.search(r'\b(cover|title page|front page)\b', prompt.lower()))
    has_toc_request = bool(re.search(r'\b(toc|table of contents|contents)\b', prompt.lower()))
    has_page_numbers_request = bool(re.search(r'\b(page number|pagination|footer)\b', prompt.lower()))
    
    return {
        "n_words": n_words,
        "n_sections": n_sections,
        "n_images": n_images,
        "n_tables": n_tables,
        "avg_section_words": avg_section_words,
        "max_table_cols": 6,
        "has_cover_request": has_cover_request,
        "has_toc_request": has_toc_request,
        "has_page_numbers_request": has_page_numbers_request
    }


def classify_document(prompt: str, content: str = "") -> LayoutProfile:
    p_low = prompt.lower()
    
    # ── Layer A: Explicit Intent Parsing (Word Boundaries) ─────────────────
    if re.search(r'\b(flyer|one-pager|one pager|poster|leaflet)\b', p_low):
        return _build_profile("flyer", 0.95)
    elif re.search(r'\b(brochure|pamphlet|lookbook)\b', p_low):
        return _build_profile("brochure", 0.95)
    elif re.search(r'\b(statement|invoice|receipt|payslip|balance sheet|financial report)\b', p_low):
        return _build_profile("statement", 0.95)
    elif re.search(r'\b(form|application|questionnaire|checklist)\b', p_low):
        return _build_profile("form", 0.95)
    elif re.search(r'\b(deck|presentation|slides|pitch deck)\b', p_low):
        return _build_profile("deck", 0.95)
    elif re.search(r'\b(reference|origins of|encyclopedia|guide|textbook|handbook|manual)\b', p_low):
        return _build_profile("reference", 0.95)
    elif re.search(r'\b(report|whitepaper|white paper|briefing|memo|analysis)\b', p_low):
        return _build_profile("report", 0.95)
        
    # ── Layer B: Structural Content Signals ──────────────────────────────────
    f = extract_content_features(prompt, content)
    
    if f["n_words"] < 250 and f["n_images"] <= 2 and f["n_tables"] == 0:
        return _build_profile("flyer", 0.85)
    elif f["n_tables"] >= 3 and (f["n_words"] / max(f["n_tables"], 1)) < 120:
        return _build_profile("statement", 0.85)
    elif f["n_images"] >= 5 and f["avg_section_words"] >= 180:
        return _build_profile("reference", 0.85)
    elif f["n_sections"] >= 4 and 60 <= f["avg_section_words"] <= 180:
        return _build_profile("report", 0.80)
    elif f["avg_section_words"] < 80 and f["n_sections"] >= 6:
        return _build_profile("deck", 0.80)

    # ── Layer C: Semantic Keywords ───────────────────────────────────────────
    if re.search(r'\b(history|origin|chapter|breed|species|volume)\b', p_low):
        return _build_profile("reference", 0.75)
    elif re.search(r'\b(quarterly|q1|q2|q3|q4|summary|recommendation|analysis)\b', p_low):
        return _build_profile("report", 0.75)
    elif re.search(r'\b(total due|invoice #|balance|subtotal|tax)\b', p_low):
        return _build_profile("statement", 0.75)
        
    # ── Layer D: Confidence Gate & Default Fallback ──────────────────────────
    return _build_profile("report", 0.60)


def _build_profile(doc_type: str, confidence: float) -> LayoutProfile:
    profiles = {
        "flyer": LayoutProfile(
            type="flyer",
            page_size="A4",
            orientation="portrait",
            margins_mm=[12, 12, 12, 12],
            has_cover=False,
            has_toc=False,
            running_header=False,
            running_footer=False,
            display_font="Outfit",
            body_font="Inter",
            palette="vibrant_pop",
            columns=1,
            image_policy="hero_full_width",
            table_style="minimal",
            confidence=confidence
        ),
        "brochure": LayoutProfile(
            type="brochure",
            page_size="A4",
            orientation="portrait",
            margins_mm=[15, 15, 15, 15],
            has_cover=True,
            has_toc=False,
            running_header=True,
            running_footer=True,
            display_font="Playfair Display",
            body_font="Inter",
            palette="warm_editorial",
            columns=2,
            image_policy="multi_photo",
            table_style="parchment_spec",
            confidence=confidence
        ),
        "report": LayoutProfile(
            type="report",
            page_size="A4",
            orientation="portrait",
            margins_mm=[18, 18, 20, 18],
            has_cover=True,
            has_toc=True,
            running_header=True,
            running_footer=True,
            display_font="Plus Jakarta Sans",
            body_font="Inter",
            palette="corporate_slate",
            columns=1,
            image_policy="hero_per_chapter",
            table_style="clean_grid",
            confidence=confidence
        ),
        "reference": LayoutProfile(
            type="reference",
            page_size="A4",
            orientation="portrait",
            margins_mm=[18, 18, 22, 18],
            has_cover=True,
            has_toc=True,
            running_header=True,
            running_footer=True,
            display_font="Playfair Display",
            body_font="Lora",
            palette="monograph_ink_gold",
            columns=1,
            image_policy="framed_photo",
            table_style="parchment_spec",
            confidence=confidence
        ),
        "statement": LayoutProfile(
            type="statement",
            page_size="A4",
            orientation="portrait",
            margins_mm=[14, 14, 14, 14],
            has_cover=False,
            has_toc=False,
            running_header=True,
            running_footer=True,
            display_font="Cinzel",
            body_font="Inter",
            palette="formal_navy",
            columns=1,
            image_policy="none",
            table_style="financial_ledger",
            confidence=confidence
        ),
        "form": LayoutProfile(
            type="form",
            page_size="A4",
            orientation="portrait",
            margins_mm=[10, 10, 10, 10],
            has_cover=False,
            has_toc=False,
            running_header=False,
            running_footer=True,
            display_font="Inter",
            body_font="Inter",
            palette="monochrome_clean",
            columns=2,
            image_policy="logo_only",
            table_style="field_grid",
            confidence=confidence
        ),
        "deck": LayoutProfile(
            type="deck",
            page_size="A4",
            orientation="landscape",
            margins_mm=[15, 20, 15, 20],
            has_cover=True,
            has_toc=False,
            running_header=True,
            running_footer=True,
            display_font="Space Grotesk",
            body_font="Inter",
            palette="obsidian_neon",
            columns=1,
            image_policy="hero_split",
            table_style="dark_cards",
            confidence=confidence
        )
    }
    
    return profiles.get(doc_type, profiles["report"])


def adapt_profile(profile: LayoutProfile, features: Dict[str, Any]) -> LayoutProfile:
    """Post-processor that adapts profile parameters based on content constraints."""
    if features.get("max_table_cols", 0) >= 12:
        profile.orientation = "landscape"
        
    if features.get("n_words", 0) < 300:
        profile.has_cover = False
        profile.has_toc = False
        
    return profile
