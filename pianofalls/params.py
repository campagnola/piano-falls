from dataclasses import dataclass


@dataclass(frozen=True)
class Param:
    """Describes one tunable parameter, for building an object from config and
    for exposing the value in a ParamsDialog."""
    name: str  # constructor keyword
    key: str  # config key holding the value
    label: str
    minimum: float
    maximum: float
    step: float
    decimals: int = 2
    kind: type = float  # float or int
    tooltip: str = ''
