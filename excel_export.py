"""
excel_export.py
----------------
Превращает данные из storage.py (длинный формат: одна строка = одно
поле одного банка за один месяц) в привычную "широкую" таблицу для
Excel/CSV: одна строка = один банк за один месяц, а все 15-20
показателей — отдельные колонки.

Это НЕ тот финальный экспорт "по шаблону руководства" (тот всё ещё
ждёт шаблон от банка). Это самостоятельный, универсальный экспорт —
то, чем сможет пользоваться человек, далёкий от IT: выбрал период(ы),
нажал кнопку, получил файл.
"""

import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

from storage import StoredFieldRow


def _prettify_field_label(field_key: str) -> str:
    """
    Превращает ключ поля вида 'итого_активы' в читаемую подпись
    'Итого активы' — просто заменяет подчёркивания на пробелы и
    делает первую букву заглавной. Не идеально красиво для всех
    случаев, но не требует поддержки отдельного словаря "заголовков"
    и всегда синхронно с реальными ключами схемы.
    """
    words = field_key.replace("_", " ")
    return words[0].upper() + words[1:] if words else words


def pivot_rows(rows: list[StoredFieldRow]) -> tuple[list[str], list[dict]]:
    """
    Превращает список StoredFieldRow (длинный формат) в широкий формат.

    Возвращает:
        field_keys — список уникальных ключей полей, в порядке первого
                     появления (станут колонками после "Банк/Год/Месяц")
        pivoted    — список словарей, один на (банк, год, месяц):
                     {"Банк": ..., "Год": ..., "Месяц": ..., "итого_активы": ..., ...}
    """
    field_keys: list[str] = []
    seen_fields = set()

    grouped: dict[tuple, dict] = {}

    for row in rows:
        group_key = (row.bank_name, row.year, row.month)
        if group_key not in grouped:
            grouped[group_key] = {
                "Банк": row.bank_name,
                "Год": row.year,
                "Месяц": row.month,
            }

        if row.field_key not in seen_fields:
            seen_fields.add(row.field_key)
            field_keys.append(row.field_key)

        grouped[group_key][row.field_key] = row.value

    # Сортируем по банку, затем по году/месяцу — удобно читать таблицу сверху вниз
    pivoted = sorted(grouped.values(), key=lambda r: (r["Банк"], r["Год"], r["Месяц"]))

    return field_keys, pivoted


def _try_parse_number(value) -> float | None:
    """Пытается превратить значение в число для правильного форматирования в Excel (не как текст)."""
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def export_to_excel(rows: list[StoredFieldRow], output_path: str | Path) -> Path:
    """
    Сохраняет данные в .xlsx — с оформлением (жирный заголовок, авто-ширина
    колонок, числа с разделителем тысяч, где значение действительно число).
    """
    field_keys, pivoted = pivot_rows(rows)
    output_path = Path(output_path)

    wb = Workbook()
    ws = wb.active
    ws.title = "Данные"

    headers = ["Банк", "Год", "Месяц"] + [_prettify_field_label(k) for k in field_keys]

    header_font = Font(name="Arial", bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    body_font = Font(name="Arial")

    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for row_idx, record in enumerate(pivoted, start=2):
        ws.cell(row=row_idx, column=1, value=record["Банк"]).font = body_font
        ws.cell(row=row_idx, column=2, value=record["Год"]).font = body_font
        ws.cell(row=row_idx, column=3, value=record["Месяц"]).font = body_font

        for col_offset, field_key in enumerate(field_keys):
            raw_value = record.get(field_key)
            cell = ws.cell(row=row_idx, column=4 + col_offset)
            cell.font = body_font

            number = _try_parse_number(raw_value)
            if number is not None:
                cell.value = number
                cell.number_format = "#,##0"
            else:
                cell.value = raw_value if raw_value is not None else ""

    # Автоматическая ширина колонок — по самому длинному значению в колонке
    for col_idx, header in enumerate(headers, start=1):
        max_len = len(str(header))
        for row_idx in range(2, len(pivoted) + 2):
            cell_value = ws.cell(row=row_idx, column=col_idx).value
            max_len = max(max_len, len(str(cell_value)) if cell_value is not None else 0)
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 3, 40)

    # Закрепляем первую строку (заголовок) — при прокрутке она остаётся видна
    ws.freeze_panes = "A2"

    wb.save(output_path)
    return output_path


def export_to_csv(rows: list[StoredFieldRow], output_path: str | Path) -> Path:
    """Сохраняет данные в CSV — для тех, кто предпочитает более простой/универсальный формат."""
    field_keys, pivoted = pivot_rows(rows)
    output_path = Path(output_path)

    headers = ["Банк", "Год", "Месяц"] + [_prettify_field_label(k) for k in field_keys]

    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(headers)

        for record in pivoted:
            row_values = [record["Банк"], record["Год"], record["Месяц"]]
            row_values += [record.get(k, "") if record.get(k) is not None else "" for k in field_keys]
            writer.writerow(row_values)

    return output_path
