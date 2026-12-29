from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

PayeeKind = Literal["person", "merchant", "own"]


class PayeeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: PayeeKind = "merchant"
    is_loan: bool = False
    default_category_id: Optional[int] = None
    default_auto: bool = False
    notes: Optional[str] = None


class PayeeResponse(BaseModel):
    id: int
    name: str
    kind: str
    is_loan: bool
    default_category_id: Optional[int] = None
    default_auto: bool
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
