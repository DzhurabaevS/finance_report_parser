"""
extraction.py
--------------
Модуль извлечения финансовых данных из PNG-изображений отчёта банка.

СЕЙЧАС ЭТО ЗАГЛУШКА. Реальный вызов LLM (Claude API) ещё не подключен —
мы договорились сначала довести до ума конвертацию PDF->PNG и интерфейс,
и подключить модель отдельным шагом позже (когда определимся с деталями:
как хранить API-ключ, какую модель использовать и т.д.).

Все функции здесь уже имеют финальную "форму" (какие параметры принимают,
что возвращают) — когда будем подключать реальный вызов LLM, менять
нужно будет только ТЕЛО функции extract_fields_for_bank(), а весь
остальной код (GUI, дальнейшая запись в Excel) трогать не придётся.

Схема полей, которые должны быть извлечены, лежит в:
    config/fields_schema.json
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from paths import get_base_dir

FIELDS_SCHEMA_PATH = get_base_dir() / "config" / "fields_schema.json"


@dataclass
class BankExtractionResult:
    """Результат извлечения данных для одного банка."""
    bank_name: str
    fields: dict  # {"итого_активы": ..., "кредиты_брутто": ..., ...}
    status: str = "ok"          # "ok" | "error"
    error_message: str | None = None
    is_mock: bool = False       # True, пока используется заглушка вместо реального LLM


def load_fields_schema() -> list[dict]:
    """Загружает список полей для извлечения из config/fields_schema.json."""
    with open(FIELDS_SCHEMA_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data["fields"]


def extract_fields_for_bank(bank_name: str, image_paths: list[str]) -> BankExtractionResult:
    """
    Извлекает финансовые показатели из набора картинок (страниц отчёта)
    одного банка.

    ============================================================
    TODO (следующий шаг): заменить тело этой функции на реальный
    вызов Claude API с картинками (image_paths) и схемой полей
    (load_fields_schema()), когда будет решено:
      - как безопасно хранить API-ключ на машине пользователя,
      - какую модель использовать (см. обсуждение Opus 5 / Sonnet 5),
      - нужна ли двухэтапная перекрёстная проверка.
    ============================================================

    Пока что возвращает "заглушку" — словарь с теми же ключами, что
    в схеме полей, но со значением None и пометкой is_mock=True.
    Это позволяет уже сейчас протестировать весь пайплайн целиком
    (GUI -> конвертация -> "извлечение" -> дальнейшая обработка),
    просто с фиктивными данными вместо реальных.
    """
    try:
        schema_fields = load_fields_schema()
    except (FileNotFoundError, json.JSONDecodeError, KeyError) as e:
        return BankExtractionResult(
            bank_name=bank_name,
            fields={},
            status="error",
            error_message=f"Не удалось загрузить схему полей: {e}",
        )

    # Заглушка: заполняем все поля значением None.
    # Реальная версия будет заполнять их данными, извлечёнными моделью
    # из image_paths.
    mock_fields = {field_def["key"]: None for field_def in schema_fields}

    return BankExtractionResult(
        bank_name=bank_name,
        fields=mock_fields,
        status="ok",
        is_mock=True,
    )


def extract_all_banks(
    bank_image_folders: dict[str, list[str]],
    progress_callback=None,
) -> list[BankExtractionResult]:
    """
    Прогоняет извлечение данных по всем банкам сразу.

    Параметры
    ---------
    bank_image_folders : словарь вида {"БанкА": ["путь/page_01.png", ...], ...}
                         — какие картинки соответствуют какому банку.
                         Обычно формируется на основе результата
                         report_scanner.process_month().
    progress_callback : необязательная функция для вывода прогресса в GUI,
                        как и в report_scanner.process_month().

    Возвращает список результатов извлечения, по одному на банк.
    """
    def report(text: str) -> None:
        if progress_callback is not None:
            progress_callback(text)

    results: list[BankExtractionResult] = []

    report(f"Извлечение данных для {len(bank_image_folders)} банков "
           f"(ЗАГЛУШКА — реальный вызов LLM пока не подключен)...")

    for bank_name, image_paths in bank_image_folders.items():
        result = extract_fields_for_bank(bank_name, image_paths)

        if result.status == "ok":
            report(f"  [{bank_name}] данные получены (заглушка, {len(image_paths)} стр.)")
        else:
            report(f"  [{bank_name}] ОШИБКА: {result.error_message}")

        results.append(result)

    report(f"Извлечение завершено. Обработано банков: {len(results)}")
    return results
