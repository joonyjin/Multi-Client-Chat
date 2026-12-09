# ADR 0002: Handling Slow Clients When Broadcasting

Status: Accepted
Date: 2026-12-09
Related: MCS-3, docs/protocol.md, FR-3, NFR-3

## Context

When a message is broadcast to a room, the server sends it to every member. A client that reads slowly (or not at all) must not delay delivery to the other members, and it must not make the server's memory grow without limit.

In asyncio, `StreamWriter.write()` only puts data into a buffer and returns immediately. `await writer.drain()` waits until the buffer has been flushed enough, which can take arbitrarily long for a slow peer. If unsent data keeps accumulating for a client that never reads, the buffer grows indefinitely.

## Options Considered

1. **`await drain()` for every receiver.** Simple, but the broadcast loop waits for each slow client in turn, so one slow client delays everyone behind it in the loop.
2. **One outgoing queue and one sender task per client.** The broadcast loop only puts messages into queues. Gives a clear place for backpressure and per-client policies, but needs extra tasks, a shutdown procedure that flushes queues before closing, and more code to test.
3. **Non-blocking `write()` plus a limit on unsent data.** The broadcast loop never waits. Before each write, the server checks `transport.get_write_buffer_size()`. If it exceeds a limit, the client is disconnected with `transport.abort()`.

## Decision

Use option 3. `MAX_WRITE_BUFFER` is 256 KB.

### Why 256 KB

- The maximum message size is 8192 bytes (ADR 0001), so 256 KB holds about 32 maximum-size messages. Realistic chat messages are much smaller, so a normal client would have to fall far behind to reach the limit.
- Data first fills the kernel socket buffers and asyncio's own write threshold before the user-space buffer starts to grow, so the limit only applies to clients that are already stalled.
- The worst case memory use is bounded: 500 stalled clients at the limit would hold about 125 MB, and this only happens if every client is stalled at once.

## Consequences

- One slow or stuck client can never delay delivery to others, and its memory use is bounded (NFR-3).
- Handlers and sending functions contain no `await`, so they are plain functions. No other coroutine runs in the middle of a state change, which keeps room and nickname state consistent.
- The limit is checked before each write, so a buffer can exceed it by at most one message (8192 bytes).
- A dropped client receives no error message, because its buffer is already full. It sees the connection close, and the server logs a warning.
- `abort()` is used instead of `close()`. `close()` would wait to flush data that a stuck peer never reads.
- Messages to a client keep their order, but there is no delivery guarantee: a dropped client misses everything sent after the drop.
- The behavior is covered by a unit test with a mock transport. A real-socket test would need several megabytes of traffic and is unreliable, so it is left to the load test (NFR-1, NFR-2).

## Revisit When

- Per-client backpressure, message priorities, or delivery metrics are needed.
- Messages must be kept for clients that reconnect.
- Load tests show that 256 KB is too strict or too loose.

In those cases, switch to option 2 (per-client queue and sender task). That would be recorded in a new ADR.
