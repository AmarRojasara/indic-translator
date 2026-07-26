from dataclasses import dataclass, field
from typing import Optional, Literal
import re


@dataclass
class BBoxRelative:
    left: float
    top: float
    width: float
    height: float


@dataclass
class ColumnDef:
    name: str
    x_split_relative: float


@dataclass
class TemplateField:
    field_id: str
    placeholder_text: str
    html_selector: str
    bbox_relative: Optional[BBoxRelative]
    order_index: int
    field_type: Literal["text", "repeating_row"]
    columns: list[ColumnDef] = field(default_factory=list)


@dataclass
class TemplateEntry:
    template_id: str
    name: str
    source_pdf_url: str
    template_html: str
    fields: list[TemplateField]


@dataclass
class ExtractedBlock:
    block_id: str
    text: str
    layout_tag: str
    reading_order: int
    page: int
    bbox_relative: Optional[BBoxRelative] = None


@dataclass
class ExtractionResult:
    job_id: str
    pages_processed: int
    pages_failed: int
    blocks: list[ExtractedBlock]
    partial: bool = False
    extracted_html: str = ''


@dataclass
class MappedField:
    field_id: str
    raw_text: str
    confidence: Literal["high", "medium", "low", "n/a"]
    status: Literal["matched", "left_blank", "low_confidence", "unmatched"]


@dataclass
class MappedRow:
    row_index: int
    description: str
    amount: str
    confidence: Literal["high", "medium", "low", "n/a"]


@dataclass
class MappedRepeatingField:
    field_id: str
    status: str
    rows: list[MappedRow]


MappedFieldResult = MappedField | MappedRepeatingField


@dataclass
class MappingResult:
    template_id: str
    source_language: str
    fields: list[MappedFieldResult]
    unmatched_extracted_blocks: list[ExtractedBlock]


@dataclass
class TranslatedField:
    raw_text: str
    translated_text: str
    skipped: bool
    skip_reason: Optional[str] = None


@dataclass
class TranslatedRow:
    row_index: int
    description: str
    amount: str
    translated_description: str
    confidence: str


@dataclass
class SkipResult:
    skip: bool
    reason: Optional[str] = None


@dataclass
class FieldMatchResult:
    """Result of mapping a single OCR text value to a template placeholder."""
    placeholder: str
    original_text: str
    translated_text: str
    confidence: Literal["high", "medium", "low"]
    match_method: Literal["anchor", "bbox", "content", "order", "sequential"]


@dataclass
class TemplateFieldRegistry:
    """Auto-generated metadata for a single placeholder in a template."""
    placeholder_text: str
    field_id: str
    order_index: int
    html_context: str
    bbox_relative: Optional[BBoxRelative] = None
    anchor_texts: list[str] = field(default_factory=list)
    content_hints: list[str] = field(default_factory=list)
    is_in_table: bool = False
    table_index: int = -1
    row_index: int = -1
    col_index: int = -1


@dataclass
class TemplateRegistry:
    """Auto-generated registry of all placeholders in a template, extracted from DOCX."""
    template_id: str
    template_name: str
    fields: list[TemplateFieldRegistry] = field(default_factory=list)
    total_placeholders: int = 0
    generated_at: float = 0.0
