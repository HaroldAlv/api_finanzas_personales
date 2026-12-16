from pydantic import BaseModel
from typing import Optional


class CategoryCreate(BaseModel):
    name: str
    description: Optional[str] = None
    type: str = "expense"  # expense | income | transfer


class CategoryResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    type: str = "expense"

    class Config:
        from_attributes = True
