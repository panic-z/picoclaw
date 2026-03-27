import json
import time
import pytest
from picoclaw.delivery import DeliveryQueue, QueuedDelivery


@pytest.fixture
def queue(tmp_path):
    return DeliveryQueue(tmp_path / "delivery")


def test_enqueue_creates_file_with_correct_content(queue):
    delivery_id = queue.enqueue("cli", "user1", "Hello")
    file_path = queue.queue_dir / f"{delivery_id}.json"
    
    assert file_path.exists()
    
    with open(file_path) as f:
        data = json.load(f)
    
    assert data["id"] == delivery_id
    assert data["channel"] == "cli"
    assert data["to"] == "user1"
    assert data["text"] == "Hello"
    assert data["enqueued_at"] > 0
    assert data["retry_count"] == 0
    assert data["last_error"] is None


def test_queued_delivery_serialization_roundtrip():
    original = QueuedDelivery(
        id="abc123",
        channel="feishu",
        to="user@example.com",
        text="Test message",
        enqueued_at=1234567890.5,
        next_retry_at=1234567900.0,
        retry_count=2,
        last_error="Connection timeout",
    )
    
    data = original.to_dict()
    restored = QueuedDelivery.from_dict(data)
    
    assert restored.id == original.id
    assert restored.channel == original.channel
    assert restored.to == original.to
    assert restored.text == original.text
    assert restored.enqueued_at == original.enqueued_at
    assert restored.next_retry_at == original.next_retry_at
    assert restored.retry_count == original.retry_count
    assert restored.last_error == original.last_error


def test_ack_deletes_file(queue):
    delivery_id = queue.enqueue("cli", "user1", "Hello")
    queue.ack(delivery_id)
    assert not (queue.queue_dir / f"{delivery_id}.json").exists()


def test_load_pending_returns_entries(queue):
    queue.enqueue("cli", "user1", "msg1")
    queue.enqueue("cli", "user2", "msg2")
    pending = queue.load_pending()
    assert len(pending) == 2


def test_load_pending_skips_tmp_files(queue):
    queue.enqueue("cli", "user1", "msg1")
    (queue.queue_dir / ".tmp.999.fake.json").write_text("{}")
    pending = queue.load_pending()
    assert len(pending) == 1


def test_fail_increments_retry(queue):
    delivery_id = queue.enqueue("cli", "user1", "Hello")
    queue.fail(delivery_id, "timeout")
    entry = queue._read_entry(delivery_id)
    assert entry.retry_count == 1
    assert entry.last_error == "timeout"
    assert entry.next_retry_at > time.time()


def test_fail_moves_to_failed_after_max(queue):
    delivery_id = queue.enqueue("cli", "user1", "Hello")
    for i in range(5):
        queue.fail(delivery_id, f"error {i}")
    assert not (queue.queue_dir / f"{delivery_id}.json").exists()
    assert (queue.failed_dir / f"{delivery_id}.json").exists()


# DeliveryRunner tests
from unittest.mock import MagicMock
from picoclaw.delivery import DeliveryRunner


def test_runner_delivers_pending(tmp_path):
    queue = DeliveryQueue(tmp_path / "delivery")
    gateway = MagicMock()
    channel = MagicMock()
    channel.send.return_value = True
    gateway.get_channel.return_value = channel

    runner = DeliveryRunner(queue, gateway)
    queue.enqueue("cli", "user1", "Hello")

    runner._process_pending()

    channel.send.assert_called_once_with("user1", "Hello")
    assert len(queue.load_pending()) == 0


def test_runner_retries_on_failure(tmp_path):
    queue = DeliveryQueue(tmp_path / "delivery")
    gateway = MagicMock()
    channel = MagicMock()
    channel.send.side_effect = Exception("network error")
    gateway.get_channel.return_value = channel

    runner = DeliveryRunner(queue, gateway)
    delivery_id = queue.enqueue("cli", "user1", "Hello")

    runner._process_pending()

    entry = queue._read_entry(delivery_id)
    assert entry.retry_count == 1
    assert entry.last_error == "network error"
