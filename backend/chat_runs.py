"""Keep receiving controls while a conversation is generating."""

import asyncio
from collections import deque
from contextlib import suppress
import uuid
import time

import history
import artifact_context
import projects
import usage
import sqlite3
from activity import Activity
from file_store import validate_id

recent_runs = deque(maxlen=1024)


class ChatRun:
    def __init__(self, websocket, request, processor):
        self.ws = websocket
        self.request = request
        self.conv_id = request["conversation_id"]
        self.id = validate_id(request.get("run_id", uuid.uuid4().hex))
        self.processor = processor
        self.partial = ""
        self.draft = None
        self.task = None
        self.activity = Activity()
        self.prompt = None
        self.members = {}
        self.workers = {}

    def update_member(self, name, phase, status="working"):
        now = time.monotonic()
        row = self.members.setdefault(name, {"name":name,"started":now})
        if row.get("status") in ("done","failed","stopped","skipped"):
            return False
        if row.get("phase")==phase and row.get("status")==status:
            return False
        row.update(phase=phase,status=status,seconds=round(now-row["started"],1))
        return True

    def board(self):
        return [{k:v for k,v in row.items() if k!="started"} for row in self.members.values()]

    async def member(self, name, phase, status="working"):
        if self.update_member(name,phase,status):
            await self.send_json({"type":"team","members":self.board()})

    async def stop_member(self,name):
        worker = self.workers.get(name) if isinstance(name,str) else None
        if worker and not worker.done() and not worker.cancelling():
            worker.cancel()
            await self.member(name,"Stopped","stopped")

    def finish_activity(self, status):
        if self.members:
            for name in self.members:
                self.update_member(name,{"done":"Completed","failed":"Failed","stopped":"Stopped"}[status],status)
            self.prompt["team"] = self.board()
        if self.activity.steps:
            self.prompt["activity"] = self.activity.finish(status)

    async def send_json(self, event):
        kind = event.get("type")
        if kind=="specialist":
            self.update_member(event["name"],"Reading request")
            event={"type":"team","members":self.board()}
        if kind == "token":
            self.partial += event.get("content", "")
        elif kind == "tool_start_pending":
            self.activity.prepare(event["name"])
        elif kind == "pdf_request":
            self.activity.pdf_request_ms = self.activity.elapsed()
            self.activity.pdf_style = event.get("style")
        elif kind == "generation_request":
            self.activity.requested[event["tool"]] = (self.activity.elapsed(), event.get("style"))
        elif kind == "tool_start":
            self.partial = ""
            self.activity.start(event["name"], event["args"])
        elif kind in {"deep_search_progress", "pdf_progress", "generation_progress"}:
            self.activity.progress(event)
        elif kind == "tool_result":
            steps = self.activity.steps
            if not steps or steps[-1]["status"] != "running" or steps[-1].get("pending"):
                self.partial = ""
                self.activity.start(event["name"], event.get("args", {}))
            self.activity.result(event)
        elif kind in {"done", "stopped", "error"} and self.activity.steps:
            event = {**event, "activity": self.activity.snapshot()}
        if kind in {"tool_start_pending", "tool_start", "tool_result", "deep_search_progress", "pdf_progress", "generation_progress"}:
            # The browser needs the summary only, never raw tool arguments or output.
            event = {"type": "activity", "activity": self.activity.snapshot()}
        if self.members:
            lead = next(iter(self.members))
            phase = None
            if kind=="model_status":
                phase = event.get("label")
            elif kind=="token":
                phase = "Writing reply"
            elif event["type"]=="activity" and self.activity.steps:
                phase = self.activity.steps[-1].get("label")
            if phase and self.update_member(lead,phase):
                event = {**event,"members":self.board()}
            if kind in {"done","stopped","error"}:
                event = {**event,"members":self.board()}
        if kind in {"tool_start","tool_result","model_status","done","stopped","error"} and not event.get("live"):
            # Usage telemetry must never interrupt a working stream.
            with suppress(sqlite3.Error, OSError):
                event = {**event, "task_usage":usage.task_report(self.id)}
        await self.ws.send_json(
            {**event, "run_id": self.id, "conversation_id": self.conv_id}
        )

    def start(self):
        if self.conv_id in history.active or self.id in recent_runs:
            raise ValueError(
                "This conversation is busy or this run was already accepted"
            )
        args = self.request
        # Even a tab left open on the older UI must not send web pages to the model.
        args.pop("page_context", None)
        artifact = None
        if "artifact_context" in args:
            if args["type"] != "message":
                raise ValueError("Only new messages can attach a file")
            artifact = artifact_context.prepare(args.pop("artifact_context"), args["content"], args.get("mode", "Balanced"))
        if args["type"] == "message" and args.get("project_id") and not any(
                m["role"] == "user" for m in history.load(self.conv_id)):
            projects.assign_new(self.conv_id,args["project_id"])
        prepared = history.prepare(
            self.conv_id,
            args["type"],
            args.get("content"),
            args.get("message_id"),
            args.get("index"),
            run_id=self.id,
            attachments=args.get("attachments"),
            artifact=artifact,
            clarification_id=args.get("clarification_id"),
        )
        if args["type"] not in ("message", "resume_work"):
            self.draft = prepared
        if args["type"] in ("continue_reply", "finish_research", "resume_work"):
            self.prompt = next(m for m in reversed(prepared) if m["role"] == "user")
            if args["type"] == "resume_work" and self.prompt.get("activity"):
                saved = self.prompt["activity"]
                self.activity.steps = list(saved.get("steps", []))
                self.activity.started -= saved.get("elapsed_ms", 0) / 1000
        else:
            self.prompt = prepared[-1]
            self.prompt.pop("activity", None)
        recent_runs.append(self.id)
        history.active[self.conv_id] = self
        self.task = asyncio.create_task(self.run())

    async def run(self):
        try:
            await self.send_json({"type": "run_started"})
            await self.processor(
                None, self.conv_id, self, self.request.get("mode", "Balanced")
            )
        except asyncio.CancelledError:
            # Stopping a replacement must not overwrite the saved conversation.
            if self.draft is not None:
                raise
            messages = history.load(self.conv_id)
            history.repair_tools(messages)
            self.finish_activity("stopped")
            if self.partial:
                messages.append(
                    {"role": "assistant", "content": self.partial, "interrupted": True}
                )
            history.save(self.conv_id, messages)
            raise
        except Exception as exc:
            self.finish_activity("failed")
            await self.send_json({"type": "error", "message": str(exc)})
        finally:
            history.active.pop(self.conv_id, None)

    async def cancel(self):
        if self.task is None or self.task.done():
            return
        # A tab can disconnect while Stop all is waiting for cleanup.
        # A second cancel must not interrupt the first one's cleanup.
        if not self.task.cancelling():
            self.task.cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.shield(self.task)
        if self.task.done() and history.active.get(self.conv_id) is self:
            history.active.pop(self.conv_id, None)
