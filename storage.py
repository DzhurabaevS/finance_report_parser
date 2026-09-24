"""
storage.py
----------
Накопительное хранилище извлечённых данных — то, о чём просило
руководство: "хранить данные где-то, чтобы накапливать для анализа,
и оттуда уже складывать в эксель".

Используется SQLite — файл базы данных, встроенная в Python библиотека
(модуль sqlite3), ничего дополнительно устанавливать не нужно, и это
надёжно работает после сборки в .exe.

ПОЧЕМУ БАЗА ДАННЫХ, А НЕ ПРОСТО ПАПКА С CSV-ФАЙЛАМИ:
- CSV из results_export.py — это "снимок" одного прогона, удобно для
  быстрой проверки прямо сейчас, но неудобно anализировать данные за
  много месяцев сразу (пришлось бы вручную собирать десятки файлов).
- База данных хранит ВСЕ банки за ВСЕ месяцы в одном месте — можно
  сразу спросить "покажи мне итого активы банка X за последние 6
  месяцев" одним запросом, без ручного объединения файлов.
- Повторный прогон за тот же месяц ОБНОВЛЯЕТ данные (а не дублирует
  строки) — см. save_results(), используется "upsert" по ключу
  (банк, год, месяц, поле).

ВАЖНО ПРО ТИПЫ ДАННЫХ: столбец value хранится как ТЕКСТ, а не число —
среди 15-20 полей есть не только суммы (числа), но и, например,
дата_отчёта (текст вида "31 июля 2026"). При экспорте в Excel числовые
поля нужно будет явно преобразовывать через float(value), нечисловые
(вроде даты) — оставлять текстом как есть.

ГДЕ ХРАНИТСЯ ФАЙЛ БАЗЫ:
data/finance_reports.db — рядом с программой (см. paths.py). Это
ОБЫЧНЫЙ ФАЙЛ, его можно скопировать/забэкапить как любой другой файл
на диске — база не требует отдельного сервера или установки.
"""

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from paths import get_base_dir

DB_FOLDER_NAME = "data"
DB_FILE_NAME = "finance_reports.db"


def get_db_path() -> Path:
    """Путь к файлу базы данных — создаёт папку data/, если её ещё нет."""
    db_dir = get_base_dir() / DB_FOLDER_NAME
    db_dir.mkdir(parents=True, exist_ok=True)
    return db_dir / DB_FILE_NAME


@contextmanager
def _connect():
    """
    Открывает соединение с базой и гарантированно закрывает его после
    использования, даже если внутри произойдёт ошибка — стандартный
    паттерн для работы с ресурсами (файлами, соединениями) в Python.
    """
    conn = sqlite3.connect(get_db_path())
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """
    Создаёт таблицу, если она ещё не существует. Безопасно вызывать
    много раз подряд — "CREATE TABLE IF NOT EXISTS" ничего не сломает,
    если таблица уже есть.

    Один ряд = одно значение одного поля одного банка за один месяц.
    UNIQUE ограничение на (bank_name, year, month, field_key) означает:
    если запустить извлечение повторно за тот же период — старое
    значение ОБНОВИТСЯ, а не задвоится новой строкой рядом.
    """
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS extracted_fields (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bank_name TEXT NOT NULL,
                year TEXT NOT NULL,
                month TEXT NOT NULL,
                field_key TEXT NOT NULL,
                value TEXT,
                quote TEXT,
                warnings TEXT,
                source_engine TEXT,
                extracted_at TEXT NOT NULL,
                UNIQUE(bank_name, year, month, field_key)
            )
        """)
        # Индекс ускоряет типичные запросы вида "все данные банка X"
        # или "все данные за месяц Y" — без него SQLite при больших
        # объёмах данных будет перебирать все строки подряд.
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_bank_period
            ON extracted_fields(bank_name, year, month)
        """)


@dataclass
class StoredFieldRow:
    """Одна строка из базы — используется при чтении данных для анализа/экспорта."""
    bank_name: str
    year: str
    month: str
    field_key: str
    value: str | None
    quote: str | None
    warnings: str | None
    source_engine: str | None
    extracted_at: str


def save_results(results: list, year: str, month: str, source_engine: str = "unknown") -> int:
    """
    Сохраняет результаты извлечения (список BankExtractionResult из
    extraction.py) в базу данных. Использует "upsert" — если строка
    с таким же (банк, год, месяц, поле) уже есть, она ОБНОВЛЯЕТСЯ,
    а не дублируется.

    source_engine — чем именно извлекли данные (например, "claude_opus5+sonnet5"
    или "google_vision") — полезно знать при анализе, если методы
    менялись со временем между разными месяцами.

    Возвращает количество сохранённых/обновлённых строк.
    """
    init_db()  # на случай, если это первый запуск и таблицы ещё нет
    now = datetime.now().isoformat(timespec="seconds")
    rows_written = 0

    with _connect() as conn:
        for result in results:
            if result.status != "ok":
                continue  # банки с ошибкой (например, PDF не найден) в базу не пишем

            warnings_joined = " | ".join(result.warnings) if getattr(result, "warnings", None) else None

            for field_key, extracted in result.fields.items():
                conn.execute("""
                    INSERT INTO extracted_fields
                        (bank_name, year, month, field_key, value, quote, warnings, source_engine, extracted_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(bank_name, year, month, field_key)
                    DO UPDATE SET
                        value = excluded.value,
                        quote = excluded.quote,
                        warnings = excluded.warnings,
                        source_engine = excluded.source_engine,
                        extracted_at = excluded.extracted_at
                """, (
                    result.bank_name, year, month, field_key,
                    str(extracted.value) if extracted.value is not None else None,
                    extracted.quote.strip() if getattr(extracted, "quote", None) else None,
                    warnings_joined,
                    source_engine,
                    now,
                ))
                rows_written += 1

    return rows_written


# ---------------------------------------------------------------------------
# Функции чтения — понадобятся для будущего экспорта в Excel и для анализа
# ---------------------------------------------------------------------------

def get_available_periods() -> list[tuple[str, str]]:
    """Возвращает все (год, месяц), за которые есть хоть какие-то данные, по порядку."""
    init_db()
    with _connect() as conn:
        cursor = conn.execute("""
            SELECT DISTINCT year, month FROM extracted_fields
            ORDER BY year, month
        """)
        return cursor.fetchall()


def get_data_for_period(year: str, month: str) -> list[StoredFieldRow]:
    """Все данные (все банки, все поля) за конкретный год и месяц — то, что нужно для одного Excel-отчёта."""
    init_db()
    with _connect() as conn:
        cursor = conn.execute("""
            SELECT bank_name, year, month, field_key, value, quote, warnings, source_engine, extracted_at
            FROM extracted_fields
            WHERE year = ? AND month = ?
            ORDER BY bank_name, field_key
        """, (year, month))
        return [StoredFieldRow(*row) for row in cursor.fetchall()]


def get_bank_history(bank_name: str, field_key: str) -> list[StoredFieldRow]:
    """
    История одного показателя одного банка по всем месяцам — то, что
    нужно для анализа динамики (например, "как менялись активы банка
    X за последний год").
    """
    init_db()
    with _connect() as conn:
        cursor = conn.execute("""
            SELECT bank_name, year, month, field_key, value, quote, warnings, source_engine, extracted_at
            FROM extracted_fields
            WHERE bank_name = ? AND field_key = ?
            ORDER BY year, month
        """, (bank_name, field_key))
        return [StoredFieldRow(*row) for row in cursor.fetchall()]


def get_all_data() -> list[StoredFieldRow]:
    """
    Вся накопленная база целиком — все банки, все месяцы, все поля.
    Используется для полного экспорта в Excel/CSV (не только последний
    прогон), чтобы можно было анализировать историю за всё время.
    """
    init_db()
    with _connect() as conn:
        cursor = conn.execute("""
            SELECT bank_name, year, month, field_key, value, quote, warnings, source_engine, extracted_at
            FROM extracted_fields
            ORDER BY year, month, bank_name, field_key
        """)
        return [StoredFieldRow(*row) for row in cursor.fetchall()]
