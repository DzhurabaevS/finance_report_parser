"""
exports_manager.py
-------------------
Управляет папкой exports/ — местом, где накапливаются все созданные
отчёты (Excel и CSV), чтобы пользователь мог увидеть их список внутри
программы, а не искать файлы вручную по дискам.

"Скачать" в контексте этой программы означает: скопировать файл
из внутренней папки exports/ туда, куда укажет пользователь
(например, на Рабочий стол, в сетевую папку, на флешку) — как
кнопка "Download" в браузере копирует файл из интернета на диск,
здесь она копирует файл из папки программы в выбранное место.
"""

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from paths import get_base_dir

EXPORTS_FOLDER_NAME = "exports"


def get_exports_dir() -> Path:
    """Папка, где хранятся все созданные отчёты. Создаётся при первом обращении."""
    exports_dir = get_base_dir() / EXPORTS_FOLDER_NAME
    exports_dir.mkdir(parents=True, exist_ok=True)
    return exports_dir


@dataclass
class ExportFileInfo:
    """Информация об одном файле отчёта — для отображения в списке."""
    path: Path
    name: str
    extension: str
    size_kb: float
    created_at: datetime


def list_export_files() -> list[ExportFileInfo]:
    """
    Возвращает список всех файлов в папке exports/, отсортированный
    от самых новых к самым старым — самые свежие отчёты пользователь
    увидит первыми.
    """
    exports_dir = get_exports_dir()
    files = []

    for path in exports_dir.iterdir():
        if not path.is_file():
            continue
        stat = path.stat()
        files.append(ExportFileInfo(
            path=path,
            name=path.name,
            extension=path.suffix.lstrip(".").upper(),
            size_kb=stat.st_size / 1024,
            created_at=datetime.fromtimestamp(stat.st_mtime),
        ))

    return sorted(files, key=lambda f: f.created_at, reverse=True)


def generate_export_filename(period_label: str, extension: str) -> Path:
    """
    Придумывает имя нового файла отчёта, чтобы повторные экспорты
    не затирали друг друга: включает период и точное время создания.

    Пример: exports/Отчёт_2026-07_2026-09-10_14-30.xlsx
            exports/Отчёт_все_периоды_2026-09-10_14-30.csv
    """
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    safe_period = period_label.replace(" ", "_")
    filename = f"Отчёт_{safe_period}_{timestamp}.{extension}"
    return get_exports_dir() / filename


def copy_file_to(source_path: Path, destination_path: Path) -> Path:
    """
    Копирует файл отчёта в место, которое выбрал пользователь
    ("скачивание" в терминологии этой программы).
    """
    shutil.copy2(source_path, destination_path)
    return destination_path


def delete_export_file(path: Path) -> None:
    """Удаляет файл отчёта из папки exports/ — пользователь решил, что он больше не нужен."""
    path.unlink(missing_ok=True)
