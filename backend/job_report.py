"""One evidence set for the on-screen shortlist and the printable version."""
from html import escape
import re
from urllib.parse import quote

from job_evidence import scope
from retrieval import canonical


def md(value):
    return re.sub(r"([\[\]()|*_<>])", r"\\\1", value.replace("\n", " "))


def compose(question, result):
    review = result["job_review"]
    jobs = [item["job"] for item in result["hybrid_retrieval_findings"] if item.get("job")
            and canonical(item["url"]) == item["job"]["url"]]
    day = review["checked_on"]
    excluded = ", ".join(f"{n} {reason}" for reason,n in review["excluded"].items())
    count = len(jobs)
    roles, place = scope(question)
    focus = "Patent " + " and ".join(roles) + " roles" if roles else "Job shortlist"
    title = focus + (" in " + place.title() if place else "")
    total, read = result["sources_selected"], result["sources_read"]
    status = f"Read {read} of {total} selected pages on {day}."
    if excluded:
        status += " Excluded " + excluded + "."
    leads = []
    for item in review.get("unconfirmed", []):
        if canonical(item.get("url")):
            href = quote(item["url"],safe=":/?&=%+#,;@_-~")
            leads.append(f"- [{md(item['title'])}]({href}) · {md(item['location'])} · {item['reason']}")
    extra = "\n\n**Unconfirmed leads**\n" + "\n".join(leads) if leads else ""
    if not count:
        return (f"I couldn’t confirm any current openings that met the search criteria. {status} "
                "That does not establish that no openings exist." + extra, "")
    lead = f"{count} of {review['requested']} requested openings met the checks on {day}."
    if not review["requested"] or count == review["requested"]:
        noun = "opening" if count == 1 else "openings"
        lead = f"{count} matching {noun} as of {day}."
    methods = "Ranked by stated deadline availability, direct hiring source, then posting date."
    reply = [f"**{lead}** {methods}", "", "| Role and posting | Employer | Location | Availability |",
             "|---|---|---|---|"]
    html = [f"<h1>{escape(title)}</h1><p>{lead} {methods}</p>",
            "<table><thead><tr><th>Role and employer</th><th>Location</th><th>Availability</th></tr></thead><tbody>"]
    details = []
    for i, row in enumerate(jobs,1):
        url = quote(row["url"],safe=":/?&=%+#,;@_-~")
        label = row["title"]
        signal = row["status"] + (f" · posted {row['posted']}" if row["posted"] else "")
        reply.append(f"| [{md(label)}]({url}) | {md(row['company'])} | {md(row['location'])} | {md(signal)} |")
        html.append(f'<tr><td><a href="{escape(url)}">{i}. {escape(label)}</a><br>{escape(row["company"])}</td>'
                    f'<td>{escape(row["location"])}</td><td>{escape(signal)}</td></tr>')
        if row["summary"] or row["experience"]:
            snippet = row["summary"].strip()
            if len(snippet)>=295:
                snippet = snippet.rsplit(" ",1)[0].rstrip(".,") + "…"
            if row["experience"] and row["experience"] not in snippet:
                snippet += " · " + row["experience"]
            details.append(f'<h3>{i}. {escape(row["company"])} · {escape(label)}</h3><p>{escape(snippet)} '
                           f'<a href="{escape(url)}">View posting</a></p>')
    html.append("</tbody></table>")
    if details:
        html.extend(["<h2>Role requirements and scope</h2>",*details])
    note = status + " " + review["limits"]
    html.append(f"<h2>How the list was checked</h2><p>{escape(note)}</p>")
    reply.extend(["",note])
    return "\n".join(reply) + extra, "".join(html)
