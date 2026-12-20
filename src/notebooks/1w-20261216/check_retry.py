"""验证 D5-S4 的重试逻辑。

不调用真实模型：用假的 client 固定返回，观察：
1. 第一次失败、第二次成功 -> 只打 1 条 warning
2. 两次都失败 -> 打 2 条 warning，接口返回 502
3. 第一次就成功 -> 0 条 warning，只调 1 次模型
"""

import asyncio
import logging
from types import SimpleNamespace

from fastapi import HTTPException

import src.api.main as main


class FakeCompletions:
    def __init__(self, contents: list[str]):
        self._contents = list(contents)
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        content = self._contents.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


class FakeClient:
    def __init__(self, contents: list[str]):
        self.chat = SimpleNamespace(completions=FakeCompletions(contents))


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


INVALID = '{"name":"张三","skills":["Python"],"years_of_experience":5}'
VALID = '{"name":"张三","skills":["Python"],"years":5}'


async def main_test():
    logger = logging.getLogger("agent_lab")
    logger.setLevel(logging.WARNING)
    capture = Capture()
    logger.addHandler(capture)

    original_client = main.client
    try:
        # 场景 1：第一次失败，第二次成功
        capture.messages.clear()
        fake = FakeClient([INVALID, VALID])
        main.client = fake
        info = await main.extract_resume("测试")
        assert info.years == 5
        assert fake.chat.completions.calls == 2
        assert len(capture.messages) == 1
        print("[PASS] 首败再成功: calls=2, warnings=1, years=5")

        # 场景 2：两次都失败
        capture.messages.clear()
        fake = FakeClient([INVALID, INVALID])
        main.client = fake
        try:
            await main.extract_resume("测试")
            raise AssertionError("应该抛 502")
        except HTTPException as e:
            assert e.status_code == 502
        assert fake.chat.completions.calls == 2
        assert len(capture.messages) == 2
        print("[PASS] 两次都失败: calls=2, warnings=2, status=502")

        # 场景 3：第一次就成功
        capture.messages.clear()
        fake = FakeClient([VALID])
        main.client = fake
        await main.extract_resume("测试")
        assert fake.chat.completions.calls == 1
        assert len(capture.messages) == 0
        print("[PASS] 一次成功: calls=1, warnings=0")
    finally:
        main.client = original_client


asyncio.run(main_test())
