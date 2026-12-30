"""Manage API keys: python -m app.keys create alice --plan pro"""

import argparse

import redis

from app.auth import ApiKeys
from app.plans import PLANS
from app.settings import settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.keys")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create", help="make a new key and print it once")
    create.add_argument("name")
    create.add_argument("--plan", choices=PLANS, default="free")

    revoke = commands.add_parser("revoke", help="stop a key from working")
    revoke.add_argument("key")

    args = parser.parse_args()
    api_keys = ApiKeys(redis.Redis.from_url(settings.redis_url, decode_responses=True))

    if args.command == "create":
        print(api_keys.create(args.name, args.plan))
    elif api_keys.revoke(args.key):
        print("Key revoked")
    else:
        parser.exit(1, "No such key\n")


if __name__ == "__main__":
    main()
