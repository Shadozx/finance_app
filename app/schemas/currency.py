from pydantic import BaseModel, ConfigDict


class CurrencyResponse(BaseModel):
    code: str

    symbol: str

    name: str

    is_active: bool

    decimal_places: int

    model_config = ConfigDict(from_attributes=True)
