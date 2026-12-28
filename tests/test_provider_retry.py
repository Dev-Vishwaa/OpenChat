import asyncio
import unittest
from unittest.mock import patch
from test_chat_runs import ReplacementRuns as Fixture
from test_turn_plan import stream
import agent, history, usage


class ProviderRetry(unittest.IsolatedAsyncioTestCase):
    setUp=Fixture.setUp

    async def test_gateway_and_empty_are_recovered(self):
        failure=RuntimeError("gateway")
        failure.status_code=502
        with patch.object(agent,"RETRY_PAUSE",0):
            for i,first in enumerate([failure,stream("")]):
                self.create.side_effect=[first,stream("Recovered")]
                await agent.process_message("hello",str(i),self.ws)
                item=history.load(str(i))[-1]
                self.assertEqual(item["content"],"Recovered")
                self.assertEqual(item["metrics"]["model_requests"],2)
        self.assertEqual(usage.snapshot()["requests"],4)

    async def test_stall_stops_after_one_retry(self):
        class Hang:
            async def __aiter__(self):
                await asyncio.Event().wait()
                yield None
            async def close(self): pass
        self.create.return_value=Hang()
        with patch.object(agent,"RETRY_PAUSE",0), patch.object(agent,"STREAM_IDLE_SECONDS",.05):
            await agent.process_message("hello","timeout",self.ws)
        self.assertEqual(self.create.await_count,2)
        self.assertIn("stalled",self.ws.send_json.await_args.args[0]["message"])

del Fixture
