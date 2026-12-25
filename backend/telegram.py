import asyncio
import secrets
import time

import httpx


class Telegram:
    def __init__(self, cfg, current):
        self.token = cfg.telegram_token.get_secret_value()
        self.users = set(cfg.telegram_users)
        self.current = current
        self.queue = asyncio.Queue(maxsize=500)
        self.pending = {}
        self.tasks = []

    def notify(self, message):
        if self.token and self.users and not self.queue.full():
            self.queue.put_nowait(message)

    def start(self):
        if self.token and self.users:
            self.http = httpx.AsyncClient(
                base_url="https://api.telegram.org/bot" + self.token + "/", timeout=35
            )
            self.tasks = [
                asyncio.create_task(self.dispatch()),
                asyncio.create_task(self.poll()),
            ]

    async def stop(self):
        if self.tasks:
            try:
                await asyncio.wait_for(self.queue.join(), 5)
            except TimeoutError:
                pass
            for t in self.tasks:
                t.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
            await self.http.aclose()

    async def send(self, uid, msg):
        for attempt in range(3):
            try:
                result = await self.http.post(
                    "sendMessage", json={"chat_id": uid, "text": msg[:4000]}
                )
                result.raise_for_status()
                return
            except httpx.HTTPError:
                if attempt == 2:
                    engine = self.current()
                    if not engine.store.failed:
                        engine.store.save(
                            engine.mode, engine.state, "Telegram delivery failed"
                        )
                    return
                await asyncio.sleep(2**attempt)

    async def dispatch(self):
        while True:
            msg = await self.queue.get()
            try:
                for uid in self.users:
                    await self.send(uid, msg)
            except httpx.HTTPError:
                pass
            finally:
                self.queue.task_done()

    async def handle(self, msg):
        uid = msg.get("from", {}).get("id")
        if (
            uid not in self.users
            or msg.get("chat", {}).get("id") != uid
            or time.time() - msg.get("date", 0) > 60
        ):
            return
        e = self.current()
        data = e.snapshot()
        command = msg.get("text", "").strip()
        e.store.save(
            e.mode,
            e.state,
            "Telegram request " + str(uid) + " " + command.split(" ")[0][:16]
            if command.split(" ")[0] in ["/pause", "/stop", "/resume", "/confirm"]
            else "Telegram read " + str(uid),
        )
        if command in ("/pause", "/stop", "/resume"):
            code = secrets.token_hex(4)
            self.pending[uid] = (code, time.time() + 45, command[1:], e)
            return f"{e.mode} {command} • /confirm {code}"
        if command.startswith("/confirm "):
            code, end, action, old = self.pending.pop(uid, ("", 0, "", None))
            if (
                time.time() > end
                or old is not e
                or not secrets.compare_digest(code, command[9:])
            ):
                return "Expired or invalid"
            await e.command(action)
            return e.mode + " " + action
        fields = {
            "/status": ["status", "reason", "feed", "scan"],
            "/balance": ["equity", "cash"],
            "/positions": ["positions"],
            "/profit": ["periods", "realized"],
            "/report": ["equity", "periods", "fees", "performance"],
            "/risk": ["exposure", "drawdown", "reason"],
            "/strategies": ["performance"],
        }
        if command not in fields:
            return "Use /status /balance /positions /profit /report /pause /resume /stop /risk /strategies"
        if command == "/risk":
            data["limits"] = e.plan.limits.model_dump()
            fields[command].append("limits")
        if command == "/strategies":
            data["enabled"] = e.plan.strategies
            fields[command].append("enabled")
        return e.mode + "\n" + "\n".join(f"{k}  {data[k]}" for k in fields[command])

    async def poll(self):
        offset = 0
        while True:
            try:
                result = (
                    (
                        await self.http.post(
                            "getUpdates",
                            json=dict(
                                offset=offset, timeout=20, allowed_updates=["message"]
                            ),
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                for update in result["result"]:
                    offset = update["update_id"] + 1
                    msg = update.get("message", {})
                    reply = await self.handle(msg)
                    if reply:
                        await self.send(msg["from"]["id"], reply)
            except Exception:
                await asyncio.sleep(10)
