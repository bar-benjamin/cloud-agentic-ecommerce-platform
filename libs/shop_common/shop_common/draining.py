"""Lets clients move away before this process stops.

Clients keep their connections open and reuse them. When a process stops, a request can arrive on
such a connection at the moment it closes, and then it is lost. So Kubernetes announces the stop a
few seconds earlier with a signal. From then on every answer asks the client to connect again, and
the new connection goes to another copy.
"""

import signal

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class DrainingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app
        self._draining = False
        signal.signal(signal.SIGUSR1, self._start)

    def _start(self, *_: object) -> None:
        self._draining = True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_goodbye(message: Message) -> None:
            if self._draining and message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Connection"] = "close"
            await send(message)

        await self._app(scope, receive, send_with_goodbye)
