"""
results_export.py
------------------
Сохраняет результаты извлечения (Шаг 2) в CSV-файл — чтобы можно было
проверить, что реально извлеклось, ПОСЛЕ того как временные картинки
уже удалены и окно программы, возможно, уже закрыто.

Это НЕ финальный Excel-экспорт по шаблону (тот всё ещё не сделан —
ждём шаблон). Это простой рабочий файл для проверки качества
извлечения: сравнить значение и "quote" (откуда оно взято) с
оригинальным сканом, увидеть предупреждения (несовпадение баланса,
неоднозначные строки).

Использует только встроенный модуль csv — ничего дополнительно
устанавливать не нужно, работает и после сборки в .exe без проблем.
"""

import csv
from datetime import datetime
from pathlib import Path

from paths import get_base_dir

RESULTS_FOLDER_NAME = "results"


def get_results_dir() -> Path:
    """Папка для сохранённых результатов — рядом с программой, НЕ временная (не удаляется)."""
    results_dir = get_base_dir() / RESULTS_FOLDER_NAME
    results_dir.mkdir(parents=True, exist_ok=True)
    return results_dir


def save_extraction_results(results: list, year: str, month: str) -> Path:
    """
    Сохраняет результаты извлечения в CSV-файл.

    Файл называется вида: results/2026_07_извлечено_2026-09-09_14-30.csv
    (дата и время добавлены, чтобы повторные прогоны за тот же месяц
    не затирали друг друга — удобно сравнивать несколько попыток).

    Формат CSV — один ряд на одно поле одного банка:
        Банк | Поле | Значение | Цитата (откуда взято) | Предупреждения по банку

    Столбец "Предупреждения по банку" повторяется в каждой строке этого
    банка (немного избыточно, зато удобно фильтровать/искать в Excel —
    не нужно листать отдельный файл).
    """
    results_dir = get_results_dir()
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    file_path = results_dir / f"{year}_{month}_извлечено_{timestamp}.csv"

    with open(file_path, "w", newline="", encoding="utf-8-sig") as f:
        # utf-8-sig (с BOM) — чтобы Excel на Windows корректно показывал
        # кириллицу при открытии файла, без этого часто вместо букв
        # показываются кракозябры.
        writer = csv.writer(f, delimiter=";")  # ; вместо , — Excel в русской локали
        writer.writerow(["Банк", "Поле", "Значение", "Цитата (источник)", "Предупреждения"])

        for result in results:
            warnings_joined = " | ".join(result.warnings) if result.warnings else ""

            if result.status != "ok":
                writer.writerow([result.bank_name, "", "", "", f"ОШИБКА: {result.error_message}"])
                continue

            for field_key, extracted in result.fields.items():
                writer.writerow([
                    result.bank_name,
                    field_key,
                    extracted.value if extracted.value is not None else "",
                    extracted.quote.strip() if extracted.quote else "",
                    warnings_joined,
                ])

    return file_path
