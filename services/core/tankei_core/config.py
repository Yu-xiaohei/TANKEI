from collections.abc import Mapping
from dataclasses import dataclass, field

HOST = "127.0.0.1"
DATABASE = "tankei_test"
APP = "tankei_app"
MIGRATOR = "tankei_migrator"


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    port: int
    user: str
    password: str = field(repr=False)

    @classmethod
    def read(cls, env: Mapping[str, str], *, migration: bool) -> "Config":
        role = MIGRATOR if migration else APP
        required = {
            "TANKEI_ENV": "test", "TANKEI_DB_HOST": HOST,
            "TANKEI_DB_NAME": DATABASE, "TANKEI_DB_USER": role,
        }
        # libpq can otherwise inherit a service definition or a different hostaddr.
        if any(k.upper().startswith(("PG", "DATABASE_URL")) for k in env):
            raise ConfigError
        if any(env.get(k) != v for k, v in required.items()):
            raise ConfigError
        port = env.get("TANKEI_DB_PORT", "")
        password = env.get("TANKEI_DB_PASSWORD", "")
        if not (len(port) == 5 and port.isascii() and port.isdigit()
                and 49152 <= int(port) <= 65535 and password.strip()):
            raise ConfigError
        return cls(int(port), role, password)
