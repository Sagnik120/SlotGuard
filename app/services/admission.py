"""Admission control for registration-opening bursts.

1. Token bucket (Redis + Lua, atomic, uses Redis' own clock so N API replicas share
   one bucket without clock skew). Over budget -> 429 TOO_BUSY + Retry-After.

2. Virtual waiting room (fairness). A client joins and gets a monotonically increasing
   ticket (INCR). An "admitted up to" watermark advances at `admit_per_s`, but never past
   the last issued ticket, so idle time does not bank credit for a later stampede.
   Admission is strictly FIFO by ticket: first come, first served, instead of "whoever
   wins the TCP race on retry #47". An admitted client receives a short-lived HMAC
   token that the booking endpoint verifies statelessly.

Redis down => both gates fail OPEN (logged + counted). Correctness never depended on
them: the exclusion constraint still prevents double-booking, and the bounded DB pool
still sheds load with 429. We trade fairness for availability during the outage.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass

from app import metrics
from app.errors import AdmissionRequired
from app.services.redis_client import RedisGateway

TOKEN_BUCKET_LUA = """
local key   = KEYS[1]
local cap   = tonumber(ARGV[1])
local rate  = tonumber(ARGV[2])
local cost  = tonumber(ARGV[3])
local t     = redis.call('TIME')
local now   = tonumber(t[1]) + tonumber(t[2]) / 1000000
local state = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(state[1]) or cap
local ts     = tonumber(state[2]) or now
tokens = math.min(cap, tokens + math.max(0, now - ts) * rate)
local allowed, retry = 0, 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
else
  retry = (cost - tokens) / rate
end
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('PEXPIRE', key, math.ceil(cap / rate * 1000) + 1000)
return {allowed, tostring(retry), tostring(tokens)}
"""

# Advance the admitted watermark lazily on every read; capped at the last issued ticket.
WATERMARK_LUA = """
local seq_key, adm_key, ts_key = KEYS[1], KEYS[2], KEYS[3]
local rate = tonumber(ARGV[1])
local t   = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local seq = tonumber(redis.call('GET', seq_key) or '0')
local adm = tonumber(redis.call('GET', adm_key) or '0')
local ts  = tonumber(redis.call('GET', ts_key) or tostring(now))
adm = math.min(seq, adm + (now - ts) * rate)
redis.call('SET', adm_key, tostring(adm))
redis.call('SET', ts_key, tostring(now))
return {tostring(adm), tostring(seq)}
"""


@dataclass(slots=True)
class Decision:
    allowed: bool
    retry_after_s: float = 0.0
    degraded: bool = False


class TokenBucket:
    def __init__(self, redis: RedisGateway, capacity: int, refill_per_s: float, key: str = "rl:bookings") -> None:
        self.redis = redis
        self.capacity = capacity
        self.refill = refill_per_s
        self.key = key

    async def take(self, cost: int = 1) -> Decision:
        res = await self.redis.safe(lambda r: r.eval(TOKEN_BUCKET_LUA, 1, self.key, self.capacity, self.refill, cost))
        if res is None:
            metrics.ADMISSION.labels("rate_limit", "fail_open").inc()
            return Decision(True, degraded=True)
        allowed = int(res[0]) == 1
        metrics.ADMISSION.labels("rate_limit", "allow" if allowed else "reject").inc()
        return Decision(allowed, float(res[1]))


@dataclass(slots=True)
class Ticket:
    event: str
    user_id: int
    ticket: int
    position: int
    admitted: bool
    token: str | None = None
    eta_s: float | None = None


class WaitingRoom:
    def __init__(self, redis: RedisGateway, admit_per_s: int, secret: str, token_ttl_s: int = 120) -> None:
        self.redis = redis
        self.rate = admit_per_s
        self.secret = secret.encode()
        self.token_ttl_s = token_ttl_s

    def _k(self, event: str) -> tuple[str, str, str, str]:
        return (f"wr:{event}:seq", f"wr:{event}:admitted", f"wr:{event}:ts", f"wr:{event}:tickets")

    async def join(self, event: str, user_id: int) -> Ticket | None:
        seq_k, _, _, tickets_k = self._k(event)

        async def _join(r):  # one ticket per user per event: re-joining returns your place
            existing = await r.hget(tickets_k, str(user_id))
            if existing is not None:
                return int(existing)
            n = await r.incr(seq_k)
            won = await r.hsetnx(tickets_k, str(user_id), n)
            return n if won else int(await r.hget(tickets_k, str(user_id)))

        n = await self.redis.safe(_join)
        if n is None:
            metrics.ADMISSION.labels("waiting_room", "fail_open").inc()
            return None
        return await self.status(event, user_id, n)

    async def status(self, event: str, user_id: int, ticket: int) -> Ticket | None:
        seq_k, adm_k, ts_k, tickets_k = self._k(event)
        owner = await self.redis.safe(lambda r: r.hget(tickets_k, str(user_id)))
        if owner is None or int(owner) != ticket:
            raise AdmissionRequired("ticket does not belong to this user")
        res = await self.redis.safe(lambda r: r.eval(WATERMARK_LUA, 3, seq_k, adm_k, ts_k, self.rate))
        if res is None:
            return None
        admitted_upto = int(float(res[0]))
        if ticket <= admitted_upto:
            metrics.ADMISSION.labels("waiting_room", "admit").inc()
            return Ticket(event, user_id, ticket, 0, True, self.issue_token(event, user_id, ticket))
        pos = ticket - admitted_upto
        return Ticket(event, user_id, ticket, pos, False, eta_s=round(pos / self.rate, 2))

    # --- stateless admission tokens -----------------------------------------------------
    def issue_token(self, event: str, user_id: int, ticket: int, now: float | None = None) -> str:
        exp = int((now or time.time()) + self.token_ttl_s)
        body = f"{event}.{user_id}.{ticket}.{exp}"
        sig = hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest()[:32]
        return f"{body}.{sig}"

    def verify_token(self, token: str | None, user_id: int, now: float | None = None) -> bool:
        if not token:
            return False
        try:
            event, uid, ticket, exp, sig = token.rsplit(".", 4)
        except ValueError:
            return False
        body = f"{event}.{uid}.{ticket}.{exp}"
        good = hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest()[:32]
        return hmac.compare_digest(good, sig) and uid == str(user_id) and int(exp) >= int(now or time.time())
