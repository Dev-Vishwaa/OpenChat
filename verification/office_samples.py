"""Synthetic inputs for checking local Office previews. No network or model calls."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from tools import office


def samples():
    costs = [["Session","Seats","Booked"],["Screen printing",20,16],["Bookbinding",24,19],["Collage",18,14]]
    yield "docx", office.template("docx", "Saturday workshops", [
        {"heading":"Make room for five more readers", "body":"The bookbinding group has five seats left. Keep those seats open until Friday so that members on the waiting list can confirm.",
         "table":costs, "takeaway":"Set out 19 bookbinding kits and keep five in reserve."},
        {"heading":"Before the doors open", "bullets":["Move the drying rack beside the window.", "Label each table with the session name."]},
    ], [], theme="editorial",subtitle="Community studio planning notes")
    yield "pptx", office.template("pptx","Saturday workshops",[
        {"heading":"Bookbinding has five seats left", "layout":"bar","table":costs,
         "body":"The studio can welcome 13 more people across three sessions."},
        {"heading":"Prepare the workstations", "bullets":["Move the drying rack beside the window.","Set out 19 bookbinding kits.","Keep five kits in reserve."]},
    ],[],theme="executive",subtitle="Community studio planning notes")
    yield "xlsx", office.template("xlsx","Workshop reservations",[],[],theme="dashboard",sheets=[
        {"name":"Reservations","rows":costs, "calculations":[{"name":"Available","left":"Seats","right":"Booked","operation":"subtract"}],
         "chart":"bar", "totals":["Seats","Booked","Available"]},
        {"name":"Materials","rows":[["Material","Required","Ready"],["Bookbinding kits",19,15],["Ink trays",16,16]],"totals":["Required","Ready"]},
    ])
