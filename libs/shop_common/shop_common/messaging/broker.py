"""Kafka publishing and consuming.

Every message type has its own topic, and a service reads its topics as one consumer group. Kafka
has no delayed delivery, so a failed message moves through the service's retry topics, where it
waits longer each time. After the last one, or when it can never succeed, it moves to the
service's dead-letter topic.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass
from functools import partial
from itertools import pairwise
from typing import Any, Self
from uuid import UUID

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, ConsumerRecord
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from aiokafka.errors import NoError, TopicAlreadyExistsError, for_code

from shop_common.messaging.contracts import Message
from shop_common.observability import correlation_id

logger = logging.getLogger(__name__)

RETRY_DELAYS_SECONDS = (1, 5, 30, 120, 600)
# The most instances of one service that can read a topic at the same time.
_PARTITIONS = 3
_PUBLISH_TIMEOUT_SECONDS = 5
_HANDLE_TIMEOUT_SECONDS = 300
_SHUTDOWN_TIMEOUT_SECONDS = 20
_RESTART_SECONDS = 1


@dataclass(frozen=True, slots=True)
class OutgoingMessage:
    id: UUID
    type: str
    body: str
    correlation_id: str


type Handler[M: Message] = Callable[[UUID, M], Awaitable[None]]


class MalformedMessage(Exception):
    """Retrying can't help, so the message goes straight to the dead-letter topic."""


class Handlers:
    """Maps message types to handlers and keeps each pair's types in line."""

    def __init__(self) -> None:
        self._by_type: dict[str, tuple[type[Message], Handler[Any]]] = {}

    def on[M: Message](self, contract: type[M], handler: Handler[M]) -> Self:
        self._by_type[contract.type] = (contract, handler)
        return self

    @property
    def types(self) -> list[str]:
        return list(self._by_type)

    def parse(self, incoming: ConsumerRecord) -> Callable[[], Awaitable[None]]:
        """Returns the call to make, or raises MalformedMessage."""
        headers = dict(incoming.headers)
        try:
            message_id = UUID(headers["message_id"].decode())
            contract, handler = self._by_type[headers["type"].decode()]
            message = contract.model_validate_json(incoming.value)
        except (KeyError, ValueError) as error:
            raise MalformedMessage(f"Cannot read a message from {incoming.topic}") from error
        return partial(handler, message_id, message)


class Broker:
    def __init__(self, servers: str, publishes: Sequence[type[Message]] = ()) -> None:
        self._servers = servers
        self._topics = [message.type for message in publishes]
        # "all" means a send returns only after Kafka has stored the message.
        self._producer = AIOKafkaProducer(
            bootstrap_servers=servers,
            acks="all",
            request_timeout_ms=_PUBLISH_TIMEOUT_SECONDS * 1000,
        )

    async def __aenter__(self) -> Self:
        # Created here and not by the reader, so we can publish before anyone reads.
        await create_topics(self._servers, [_topic(name) for name in self._topics])
        await self._producer.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._producer.stop()

    async def publish(self, message: OutgoingMessage) -> None:
        await self._producer.send_and_wait(
            message.type,
            message.body.encode(),
            headers=[
                ("message_id", str(message.id).encode()),
                # A retry topic holds several types, so the topic alone doesn't tell.
                ("type", message.type.encode()),
                ("correlation_id", message.correlation_id.encode()),
            ],
        )

    def consumer(self, group: str, handlers: Handlers) -> "Consumer":
        return Consumer(self._servers, self._producer, group, handlers)


def _topic(name: str) -> NewTopic:
    return NewTopic(name, _PARTITIONS, replication_factor=1)


async def create_topics(servers: str, topics: list[NewTopic]) -> None:
    """Topics that already exist stay as they are."""
    admin = AIOKafkaAdminClient(bootstrap_servers=servers)
    await admin.start()
    try:
        response = await admin.create_topics(topics)
    finally:
        await admin.close()
    for topic, code, _ in response.topic_errors:
        if code not in (NoError.errno, TopicAlreadyExistsError.errno):
            raise for_code(code)(f"Could not create topic {topic}")


class Consumer:
    """Reads the main topics and each retry topic in a background task of its own.

    One slow or waiting message therefore never holds up the topics behind it. Each task handles
    one message at a time.
    """

    def __init__(
        self, servers: str, producer: AIOKafkaProducer, group: str, handlers: Handlers
    ) -> None:
        self._servers = servers
        self._producer = producer
        self._group = group
        self._handlers = handlers
        self._retry_topics = [f"{group}.retry.{delay}s" for delay in RETRY_DELAYS_SECONDS]
        self._dead_letter_topic = f"{group}.dead"
        self._readers: list[asyncio.Task[None]] = []
        self._in_flight: set[asyncio.Task[None]] = set()

    async def __aenter__(self) -> Self:
        # Kafka deletes messages after a week. Dead letters stay until someone looks at them.
        dead_letters = NewTopic(self._dead_letter_topic, 1, 1, topic_configs={"retention.ms": "-1"})
        names = [*self._handlers.types, *self._retry_topics]
        await create_topics(self._servers, [*(_topic(name) for name in names), dead_letters])
        steps = [*self._retry_topics, self._dead_letter_topic]
        self._start_reading(self._group, self._handlers.types, delay=0, next_topic=steps[0])
        for delay, (topic, next_topic) in zip(RETRY_DELAYS_SECONDS, pairwise(steps), strict=True):
            self._start_reading(topic, [topic], delay, next_topic)
        return self

    async def __aexit__(self, *_: object) -> None:
        """Stops taking new messages, then lets the current ones finish."""
        for reader in self._readers:
            reader.cancel()
        await asyncio.gather(*self._readers, return_exceptions=True)
        if self._in_flight:
            await asyncio.wait(self._in_flight, timeout=_SHUTDOWN_TIMEOUT_SECONDS)

    def _start_reading(self, group: str, topics: list[str], delay: int, next_topic: str) -> None:
        self._readers.append(asyncio.create_task(self._read(group, topics, delay, next_topic)))

    async def _read(self, group: str, topics: list[str], delay: int, next_topic: str) -> None:
        """Handles messages once they are ``delay`` seconds old. Failures go to ``next_topic``."""
        while True:
            try:
                async with AIOKafkaConsumer(
                    *topics,
                    bootstrap_servers=self._servers,
                    group_id=group,
                    enable_auto_commit=False,
                    # A new group starts with the oldest message, not with the next one.
                    auto_offset_reset="earliest",
                    # Kafka gives our partitions away when we are silent for longer than this.
                    max_poll_interval_ms=(delay + _HANDLE_TIMEOUT_SECONDS) * 1000,
                ) as consumer:
                    async for incoming in consumer:
                        await asyncio.sleep(incoming.timestamp / 1000 + delay - time.time())
                        await self._finish(self._handle(incoming, next_topic))
                        # Commit last. A crash before this line means a redelivery, never a
                        # lost message.
                        await consumer.commit()
            except Exception:
                logger.exception("Reading %s failed, starting again", ", ".join(topics))
                await asyncio.sleep(_RESTART_SECONDS)

    async def _finish(self, work: Coroutine[Any, Any, None]) -> None:
        """Waits for the work. Cancelling the reader doesn't cancel the work."""
        task = asyncio.create_task(work)
        self._in_flight.add(task)
        task.add_done_callback(self._in_flight.discard)
        await asyncio.shield(task)

    async def _handle(self, incoming: ConsumerRecord, next_topic: str) -> None:
        # Runs in a task of its own, so the id is gone when the task ends.
        correlation_id.set(dict(incoming.headers).get("correlation_id", b"-").decode())
        try:
            handle = self._handlers.parse(incoming)
            await handle()
        except MalformedMessage:
            logger.exception("Message can never succeed")
            await self._forward(incoming, self._dead_letter_topic)
        except Exception:
            logger.exception("Message from %s failed", incoming.topic)
            await self._forward(incoming, next_topic)

    async def _forward(self, incoming: ConsumerRecord, topic: str) -> None:
        await self._producer.send_and_wait(topic, incoming.value, headers=list(incoming.headers))
        dead = int(topic == self._dead_letter_topic)
        logger.warning("Moved the message to %s", topic, extra={"facts": {"dead_letters": dead}})
