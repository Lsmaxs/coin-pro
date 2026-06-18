import asyncio

import aiohttp

from core.utils.log_kit import logger


async def async_retry_getter(func, _max_times=8, _sleep_seconds=3, **kwargs):
    while True:
        try:
            return await func(**kwargs)
        except Exception as e:
            if _max_times == 0:
                logger.error('错误 %s, 剩余 0 次重试机会, 出错函数 %s', repr(e), repr(func))
                raise e

            logger.warning('请求失败 %s, 剩余 %d 次重试机会, %ds 后重试', repr(e), _max_times, _sleep_seconds)
            await asyncio.sleep(_sleep_seconds)
            _max_times -= 1
            _sleep_seconds = min(_sleep_seconds * 2, 60)


def create_aiohttp_session(timeout_sec):
    timeout = aiohttp.ClientTimeout(total=timeout_sec)
    headers = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36'}
    session = aiohttp.ClientSession(timeout=timeout, headers=headers)
    return session



