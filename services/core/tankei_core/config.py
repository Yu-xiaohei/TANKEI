from collections.abc import Mapping
from dataclasses import dataclass, field

HOST = "127.0.0.1"
TEST_DATABASE = "tankei_test"
PRODUCTION_DATABASE = "tankei"
DATABASE = TEST_DATABASE
APP = "tankei_app"
MIGRATOR = "tankei_migrator"


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    port: int
    user: str
    password: str = field(repr=False)
    database: str = DATABASE

    @classmethod
    def read(cls, env: Mapping[str, str], *, migration: bool) -> "Config":
        role = MIGRATOR if migration else APP
        environment = env.get("TANKEI_ENV")
        if environment not in ("test", "production"):
            raise ConfigError
        database = TEST_DATABASE if environment == "test" else PRODUCTION_DATABASE
        required = {
            "TANKEI_ENV": environment, "TANKEI_DB_HOST": HOST,
            "TANKEI_DB_NAME": database, "TANKEI_DB_USER": role,
        }
        # libpq can otherwise inherit a service definition or a different hostaddr.
        if any(k.upper().startswith(("PG", "DATABASE_URL")) for k in env):
            raise ConfigError
        if any(env.get(k) != v for k, v in required.items()):
            raise ConfigError
        port = env.get("TANKEI_DB_PORT", "")
        password = env.get("TANKEI_DB_PASSWORD", "")
        valid_port = (port.isascii() and port.isdigit()
                      and ((environment == "test" and len(port) == 5 and 49152 <= int(port) <= 65535)
                           or (environment == "production" and port == "5432")))
        if not (valid_port and password.strip()):
            raise ConfigError
        return cls(int(port), role, password, database)
