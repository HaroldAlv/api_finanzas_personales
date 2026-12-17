from pydantic import BaseModel, ConfigDict
from typing import Optional


class AccountCreate(BaseModel):
    name: str
    type: str = "bank"


class AccountResponse(BaseModel):
    id: int
    name: str
    type: str

    model_config = ConfigDict(from_attributes=True)
