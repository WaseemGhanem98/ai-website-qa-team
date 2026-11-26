"""Run the shop benchmark and its admin (reset) app on two loopback ports.

uv run python -m scripts.run_shop --port 8001 --admin-port 8002
BENCHMARK_DEFECTS=cart.total_ignores_quantity uv run python -m scripts.run_shop
"""

import argparse
import asyncio

import uvicorn

from benchmark.shop.app import create_shop, defects_from_env


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--admin-port", type=int, default=8002)
    args = parser.parse_args()
    if args.port == args.admin_port:
        parser.error("the admin port must differ from the shop port")
    shop = create_shop(defects_from_env())
    servers = [
        uvicorn.Server(uvicorn.Config(shop.app, host="127.0.0.1", port=args.port)),
        uvicorn.Server(uvicorn.Config(shop.admin, host="127.0.0.1", port=args.admin_port)),
    ]
    print(f"shop http://127.0.0.1:{args.port}  admin http://127.0.0.1:{args.admin_port}")
    print(f"active defects: {len(shop.defects)} (names withheld)")
    await asyncio.gather(*(server.serve() for server in servers))


if __name__ == "__main__":
    asyncio.run(main())
