import asyncio

import client


def test_package_imports():
    assert client is not None


async def test_asyncio_mode_works():
    await asyncio.sleep(0)
