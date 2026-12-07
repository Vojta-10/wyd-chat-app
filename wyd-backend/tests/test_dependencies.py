from types import SimpleNamespace
from typing import cast

from fastapi import Request
from pytest import raises

from app.dependencies import get_db_session


class GeneratorErrorTestException(Exception):
    pass


class FakeSession:
    def __init__(self) -> None:
        self.method_calls: list[str] = []

    async def commit(self) -> None:
        self.method_calls.append("commit")

    async def rollback(self) -> None:
        self.method_calls.append("rollback")

    async def close(self) -> None:
        self.method_calls.append("close")


fake_request = SimpleNamespace(
    app=SimpleNamespace(state=SimpleNamespace(session_factory=FakeSession))
)


async def test_dependencies_success_path() -> None:
    generator = get_db_session(cast(Request, fake_request))
    value = await anext(generator)
    assert isinstance(value, FakeSession)
    assert value.method_calls == []
    with raises(StopAsyncIteration):
        await anext(generator)
    assert value.method_calls == ["commit", "close"]


async def test_dependencies_error_path() -> None:
    generator = get_db_session(cast(Request, fake_request))
    value = await anext(generator)
    assert isinstance(value, FakeSession)
    assert value.method_calls == []
    with raises(GeneratorErrorTestException):
        await generator.athrow(GeneratorErrorTestException())
    assert value.method_calls == ["rollback", "close"]
