# Live updates

The service list, followed logs and failure notifications are driven by streams that start in
systemd's D-Bus signals (or `journalctl --follow`), pass through the backend as async
iterators, and reach clients as Server-Sent Events. Remote streams take the same path, with
the agent and the SSH channel in the middle.

```mermaid
flowchart LR
    S["systemd signals<br/>PropertiesChanged, UnitNew, UnitRemoved,<br/>UnitFilesChanged, Reloading"] --> W["DbusSystemdAdapter.watch_services<br/>debounce, GetUnit + GetAll"]
    W --> SM["ServiceManager.watch_services"]
    SM --> SSE["backend/api/sse.py<br/>GET /api/events"]
    SM -.->|"on a remote host"| AG["agent: stream.services<br/>sends event messages"]
    AG -.-> CH["AgentChannel to RemoteStream"]
    CH -.-> RMW["RemoteManager.watch_services"]
    RMW -.-> SSE2["GET /api/remote/ID/events"]
    SSE --> ES["api_client EventStream"]
    SSE2 --> ES
    ES --> SW["GUI StreamWorker"]
    SW --> MW["MainWindow and ServiceWatchMonitor"]
```

## Watching systemd

`DbusSystemdAdapter.watch_services(scope)`:

1. Adds match rules on the bus for systemd's `PropertiesChanged` (unit objects), `UnitNew`,
   `UnitRemoved`, `UnitFilesChanged` and `Reloading`, and calls `Subscribe`.
   Subscriptions are reference-counted per bus, so concurrent watchers share one.
2. Yields `ready` once the subscription is in place.
3. Collects changed unit paths and debounces bursts (0.15 s; a restart emits several
   signals) into one update per unit. Each unit's state is read with `GetUnit` plus `GetAll`,
   never `LoadUnit`, which would interfere with systemd's unit garbage collection.
4. Yields `changed` (with the new `Service`), `removed`, or `resync` for bulk changes
   (`UnitFilesChanged`, the end of a daemon reload). After `resync` clients re-list.
5. Removes its match rules and unsubscribes when the consumer closes the iterator.

## Following logs

`follow_service_logs(name, lines, scope)` runs `journalctl -u NAME` (system) or
`--user-unit NAME` (user) with `-n LINES --follow`, yields `""` once the process has started
(the "ready" item), then each line. Closing the iterator terminates the process. On a remote
host in an administrator session, system logs are followed by the root agent, which can read
the whole journal.

## The "first item means ready" convention

`ServiceManager.watch_services` / `follow_service_logs` and their `RemoteManager` equivalents
are async iterators whose **first item means the stream is set up**. `backend/api/sse.py`
relies on this:

- `prime()` awaits the first item *inside the route*, before the response starts. If setting
  up fails (unknown unit, permission, SSH failure), the exception propagates to the normal
  exception handlers and the client gets a proper HTTP error status.
- Only then does it return a `StreamingResponse` that sends the first event (`ready`) and
  pumps the rest.
- While idle it sends a `: keepalive` comment every 15 s, so proxies and clients can detect
  dead connections. Headers disable caching and proxy buffering (`X-Accel-Buffering: no`).
- The stream ends with `end`, or with `error` carrying `{"error", "message"}` (never a
  traceback). When the client disconnects, the iterator is closed, which cancels the D-Bus
  watch, the `journalctl` process, or the remote stream.

Event names and payloads are in the [REST API reference](../reference/rest-api.md#server-sent-events).

## Remote streams

On a remote host the agent runs the same iterators. `stream.services` and `stream.logs`
requests answer `{"stream": <id>}` and then send `event` messages. `AgentChannel` routes them
to a `RemoteStream`, which `RemoteManager` wraps in the same iterator interface, so the SSE
layer doesn't know the difference. Closing it sends `cancel`. Streams share the SSH channel
with normal requests.

## Clients

`ServiceDeckClient.watch_services(scope, device_id)` and `follow_logs(name, ...)` return an
`api_client.streaming.EventStream`. It's an iterator of parsed events that can be closed
from another thread, which the GUI uses to stop a stream. The async client has no streaming
methods yet.

In the GUI:
- `gui/workers/stream_worker.StreamWorker` runs each stream on its own daemon thread (not the
  thread pool, so long-lived streams never take pool slots) and emits Qt signals carrying a
  token, so events from a stale stream are ignored after a switch.
- `MainWindow` keeps one stream for the (host, scope) on screen. It applies `changed`
  and `removed` to `ServiceTableModel` in place (`apply_service_change`), and on `ready` or
  `resync` re-lists after 300 ms and merges (`merge_services`). It reconnects with backoff
  (2, 5, 10, 30, 60 s).
- `gui/watch_monitor.ServiceWatchMonitor` keeps an extra stream per (host, scope) that has
  watched services and emits `service_failed` on a transition into `failed`. See
  [Desktop app](gui.md#watch-monitor-and-notifications).
- The Logs tab follows `follow_logs` and falls back to polling if the stream fails.

The CLI uses the same client for `servicedeck logs -f`.
