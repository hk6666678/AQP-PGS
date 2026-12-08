"""Read the active sheet of an uploaded Excel workbook."""
import io
from collections.abc import Iterator
from contextlib import closing, contextmanager
from typing import Any
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from fastapi import HTTPException
from openpyxl import load_workbook


@contextmanager
def excel_rows(raw: bytes) -> Iterator[Iterator[tuple[Any, ...]]]:
    try:
        with closing(load_workbook(io.BytesIO(raw), read_only=True, data_only=True)) as book:
            yield book.active.iter_rows(values_only=True) if book.active else iter(())
    except (BadZipFile, KeyError, OSError, ParseError, ValueError) as exc:
        raise HTTPException(422, "Excel 工作簿无效，请检查文件后重试") from exc
