"""Run only in an explicitly approved, disposable Linux VM."""
import asyncio
import logging
import os
import sys

from .client import ConfigurationError, Collector, make_client, load_enrollment


# Check enrollment before starting the loop. The context closes the HTTP connection on exit.
async def run():
    host, token = load_enrollment(os.environ)
    async with make_client() as client:
        collector = Collector(host, token, client)
        await collector.run()


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # Never enable HTTP library wire/debug logging in the lab.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    try:
        asyncio.run(run())
    except (ConfigurationError, OSError, KeyError, ValueError):
        logging.error('{"event":"collector_stopped","reason":"configuration_error"}')
        return 2
    except KeyboardInterrupt:
        return 0
    except Exception:
        # Do not log exception text, paths, request headers or payloads.
        logging.error('{"event":"collector_stopped","reason":"unexpected_error"}')
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
