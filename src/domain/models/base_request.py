from dataclasses import asdict, dataclass


@dataclass
class BaseRequest:
    """Base dos DTOs de requisicao do CollectSys (os campos ficam nas subclasses)."""

    def to_dict(self) -> dict:
        return asdict(self)
