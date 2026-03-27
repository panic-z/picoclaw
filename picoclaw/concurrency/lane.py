import atexit
import threading
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable


class LaneQueue:
    _shared_executor: ThreadPoolExecutor | None = None
    _executor_lock = threading.Lock()

    @classmethod
    def resize_shared_executor(cls, max_workers: int) -> None:
        """Resize the shared thread pool. Call once after all lane concurrencies are set."""
        with cls._executor_lock:
            old = cls._shared_executor
            cls._shared_executor = ThreadPoolExecutor(
                max_workers=max_workers, thread_name_prefix="lane"
            )
            # Ensure the new executor is cleaned up at exit.
            atexit.register(cls._shutdown_executor)
            if old is not None:
                old.shutdown(wait=False, cancel_futures=False)

    @classmethod
    def _get_executor(cls) -> ThreadPoolExecutor:
        with cls._executor_lock:
            if cls._shared_executor is None:
                cls._shared_executor = ThreadPoolExecutor(max_workers=32, thread_name_prefix="lane")
                atexit.register(cls._shutdown_executor)
            return cls._shared_executor

    @classmethod
    def _shutdown_executor(cls) -> None:
        with cls._executor_lock:
            if cls._shared_executor is not None:
                cls._shared_executor.shutdown(wait=True, cancel_futures=False)
                cls._shared_executor = None

    def __init__(self, name: str, max_concurrency: int = 1):
        self.name = name
        self.max_concurrency = max(1, max_concurrency)
        self._deque: deque[tuple[Callable, Future, int]] = deque()
        self._condition = threading.Condition()
        self._active_count = 0
        self._generation = 0

    def enqueue(self, fn: Callable, generation: int | None = None) -> Future:
        future = Future()
        with self._condition:
            gen = generation if generation is not None else self._generation
            self._deque.append((fn, future, gen))
            self._pump()
        return future

    def set_max_concurrency(self, max_concurrency: int) -> None:
        with self._condition:
            self.max_concurrency = max(1, max_concurrency)
            self._pump()

    def increment_generation(self) -> None:
        with self._condition:
            self._generation += 1

    def _pump(self):
        while self._active_count < self.max_concurrency and self._deque:
            fn, future, gen = self._deque.popleft()
            self._active_count += 1
            self._get_executor().submit(self._run_task, fn, future, gen)

    def _run_task(self, fn: Callable, future: Future, gen: int):
        try:
            result = fn()
            future.set_result(result)
        except Exception as e:
            future.set_exception(e)
        finally:
            self._task_done(gen)

    def _task_done(self, gen: int):
        with self._condition:
            self._active_count -= 1
            if gen == self._generation:
                self._pump()
            self._condition.notify_all()

    def stats(self) -> dict:
        with self._condition:
            return {
                "name": self.name,
                "active": self._active_count,
                "queued": len(self._deque),
                "max": self.max_concurrency,
                "generation": self._generation,
            }
