"""Local calendar context shared by model calls and research. Never part of saved chat history."""
from datetime import date, timedelta
import re


def today():
    # The app runs on the user's computer. Do not cache across midnight or use
    # the UTC date of the provider usage ledger as the user's calendar day.
    return date.today()


def period(phrase, day):
    """Inclusive bounds for common relative references, including year boundaries."""
    if phrase in {"yesterday", "today", "tomorrow"}:
        value = day + timedelta(days={"yesterday":-1, "today":0, "tomorrow":1}[phrase])
        return value, value
    rolling = re.fullmatch(r"(last|past|next) ([1-9]\d{0,3}) days?", phrase)
    if rolling:
        count = int(rolling[2])
        if rolling[1] == "next":
            return day + timedelta(days=1), day + timedelta(days=count)
        return day - timedelta(days=count-1), day
    when, unit = phrase.split()
    step = {"last":-1, "this":0, "next":1}[when]
    if unit == "week":
        start = day - timedelta(days=day.weekday()) + timedelta(weeks=step)
        return start, start + timedelta(days=6)
    if unit == "month":
        year, month = divmod(day.year * 12 + day.month - 1 + step, 12)
        start = date(year, month+1, 1)
        return start, (start + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    return date(day.year+step,1,1), date(day.year+step,12,31)


def references(text, day):
    found = re.findall(r"\b(?:today|tomorrow|yesterday|(?:last|this|next) (?:week|month|year)"
                       r"|(?:last|past|next) [1-9]\d{0,3} days?)\b", text.lower())
    return {phrase:period(phrase,day) for phrase in list(dict.fromkeys(found))[:8]}


def guidance(text):
    day = today()
    hints = [f"Current local date: {day:%A, %B} {day.day}, {day.year} ({day.isoformat()})."]
    for phrase,(start,end) in references(text,day).items():
        if phrase != "today":
            hints.append(f"{phrase.capitalize()} means {start}" + (f" through {end}." if start!=end else "."))
    hints.append("Use this date for every task, including follow-ups. Resolve relative dates in context. "
                 "Respect requested historical periods. Never guess a year to add to a search. "
                 "Use fresh evidence for current facts. Mention dates only when relevant.")
    return " ".join(hints)
