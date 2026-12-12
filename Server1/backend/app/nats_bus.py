import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional, Sequence


@dataclass(frozen=True)
class JetStreamStreamSpec:
    name: str
    subject: str
    retention: str = "limits"
    storage: str = "file"
    max_age_seconds: float = 7 * 24 * 60 * 60
    duplicate_window_seconds: float = 120.0


@dataclass(frozen=True)
class JetStreamConsumerSpec:
    subject: str
    stream_name: str
    durable_name: str
    queue_group: Optional[str] = None
    ack_wait_seconds: float = 300.0
    max_deliver: int = -1
    max_ack_pending: int = 1024
    deliver_policy: str = "all"


class NatsBus:
    def __init__(self, url: str, *, client_name: str):
        self.url = url
        self._client_name = client_name
        self._conn = None
        self._js = None

    @property
    def is_connected(self) -> bool:
        return bool(self._conn is not None and self._conn.is_connected and self._js is not None)

    async def connect(self):
        try:
            from nats.aio.client import Client as NATSClient
        except ModuleNotFoundError as exc:
            raise RuntimeError("nats-py is required: pip install nats-py") from exc

        conn = NATSClient()
        await conn.connect(servers=[self.url], name=self._client_name)
        self._conn = conn
        self._js = conn.jetstream()

    async def close(self):
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            self._js = None

    async def ensure_streams(self, streams: Sequence[JetStreamStreamSpec]):
        for stream in streams:
            await self.ensure_stream(stream)

    async def ensure_stream(self, stream: JetStreamStreamSpec):
        js = self._require_js()
        try:
            from nats.js import api as js_api
            from nats.js.errors import NotFoundError
        except ModuleNotFoundError as exc:
            raise RuntimeError("nats-py is required: pip install nats-py") from exc

        config = js_api.StreamConfig(
            name=stream.name,
            subjects=[stream.subject],
            retention=self._to_retention_policy(js_api, stream.retention),
            storage=self._to_storage_type(js_api, stream.storage),
            max_age=max(1.0, float(stream.max_age_seconds)),
            duplicate_window=max(0.0, float(stream.duplicate_window_seconds)),
        )

        try:
            await js.stream_info(stream.name)
        except NotFoundError:
            await js.add_stream(config=config)
            return

        await js.update_stream(config=config)

    async def publish_json(
        self,
        subject: str,
        payload: dict,
        *,
        msg_id: Optional[str] = None,
        stream: Optional[str] = None,
    ):
        js = self._require_js()
        data = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        headers = {"Nats-Msg-Id": msg_id} if msg_id else None
        await js.publish(subject=subject, payload=data, stream=stream, headers=headers)

    async def subscribe_core(self, subject: str, callback: Callable[[Any], Awaitable[None]]):
        """Core NATS subscription (NOT JetStream): fire-and-forget, no ack, BROADCAST.

        Every subscriber of the same subject (e.g. several backends) receives ALL messages
        (no queue-group split like a durable consumer). Suitable for non-persistent,
        high-frequency data such as charts where every consumer must see everything.
        Messages published to JetStream also land on the subject, so core subscribers receive them.
        """
        if self._conn is None or not self._conn.is_connected:
            raise RuntimeError("No NATS connection")
        return await self._conn.subscribe(subject, cb=callback)

    async def request_json(self, subject: str, payload: dict, *, timeout: float) -> dict:
        """Core NATS request/reply: sends a synchronous request and returns the JSON reply.

        Used for short-lived, low-latency requests such as previews
        (no JetStream stream required). nats raises TimeoutError if the timeout is exceeded.
        """
        if self._conn is None or not self._conn.is_connected:
            raise RuntimeError("No NATS connection")
        data = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        response = await self._conn.request(subject, data, timeout=timeout)
        return json.loads(response.data.decode("utf-8"))

    async def subscribe(
        self,
        *,
        consumer: JetStreamConsumerSpec,
        callback: Callable[[Any], Awaitable[None]],
    ):
        js = self._require_js()
        try:
            from nats.js import api as js_api
        except ModuleNotFoundError as exc:
            raise RuntimeError("nats-py is required: pip install nats-py") from exc

        max_ack_pending = consumer.max_ack_pending
        if max_ack_pending == 0 or max_ack_pending < -1:
            max_ack_pending = -1

        config = js_api.ConsumerConfig(
            durable_name=consumer.durable_name,
            deliver_policy=self._to_deliver_policy(js_api, consumer.deliver_policy),
            ack_policy=js_api.AckPolicy.EXPLICIT,
            ack_wait=max(1.0, float(consumer.ack_wait_seconds)),
            max_deliver=consumer.max_deliver,
            max_ack_pending=max_ack_pending,
            deliver_group=consumer.queue_group or None,
        )
        return await js.subscribe(
            subject=consumer.subject,
            queue=consumer.queue_group or None,
            cb=callback,
            durable=consumer.durable_name,
            stream=consumer.stream_name,
            config=config,
            manual_ack=True,
        )

    def _require_js(self):
        if self._conn is None or self._js is None:
            raise RuntimeError("No NATS connection")
        return self._js

    @staticmethod
    def _to_retention_policy(js_api, value: str):
        raw = str(value or "").strip().lower()
        if raw == "workqueue":
            return js_api.RetentionPolicy.WORK_QUEUE
        if raw == "interest":
            return js_api.RetentionPolicy.INTEREST
        return js_api.RetentionPolicy.LIMITS

    @staticmethod
    def _to_storage_type(js_api, value: str):
        raw = str(value or "").strip().lower()
        if raw == "memory":
            return js_api.StorageType.MEMORY
        return js_api.StorageType.FILE

    @staticmethod
    def _to_deliver_policy(js_api, value: str):
        raw = str(value or "").strip().lower()
        if raw == "last":
            return js_api.DeliverPolicy.LAST
        if raw == "new":
            return js_api.DeliverPolicy.NEW
        return js_api.DeliverPolicy.ALL
