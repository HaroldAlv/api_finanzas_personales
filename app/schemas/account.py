from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict


class AccountType(str, Enum):
    bank = "bank"
    digital_wallet = "digital_wallet"
    cash = "cash"


class AccountCreate(BaseModel):
    name: str
    type: AccountType = AccountType.bank


class AccountResponse(BaseModel):
    id: int
    name: str
    type: str

    model_config = ConfigDict(from_attributes=True)
