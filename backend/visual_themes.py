"""Shared art direction for the local Office, print and image generators."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Direction:
    ink: str
    accent: str
    paper: str
    highlight: str
    heading: str
    body: str
    cues: str
    art: str
    brief: str


DIRECTIONS = {
    "atelier": Direction(
        "42162B", "923556", "FCF5EC", "E9BF85", "Georgia", "Calibri",
        r"atelier|luxur(?:y|ious)|couture|fragrance|fine jewell?ery|boutique|high[- ]end fashion|art deco",
        "Oxblood and warm ivory, brushed brass details, engraved botanical curves, restrained art deco composition.",
        "Lead with the distinctive material, craft or experience. Use short, elegant section titles and specific details."),
    "prism": Direction(
        "151433", "5742B2", "F2F0FD", "9BE9ED", "Segoe UI", "Segoe UI",
        r"prism|futuristic|artificial intelligence|machine learning|generative ai|quantum|space tech|technology launch",
        "Deep indigo shadows and luminous violet, cyan glass refractions, sculptural light, a single sweeping diagonal.",
        "Use a short launch headline, then demonstrate a concrete capability, its evidence and its implications."),
    "grove": Direction(
        "143C34", "29694D", "F0F4EA", "F6CB83", "Georgia", "Calibri",
        r"grove|national park|sustainability|forest|botanical|nature reserve|conservation|reforestation|eco[- ]tourism",
        "Layered forest greens, soft amber light, atmospheric depth, tactile paper grain and quiet landscape composition.",
        "Use observed details and an inviting field-guide voice. Ground each section in a place, species, example or action."),
    "bauhaus": Direction(
        "1B2026", "A63420", "FAF3E6", "F7BB38", "Arial", "Arial",
        r"bauhaus|swiss modernism|graphic design|design festival|art exhibition|modernist|screen printing|constructivist",
        "Bold modernist print composition, vermilion and cobalt against natural paper, asymmetric scale and crisp geometric silhouettes.",
        "Use compact display titles, precise nouns and short parallel descriptions. Bring names, dates and locations forward."),
    "blueprint": Direction(
        "102F54", "15599A", "ECF4FA", "89DCD9", "Segoe UI", "Calibri",
        r"blueprint|architectur(?:e|al)|industrial design|urban planning|infrastructure|structural engineering|patentability|patent search",
        "Architectural axonometric composition, precise pale drafting lines, cobalt field, subtle construction grid and cyan highlights.",
        "Show how components relate. Use exact labels, dimensions or stages only when supported. Explain important trade-offs."),
}
NAMES = {name:(d.cues, d.brief) for name, d in DIRECTIONS.items()}

# Existing themes keep their content rules while sharing selected visual treatments.
OFFICE_ART = {
    "executive":"tide", "technical":"blueprint", "finance":"tide", "travel":"grove",
    "poster":"bauhaus", "workbook":"prism", "editorial":"atelier", "culinary":"atelier",
    **{name:name for name in DIRECTIONS},
}
