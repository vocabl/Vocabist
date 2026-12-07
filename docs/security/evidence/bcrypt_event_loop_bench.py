"""SEC-05 benchmark. Run from backend/:  python ../docs/security/evidence/bcrypt_event_loop_bench.py

Compares, on this machine, N concurrent password checks done
  BEFORE: inline on the event loop (how server.py called bcrypt before the fix), and
  AFTER : passwords.verify_password_async (worker threads, semaphore of 2).
While they run, a ticker task stands in for "unrelated API requests" and records the longest
time the event loop was unavailable. Also reports per-login latency under concurrency.
Local only: no network, no database, no secrets (throwaway hash of a throwaway string)."""
import asyncio, statistics, sys, time
sys.path.insert(0, ".")
from passwords import hash_password, verify_password, verify_password_async

N = 8
H = hash_password("benchmark-only-1")


async def measure(label, make_task):
    gaps, stop = [], False

    async def ticker():
        last = time.perf_counter()
        while not stop:
            await asyncio.sleep(0.005)
            now = time.perf_counter(); gaps.append(now - last); last = now
    t = asyncio.create_task(ticker())
    await asyncio.sleep(0.05)
    lat = []

    async def one():
        t0 = time.perf_counter()
        await make_task()
        lat.append(time.perf_counter() - t0)
    t0 = time.perf_counter()
    await asyncio.gather(*[one() for _ in range(N)])
    total = time.perf_counter() - t0
    stop = True; await t
    print(f"{label:7} {N} concurrent logins: total {total*1000:6.0f} ms | median login {statistics.median(lat)*1000:6.0f} ms"
          f" | p-max {max(lat)*1000:6.0f} ms | LONGEST EVENT-LOOP STALL {max(gaps)*1000:6.0f} ms")


async def inline():
    verify_password("wrong-guess", H)          # old call pattern: blocks the loop


async def threaded():
    await verify_password_async("wrong-guess", H)


async def main():
    await measure("BEFORE", inline)
    await measure("AFTER", threaded)

asyncio.run(main())
