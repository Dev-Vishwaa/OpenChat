"""Local controls over work owned by this OpenChat server."""
import asyncio
from contextlib import suppress
import logging

from fastapi import HTTPException, WebSocketDisconnect

import history

log = logging.getLogger(__name__)


class Power:
    def __init__(self):
        self.clients = set()
        self.workers = set()
        self.stopping = False
        self.operation = None

    async def track(self, function, *args):
        """Track uploads and dictation without cancelling the HTTP/WS handler itself."""
        if self.stopping:
            raise HTTPException(409, "OpenChat is stopping tasks")
        task = asyncio.create_task(function(*args))
        self.workers.add(task)
        try:
            return await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            raise HTTPException(409, "Task stopped") from None
        finally:
            self.workers.discard(task)

    async def stop(self, request_exit=None):
        if self.stopping:
            raise HTTPException(409, "OpenChat is already stopping tasks")
        self.stopping = True
        # Closing the initiating tab must not interrupt server-side cleanup.
        self.operation = asyncio.create_task(self._stop(request_exit))
        return await asyncio.shield(self.operation)

    async def _stop(self, request_exit):
        shutting_down = request_exit is not None
        try:
            runs = list(history.active.values())
            workers = [task for task in self.workers if not task.done()]
            for task in workers:
                task.cancel()
            # Stop microphone capture and queued uploads in idle tabs too.
            notifications = [self._notify(ws, "shutdown" if shutting_down else "stop_all")
                             for ws in list(self.clients)]
            results = await asyncio.gather(
                *(run.cancel() for run in runs), *workers, *notifications, return_exceptions=True)
            failed = any(isinstance(result, Exception) for result in results)
            if failed:
                log.warning("A task failed while stopping OpenChat work")
            if shutting_down:
                request_exit()
            else:
                await asyncio.gather(*(self._notify(run, "stopped") for run in runs))
            return {"shutdown": shutting_down, "tasks": len(runs) + len(workers), "failed": failed}
        finally:
            self.stopping = shutting_down
            self.operation = None

    @staticmethod
    async def _notify(client, kind):
        # A closed or unresponsive tab must not hold other tabs open.
        with suppress(WebSocketDisconnect, RuntimeError, OSError, asyncio.TimeoutError):
            await asyncio.wait_for(client.send_json({"type":kind}), 1)
