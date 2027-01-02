import argparse
import os
import sys

from . import VERSION
from .config import PRODUCTION_DATABASE, TEST_DATABASE, Config, ConfigError
from .database import MIGRATIONS, DatabaseError, check_ready, migrate


def main():
    parser = argparse.ArgumentParser(prog="tankei_core")
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve").add_argument("--port", default=8000, type=int)
    commands.add_parser("check")
    commands.add_parser("upgrade").add_argument(
        "--target", type=int, choices=range(1, len(MIGRATIONS) + 1), default=len(MIGRATIONS))
    commands.add_parser("downgrade").add_argument(
        "--target", type=int, choices=range(len(MIGRATIONS)), required=True)
    commands.add_parser("rebuild").add_argument(
        "--confirm", required=True, choices=[TEST_DATABASE, PRODUCTION_DATABASE])
    args = parser.parse_args()
    try:
        config = Config.read(os.environ, migration=args.command not in ("serve", "check"))
        if args.command == "serve":
            if not 1024 <= args.port <= 65535 or args.port == config.port:
                raise ConfigError
            from .server import serve
            return serve(config, args.port)
        if args.command == "check":
            revision = check_ready(config)
        else:
            revision = migrate(config, args.command, getattr(args, "target", len(MIGRATIONS)))
        print(f"revision={revision}")
        return 0
    except ConfigError:
        print("TANKEI_CONFIG_INVALID", file=sys.stderr)
        return 2
    except DatabaseError:
        print("TANKEI_DATABASE_NOT_READY", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
