from queue import Queue, Empty
from threading import Thread, Lock

from picoclaw.channels.base import Channel, InboundMessage


class ChannelManager:
    def __init__(self):
        self._lock = Lock()
        self._channels: dict[str, Channel] = {}
        self._message_queue: Queue[InboundMessage] = Queue()
        self._threads: list[Thread] = []
        self._running = False

    def register(self, channel: Channel) -> None:
        with self._lock:
            self._channels[channel.name] = channel

    def get(self, name: str) -> Channel | None:
        with self._lock:
            return self._channels.get(name)

    def start_all(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            for channel in self._channels.values():
                channel.start()
                thread = Thread(
                    target=self._channel_loop,
                    args=(channel,),
                    daemon=True,
                )
                thread.start()
                self._threads.append(thread)

    def _channel_loop(self, channel: Channel) -> None:
        while self._running:
            try:
                msg = channel.receive()
                if msg is None:
                    continue
                self._message_queue.put(msg)
            except Exception:
                break

    def receive(self) -> InboundMessage | None:
        try:
            return self._message_queue.get(timeout=1.0)
        except Empty:
            return None

    def stop_all(self) -> None:
        with self._lock:
            self._running = False
            for channel in self._channels.values():
                channel.stop()
            self._threads.clear()
