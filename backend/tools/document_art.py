"""Decide whether to commission an illustration before printing a document.

One session belongs to one user turn. Only the visual subject goes to the image
provider. A slot belongs to one file, including its layout repair passes.
"""
import asyncio
from dataclasses import dataclass, field
import json
import math
import re
import time

import httpx

import config
import usage
from . import cloudflare_images as cf, image_generator


TOOLS = {"generate_pdf", "generate_doc", "generate_ppt"}
LIMIT_NOTICE = "Cloudflare reached its image usage limit."
_NOUN = r"(?:images?|pictures?|photos?|photographs?|illustrations?|artwork|cover art|visuals?|drawings?)"
_OMIT = re.compile(
    rf"\b(?:text[- ]only|plain text|no art|unillustrated|(?:no|without|skip|avoid|exclude|remove|"
    rf"never|do not|don['’]?t|not)\s+(?:(?:need|for|use|using|add|adding|include|including|"
    rf"generate|generating|insert|show|embed|a|an|the|any|additional|extra|new|more|generated|"
    rf"ai[- ]generated|ai|decorative|stock|cover|background|external)\s+){{0,6}}{_NOUN})\b", re.I)
_ASK = re.compile(
    rf"\b(?:illustrated|illustrate|(?:with|add|include|insert|use|show|embed|containing|featuring|"
    rf"incorporate|generate|create|draw|put)\s+"
    rf"(?:(?!(?:about|on|of|for|pdf|pptx?|docx?|presentation|guide|document)\b)[\w-]+\s+){{0,4}}{_NOUN}|"
    rf"{_NOUN}\s+(?:of|depicting|showing|on the cover))\b"
    r"(?! (?:processing|compression|analysis|classification|generation|recognition|editing|quality)\b)", re.I)
_CONDITIONAL = re.compile(
    r"\b(?:if|when|where)(?:\s+\w+){0,3}\s+(?:helps?|helpful|appropriate|useful|needed|necessary|relevant|adds? value)\b", re.I)
_RESTRICT = re.compile(
    r"\b(?:offline|local only|private|confidential|verbatim|internal only|as[- ]is|"
    r"(?:use only|only use|stick to) (?:my |the )?(?:provided|supplied|attached|uploaded)|"
    r"(?:supplied|attached|real|actual|authentic|stock|existing|uploaded|source|my own) "
    r"(?:images?|photos?|photographs?|screenshots?|pictures?)|no AI|no external|no internet)\b", re.I)
_PLAIN = re.compile(
    r"\b(?:résumé|resume|cv|cover letter|invoice|receipt|budget|financial|earnings|balance sheet|"
    r"audit|contract|agreement|legal|medical|clinical|patient|research|patent|evidence|screenshots?|"
    r"transcript|meeting minutes|spreadsheet|dataset|table only|charts? only|reporting|tax|application form)\b", re.I)
_VISUAL = re.compile(
    r"\b(?:travel|tourism|itinerary|field guide|wildlife|nature|cookbook|recipes?|food|brochure|"
    r"lookbook|story ?book|children['’]?s|picture book|fairy tale|bedtime story|product (?:pitch|launch|"
    r"concept)|lesson|educational|classroom|workshop|explain(?:er|ing)?|how .{1,120} works?|illustrative|"
    r"anatomy|lifecycle|life cycle|architecture|natural history|identification guide|plant care)\b", re.I)
_TEACHES = re.compile(
    r"\b(?:identify|recognize|recognise|visuali[sz]e|distinguish|differentiate|locate|orient|"
    r"see (?:how|where)|spatial|relative (?:size|scale|position)|shape of|parts of)\b", re.I)
_DECORATION = re.compile(
    r"\b(?:decorat\w*|eye[- ]catching|make it (?:look )?(?:nice|pretty|better|beautiful)|"
    r"visually appealing|visual appeal|fill (?:empty )?space|add (?:color|interest))\b", re.I)
_UNSAFE = re.compile(
    r"[@<>\\{}\[\]\x00-\x1f]|(?:https?|data|file):|www\.|\b\w+\.(?:com|org|net|io|pdf|docx)\b|"
    r"\d{5,}|\b(?:api key|password|token|confidential|private|email|phone|passport|ssn|"
    r"screenshot|logo|chart|graph|statistics|table of|infographic|qr code|signature)\b", re.I)


def safe_subject(value):
    if (not isinstance(value, str) or not 3 <= len(value.strip()) <= 240
            or _UNSAFE.search(value) or image_generator._contains_secret(value)):
        return ""
    return " ".join(value.split())


def _scene_list(brief):
    """Only use an expressly labelled list. Chapter titles and checklist items aren't scenes."""
    start = re.search(r"(?im)^[ \t]*(?:priority |requested |required |original |generate )?"
                      r"(?:illustrations|images|pictures|artwork|scenes to illustrate)[ \t]*:?[ \t]*$",brief)
    if not start:
        return []
    scenes = []
    for line in brief[start.end():].splitlines():
        if not line.strip():
            continue
        item = re.match(r"\s*(?:\d+[.)]|[-•*])\s+(.+)",line)
        if not item:
            break
        scenes.append(safe_subject(item[1]))
        if len(scenes)==32:
            break
    return scenes


_PICTURE_COUNT = re.compile(r"\b(\d{1,2}|two|three|four|five|six|seven|eight)\s+"
                            r"(?:(?:original|generated|ai)\s+)?(?:illustrations|pictures|images)\b",re.I)


def plate_plan(brief, sections, proposals, cover):
    """Map requested subjects to unique sections, preferring actual scene matches."""
    scenes = _scene_list(brief)
    count = _PICTURE_COUNT.search(brief)
    per = re.search(r"\b(?:illustration|image|picture)s?\s+(?:for |in )?(?:each|every|per) (?:chapter|section)\b",brief,re.I)
    if scenes:
        cover, others = scenes[0], scenes[1:]
        expected = len(scenes)
    elif count or per:
        num = count[1].lower() if count else ""
        expected = (int(num) if num.isdigit() else
                    "_ one two three four five six seven eight".split().index(num)) if count else len(sections)+1
        others = [(safe_subject(proposals[i]) if i<len(proposals) else "") or safe_subject(text.splitlines()[0])
                  for i,text in enumerate(sections)]
    else:
        return cover,{},1
    interior = {}
    seen = {cover.casefold(),""}
    def terms(text):
        return set(re.findall(r"[^\W\d_]{4,}",text.casefold()))-{
            "that","with","from","into","than","this","their","they","beneath","above","under",
            "over","against","beyond","without","through","beside","where","when","each","every"}
    words = [terms(text) for text in sections]
    headings = [terms(text.split("\n",1)[0]) for text in sections]
    def importance(scene):
        keys = terms(scene)
        return max((len(h & keys) for h in headings),default=0)
    order = list(enumerate(others))
    if scenes:
        # Reserve the best title matches before allocating less specific scenes.
        order.sort(key=lambda row:importance(row[1]),reverse=True)
    for i,scene in order:
        if not sections or len(interior)>=min(expected-1,7,len(sections)):
            break
        if scene.casefold() in seen:
            continue
        seen.add(scene.casefold())
        target = i*(len(sections)-1)/max(1,len(others)-1)
        if not scenes and i<len(sections):
            index=i
        else:
            keys=terms(scene)
            index=max((j for j in range(len(sections)) if j+1 not in interior),
                      key=lambda j:(len(keys & headings[j]),sum(1/sum(k in w for w in words)
                                      for k in keys & words[j])-.4*abs(j-target)))
        interior[index+1]=scene
    return cover,dict(sorted(interior.items())),max(1,expected)


@dataclass(frozen=True)
class Picture:
    png: bytes = field(repr=False)
    subject: str
    model: str

    @property
    def alt(self):
        return "AI-generated illustration of " + self.subject


class Illustrations:
    def __init__(self, brief, task, *, source_bound=False):
        self.task = task
        self.brief = brief
        self.pollinations = bool(re.search(r"\b(?:use|using|via|with) pollinations\b",brief,re.I)
                                 and not re.search(r"\b(?:don't|do not|never|avoid|without) (?:use |using )?pollinations\b",brief,re.I))
        self.omit = bool(_OMIT.search(brief))
        self.explicit = not self.omit and (bool(_scene_list(brief)) or any(
            (_ASK.search(clause) or _PICTURE_COUNT.search(clause)) and not _CONDITIONAL.search(clause)
            for clause in re.split(r"[.!?\n]",brief)))
        self.blocked = bool(source_bound or _RESTRICT.search(brief) or image_generator._contains_secret(brief))
        self.auto = not (self.explicit or self.omit or self.blocked or _PLAIN.search(brief))
        self.visual_brief = bool(_VISUAL.search(brief))
        self.subject = ""
        if self.explicit and not self.blocked:
            match = re.search(rf"\b{_NOUN}\s+(?:of|showing|depicting)\s+([^.!?;\n]+)", brief, re.I)
            if match:
                self.subject = safe_subject(re.split(
                    r"\s+(?:and (?:also |then )?(?:add|include|put|write|send|keep)|in (?:the|my) (?:pdf|document|slides?))\b",
                    match[1], flags=re.I)[0])
        self.attempted = False
        self.picture = None
        self.limited = False
        self.using_task_budget = False
        self.next_picture_at = 0.
        self.continue_series = False
        self._lock = asyncio.Lock()

    def instruction(self):
        if self.omit:
            return "Use text and native tables only. Omit all pictures, decorative art and inline images."
        if self.blocked or not (self.explicit or self.auto):
            return "Omit the illustration field. Never invent source photographs or evidence."
        return ("Supply illustration.subject for the requested image. " if self.explicit else
                "Default to no illustration. Propose one only if readers need to see a physical subject, "
                "scene or process. In illustration.purpose explain what they can identify, locate or "
                "distinguish by seeing it. Omit generic decoration and abstract metaphors. "
                ) + ("Use the structured renderer with a short title. Describe one scene, no personal details, "
                     "URLs, prose, lettering, logos or data. Keep charts and labels native. Do not call "
                     "generate_image or add placeholder images. The renderer embeds one picture in the file.")

    def slot(self, proposal):
        proposal = proposal if isinstance(proposal, dict) else {}
        subject = safe_subject(proposal.get("subject"))
        purpose = proposal.get("purpose")
        justified = (isinstance(purpose, str) and 15 <= len(purpose.strip()) <= 240
                     and not _DECORATION.search(purpose)
                     and (self.visual_brief or _TEACHES.search(purpose)))
        eligible = not self.blocked and (self.explicit or self.auto and justified and bool(subject))
        if not (eligible or self.explicit or self.omit or self.picture):
            return None
        scenes = proposal.get("scenes",[])
        return Slot(self, subject or self.subject, bool(eligible or self.picture),
                    proposals=scenes[:120] if isinstance(scenes,list) else [])

    async def commission(self, subject, websocket, pending, *, interior=False, style="", stage="",requested_images=0,
                         remaining=0):
        async with self._lock:
            if self.attempted and not interior:
                return self.picture
            self.continue_series = False
            if (self.blocked or self.omit or self.limited or not subject or
                    (not self.pollinations and (config.IMAGE_MODEL != config.CLOUDFLARE_AUTO or
                     not config.CLOUDFLARE_IMAGE_TOKEN or not config.CLOUDFLARE_ACCOUNT_ID))):
                return None
            self.attempted = True
            entry = None
            status = "error"
            try:
                # Leave the remaining deliverables and final reply enough provider calls.
                if (min(config.BOOK_IMAGE_LIMIT,requested_images)<=1
                        and usage.model_room(self.task)[1] <= max(0, pending)):
                    return None
                provider = "Pollinations" if self.pollinations else "Cloudflare"
                prompt = (subject + ". "+(style or "Editorial illustration")+", square composition, clear focal subject "
                          "inside the center, natural materials and light, clean edges, cohesive colors. "
                          "No text, labels, logos, borders or watermark.")
                series = self.pollinations and self.explicit and requested_images > 1
                for attempt in range(2):
                    if series and self.next_picture_at > time.monotonic():
                        delay = math.ceil(self.next_picture_at - time.monotonic())
                        if websocket:
                            await websocket.send_json({"type": "generation_progress",
                                                       "stage": f"Waiting {delay}s for Pollinations before "
                                                                + stage.removeprefix("Creating ")})
                        await asyncio.sleep(delay)
                    if websocket:
                        label = stage or "Creating document illustration"
                        await websocket.send_json({"type": "generation_progress",
                                                   "stage": label.replace("Creating", "Retrying", 1) if attempt else label})
                    # A retry must fit entirely within the ordinary task budget,
                    # including every remaining scene. Never expand the book allowance.
                    entry = usage.reserve(self.task, "image", provider+" document illustration",
                                          requested_images=0 if self.using_task_budget else requested_images)
                    if series:
                        self.next_picture_at = time.monotonic() + image_generator.POLLINATIONS_INTERVAL + 1
                    try:
                        request = (image_generator._pollinations(prompt,768,768) if self.pollinations else
                                   image_generator._cloudflare(cf.FAST,prompt,1024,1024))
                        result = await asyncio.wait_for(request, 45)
                    except (asyncio.TimeoutError, httpx.TransportError):
                        result = {"retryable": True}
                    self.limited = bool(result.get("limited") or "rate limited" in str(result.get("error","")).lower())
                    wait = result.get("retry_after") or 0
                    transient = (0 < wait <= 60) if self.limited else result.get("retryable")
                    if not (series and transient and not result.get("filtered")):
                        break
                    if attempt or usage.model_room(self.task)[1] <= remaining + pending:
                        # A failed scene need not suppress the rest of the book.
                        self.continue_series = not self.limited
                        return None
                    if wait:
                        self.next_picture_at = time.monotonic() + wait + 1
                    usage.finish(entry, "error")
                    entry = None
                    self.using_task_budget = True
                if result.get("png") and not result.get("error"):
                    picture = Picture(result["png"], subject, provider if self.pollinations else cf.NAMES[cf.FAST])
                    if not interior:
                        self.picture = picture
                    status = "completed"
                    return picture
            except asyncio.CancelledError:
                status = "cancelled"
                raise
            except Exception:
                # A denied reservation, quota response or network error cannot block the file.
                # Never copy provider exceptions (which can include private URLs) into history.
                return None
            finally:
                if entry:
                    usage.finish(entry, status)
            return None


@dataclass
class Slot:
    session: Illustrations
    subject: str
    eligible: bool
    title: str = ""
    picture: Picture | None = None
    interior: dict = field(default_factory=dict)
    proposals: list = field(default_factory=list)
    subjects: dict = field(default_factory=dict)
    expected: int = 1
    style: str = ""
    final_export: bool = False

    def plan_pages(self,sections,theme):
        if not self.eligible or not self.session.explicit or not sections:
            return
        if theme=="atelier":
            self.style = "Fine antique copperplate engraving, crosshatching and muted watercolor on warm ivory"
        else:
            from visual_themes import DIRECTIONS
            if theme in DIRECTIONS:
                self.style = DIRECTIONS[theme].art
        self.subject,self.subjects,self.expected = plate_plan(self.session.brief,sections,self.proposals,self.subject)

    @property
    def plain(self):
        return self.session.omit or self.session.explicit or self.picture is not None

    def offer(self, title):
        """The layout has space. Record this before spending a provider call."""
        if self.eligible:
            self.title = title
        return self.picture

    async def fill(self, websocket, pending=1):
        if self.title:
            subject = self.subject or (safe_subject(self.title) if self.session.explicit else "")
            reserve = 0 if self.final_export else max(1,pending)
            requested = self.expected if self.session.explicit and self.final_export else 0
            def stage(i):
                return f"Creating illustration {i} of {self.expected}" if self.expected>1 else ""
            self.picture = await self.session.commission(subject,websocket,reserve,style=self.style,stage=stage(1),
                                                         requested_images=requested,remaining=len(self.subjects))
            if self.picture or self.session.continue_series:
                for i,(index,scene) in enumerate(self.subjects.items(),2):
                    if index in self.interior:
                        continue
                    picture = await self.session.commission(scene,websocket,reserve,interior=True,
                                                            style=self.style,stage=stage(i),requested_images=requested,
                                                            remaining=len(self.subjects)+1-i)
                    if not picture:
                        if self.session.continue_series:
                            continue
                        break
                    self.interior[index]=picture
            if self.expected>1 and websocket:
                total = int(bool(self.picture))+len(self.interior)
                await websocket.send_json({"type":"generation_progress",
                                           "stage":f"Embedding {total} of {self.expected} illustrations" if total else
                                                   "Using native print design without generated illustrations"})
        return self.picture or next(iter(self.interior.values()),None)

    def report(self):
        result = {}
        count = 0
        sample = self.picture or next(iter(self.interior.values()),None)
        if sample:
            count = int(bool(self.picture))+len(self.interior)
            result.update(illustration=sample.model,illustration_count=count)
        if self.session.explicit and count<self.expected:
            reason = ("Pollinations reached its image usage limit." if self.session.pollinations else LIMIT_NOTICE) if self.session.limited else ""
            missing = (f"{self.expected-count} of {self.expected} requested illustrations were unavailable."
                       if self.expected>1 else "The file was saved without the requested AI illustration.")
            result["illustration_warning"] = (reason+" "+missing).strip()
            if self.expected>1:
                result["illustrations_requested"] = self.expected
        return result


def missing_notice(turn, published):
    """Report omissions only for delivered files, ignoring superseded drafts."""
    missing = set()
    limited = False
    detailed = []
    for message in turn:
        if message.get("role") != "tool":
            continue
        try:
            result = json.loads(message.get("content", ""))
        except (ValueError, TypeError):
            continue
        if (isinstance(result, dict) and result.get("illustration_warning")
                and result.get("file") in published):
            if result.get("illustrations_requested") or "Pollinations reached" in result["illustration_warning"]:
                detailed.append(result["illustration_warning"])
                continue
            missing.add(result["file"].rsplit(".", 1)[-1].upper())
            limited |= LIMIT_NOTICE in str(result["illustration_warning"])
    answer = turn[-1].get("content") or ""
    if missing:
        notices = detailed
        if limited and not re.search(r"\b(?:quota|limit|429)\b",answer,re.I):
            notices.append(LIMIT_NOTICE)
        if not re.search(r"\b(?:without|couldn['’]t|could not|unable|failed|missing|omitted)\b"
                         r".{0,65}\b(?:illustration|image|picture)s?\b", answer, re.I):
            noun = "export" if len(missing) == 1 else "exports"
            notices.append(f"The {' and '.join(sorted(missing))} {noun} finished without the requested illustration.")
        return " ".join(notices)
    return " ".join(detailed)
