"""Gives a service its dead letters again. Run it after fixing what broke them.

uv run scripts/replay_dead_letters.py ordering
"""

import argparse
import asyncio

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition

KAFKA = "localhost:9092"


async def replay(service: str) -> int:
    dead_letters = TopicPartition(f"{service}.dead", 0)
    replayed = 0
    async with (
        AIOKafkaProducer(bootstrap_servers=KAFKA, acks="all") as producer,
        # Kafka keeps a message after it is read. The group remembers how far we came last time.
        AIOKafkaConsumer(
            bootstrap_servers=KAFKA,
            group_id=dead_letters.topic,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
        ) as consumer,
    ):
        consumer.assign([dead_letters])
        # Read once, so a message that fails again right away can't keep us here forever.
        end = (await consumer.end_offsets([dead_letters]))[dead_letters]
        while await consumer.position(dead_letters) < end:
            letter = await consumer.getone()
            # The first retry topic belongs to this service alone. The main topic may have other
            # readers, and they have already handled the message.
            await producer.send_and_wait(
                f"{service}.retry.1s", letter.value, headers=list(letter.headers)
            )
            await consumer.commit()
            replayed += 1
    return replayed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", choices=["catalog", "ordering", "payments", "notifications"])
    print(f"Replayed {asyncio.run(replay(parser.parse_args().service))} messages")
