from collections import OrderedDict
import threading
import time


class ReadCache:
    def __init__(self, limit, ttl):
        self.limit = limit
        self.ttl = ttl
        self._values = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            item = self._values.pop(key, None)
            if item is None or time.monotonic() - item[0] >= self.ttl:
                return None
            self._values[key] = item
            return item[1]

    def put(self, key, value):
        with self._lock:
            self._values[key] = (time.monotonic(), value)
            self._values.move_to_end(key)
            while len(self._values) > self.limit:
                self._values.popitem(last=False)
