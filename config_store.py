"""
config_store.py
----------------
Простое хранение "настроек" программы между запусками — а именно,
последней выбранной пользователем корневой папки с отчётами.

Зачем это нужно: без этого пользователю пришлось бы каждый раз заново
выбирать одни и те же папки через диалоговое окно при каждом запуске
программы. Мы сохраняем последний выбор в маленький JSON-файл рядом
с программой (используя paths.get_base_dir(), чтобы это работало
одинаково и в виде .py скрипта, и после сборки в .exe).
"""

import json
from pathlib import Path

from paths import get_base_dir

CONFIG_FILE_NAME = "app_config.json"


def _config_path() -> Path:
    return get_base_dir() / CONFIG_FILE_NAME


def load_config() -> dict:
    """
    Загружает сохранённые настройки. Если файла ещё нет (первый запуск)
    или он повреждён — возвращает пустой словарь, чтобы программа не упала.
    """
    config_path = _config_path()

    if not config_path.exists():
        return {}

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        # Файл настроек повреждён или недоступен для чтения —
        # не критично, просто начинаем с чистого листа.
        return {}


def save_config(data: dict) -> None:
    """Сохраняет словарь настроек в JSON-файл рядом с программой."""
    config_path = _config_path()

    try:
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        # Если почему-то не удалось сохранить (например, папка
        # только для чтения) — не роняем программу из-за этого.
        pass


def update_config(**kwargs) -> None:
    """
    Удобный помощник: подгружает текущие настройки, обновляет
    только переданные ключи и сохраняет обратно.

    Пример использования: update_config(last_root_folder="C:/Отчёты")
    """
    current = load_config()
    current.update(kwargs)
    save_config(current)
