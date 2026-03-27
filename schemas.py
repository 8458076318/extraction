"""Pydantic models for freight email extraction."""

from typing import Optional
from pydantic import BaseModel, field_validator


VALID_PRODUCT_LINES = {"pl_sea_import_lcl", "pl_sea_export_lcl"}
VALID_INCOTERMS = {"FOB", "CIF", "CFR", "EXW", "DDP", "DAP", "FCA", "CPT", "CIP", "DPU"}


class EmailInput(BaseModel):
    """Input email structure."""
    id: str
    subject: str
    body: str
    sender_email: str = ""
    to_emails: str = ""
    cc_emails: str = ""


class ExtractionResult(BaseModel):
    """Extracted shipment details from a freight email."""
    id: str
    product_line: Optional[str] = None
    origin_port_code: Optional[str] = None
    origin_port_name: Optional[str] = None
    destination_port_code: Optional[str] = None
    destination_port_name: Optional[str] = None
    incoterm: Optional[str] = None
    cargo_weight_kg: Optional[float] = None
    cargo_cbm: Optional[float] = None
    is_dangerous: bool = False

    @field_validator("product_line")
    @classmethod
    def validate_product_line(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in VALID_PRODUCT_LINES:
            return None
        return v

    @field_validator("incoterm")
    @classmethod
    def validate_incoterm(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.upper().strip()
            if v not in VALID_INCOTERMS:
                return "FOB"
        return v

    @field_validator("cargo_weight_kg", "cargo_cbm")
    @classmethod
    def validate_positive_numeric(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            return None
        if v is not None:
            return round(v, 2)
        return v

    @field_validator("origin_port_code", "destination_port_code")
    @classmethod
    def validate_port_code(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.upper().strip()
            if len(v) != 5:
                return None
        return v
