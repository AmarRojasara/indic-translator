"""
Sarvam Document Intelligence client for OCR/extraction.
Handles the full async job flow: create, upload, poll, download.
Uses the sarvamai SDK's document_intelligence API.
"""
from __future__ import annotations
import time
import json
import zipfile
import tempfile
import os
from typing import Optional
from sarvamai import SarvamAI
from ..config import SARVAM_API_KEY
from ..models.schemas import ExtractedBlock, BBoxRelative, ExtractionResult

client = SarvamAI(api_subscription_key=SARVAM_API_KEY) if SARVAM_API_KEY else None


def _parse_blocks(data: dict) -> list[ExtractedBlock]:
    """Parse extraction JSON into ExtractedBlock list."""
    blocks_raw = []
    if "blocks" in data:
        blocks_raw = data["blocks"]
    elif "pages" in data:
        for page in data["pages"]:
            if "blocks" in page:
                blocks_raw.extend(page["blocks"])

    blocks = []
    for i, b in enumerate(blocks_raw):
        block_id = b.get("block_id") or b.get("id") or f"block_{i}"
        text = b.get("text") or b.get("content") or ""
        layout_tag = b.get("layout_tag") or b.get("type") or "text"
        reading_order = b.get("reading_order", i)
        page = b.get("page", 1)

        bbox = None
        bbox_data = b.get("bbox_relative") or b.get("bounding_box")
        if bbox_data and isinstance(bbox_data, dict):
            try:
                bbox = BBoxRelative(
                    left=float(bbox_data.get("left", 0)),
                    top=float(bbox_data.get("top", 0)),
                    width=float(bbox_data.get("width", 0)),
                    height=float(bbox_data.get("height", 0)),
                )
            except (ValueError, TypeError):
                pass

        blocks.append(ExtractedBlock(
            block_id=block_id,
            text=text,
            layout_tag=layout_tag,
            reading_order=reading_order,
            page=page,
            bbox_relative=bbox,
        ))

    return blocks


def extract_document(file_bytes: bytes, mime_type: str, language: str, job_id: str = "") -> ExtractionResult:
    """Run Sarvam Document Intelligence to extract blocks from a file.

    Uses the sarvamai SDK's document_intelligence API:
      create_job -> upload_file -> start -> wait_until_complete -> download_output
    """
    if not client:
        raise RuntimeError("Sarvam API key not configured")

    # Step 1: Create a digitization job
    try:
        job = client.document_intelligence.create_job(
            language=language,
            output_format="html",
        )
    except Exception as e:
        raise RuntimeError(f"Job creation failed: {e}")

    sarvam_job_id = job.job_id

    # Step 2: Upload the file
    try:
        tmp_dir = tempfile.mkdtemp()
        ext = ".pdf"
        if "png" in mime_type:
            ext = ".png"
        elif "jpeg" in mime_type or "jpg" in mime_type:
            ext = ".jpg"
        elif "zip" in mime_type:
            ext = ".zip"

        tmp_path = os.path.join(tmp_dir, f"upload{ext}")
        with open(tmp_path, "wb") as f:
            f.write(file_bytes)

        job.upload_file(tmp_path)
    except Exception as e:
        raise RuntimeError(f"File upload failed: {e}")
    finally:
        try:
            os.unlink(tmp_path)
            os.rmdir(tmp_dir)
        except Exception:
            pass

    # Step 3: Start the job and wait for completion
    try:
        job.start()
        status = job.wait_until_complete(poll_interval=2.5, timeout=120)
        status_state = status.job_state if hasattr(status, 'job_state') else str(status)
    except Exception as e:
        raise RuntimeError(f"Job processing failed: {e}")

    if status_state not in ('Completed', 'PartiallyCompleted'):
        raise RuntimeError(f"Document intelligence job failed with state: {status_state}")

    # Step 4: Download the output ZIP and extract JSON + HTML
    try:
        output_dir = tempfile.mkdtemp()
        output_zip_path = os.path.join(output_dir, 'output.zip')
        job.download_output(output_zip_path)

        extracted_html = ''
        with zipfile.ZipFile(output_zip_path, 'r') as zf:
            meta_files = [f for f in zf.namelist() if f.endswith('.json')]
            if not meta_files:
                raise RuntimeError("No JSON output found in ZIP")
            with zf.open(meta_files[0]) as jf:
                data = json.load(jf)

            html_files = [f for f in zf.namelist() if f.endswith('.html')]
            if html_files:
                with zf.open(html_files[0]) as hf:
                    extracted_html = hf.read().decode('utf-8')

        blocks = _parse_blocks(data)
        return ExtractionResult(
            job_id=sarvam_job_id,
            pages_processed=1,
            pages_failed=0,
            blocks=blocks,
            partial=(status_state == "PartiallyCompleted"),
            extracted_html=extracted_html,
        )
    except Exception as e:
        raise RuntimeError(f"Download/parse failed: {e}")
    finally:
        try:
            import shutil
            shutil.rmtree(output_dir, ignore_errors=True)
        except Exception:
            pass
