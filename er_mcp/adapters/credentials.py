from dataclasses import dataclass, field


@dataclass(frozen=True)
class EnvAkSkProvider:
    ak: str = field(repr=False)
    sk: str = field(repr=False)
    token: str | None = field(default=None, repr=False)

    def credentials(self) -> tuple[str, str, str | None]:
        return self.ak, self.sk, self.token
