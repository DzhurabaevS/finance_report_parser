"""
report_scanner.py
------------------
Вся логика работы со структурой папок и конвертации PDF в изображения.

Ожидаемая структура папок (задаётся пользователем, корневая папка —
это папка "Финансовые отчетности" или её аналог):

    <корневая_папка>/
        2026/                   <- год (папка с 4-значным числом)
            01/                 <- месяц (папка с 2-значным числом, 01-12)
                БанкА/
                    отчёт.pdf   <- имя файла любое, берём первый PDF в папке
                БанкБ/
                    report.pdf
            02/
                ...
        2025/
            ...

Этот файл НЕ содержит никакого кода интерфейса (окон, кнопок) —
только "чистую" логику. Это специально сделано так, чтобы:
  1. Логику можно было протестировать отдельно от интерфейса.
  2. При необходимости было легко переиспользовать её (например, потом
     вызвать те же функции из другого места — например, из скрипта,
     который добавит вызов LLM).

ВАЖНО ПРО ВРЕМЕННЫЕ ИЗОБРАЖЕНИЯ:
Сами PNG-картинки нужны только как промежуточный шаг для последующей
LLM-обработки — конечному пользователю они не нужны и не должны
накапливаться на диске. Поэтому:
  - Все картинки складываются в ОДНУ временную папку (см. get_temp_root()),
    без вложенности по годам/месяцам — она всё равно хранит данные только
    одного, текущего обрабатываемого месяца за раз.
  - Перед началом новой конвертации временная папка на всякий случай
    очищается (clear_temp_folder), чтобы туда не подмешались файлы
    от предыдущего запуска на другой месяц.
  - После того, как LLM извлечёт данные — временная папка удаляется
    целиком (тоже через clear_temp_folder, вызывается из gui_app.py
    после этапа извлечения).
"""

import shutil
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf  # pip install pymupdf

from paths import get_base_dir


# Имя временной папки для PNG-страниц. Создаётся рядом с программой
# (через paths.get_base_dir() — см. комментарии в paths.py про то, почему
# нельзя просто использовать Path(__file__).parent).
TEMP_FOLDER_NAME = "temp_png"


def get_temp_root() -> Path:
    """Возвращает путь к временной папке для PNG-страниц."""
    return get_base_dir() / TEMP_FOLDER_NAME


def clear_temp_folder() -> None:
    """
    Полностью удаляет временную папку с PNG (если она существует).
    Безопасна для повторного вызова — если папки уже нет, просто ничего
    не делает (не выбрасывает ошибку).
    """
    temp_root = get_temp_root()
    if temp_root.exists():
        shutil.rmtree(temp_root)


# ---------------------------------------------------------------------------
# Настройки конвертации PDF -> изображения
# ---------------------------------------------------------------------------

# Разрешение рендеринга. 200 DPI — баланс между читаемостью мелких цифр
# в финансовых таблицах и размером файлов. Если на реальных сканах цифры
# будут распознаваться моделью плохо, можно поднять до 300.
DEFAULT_DPI = 200

# Максимальный размер стороны изображения в пикселях — защита от
# слишком тяжёлых файлов при высоком DPI на больших страницах.
MAX_DIMENSION_PX = 2000


# ---------------------------------------------------------------------------
# Структуры данных для результатов (dataclass — это просто удобный способ
# описать "структуру с именованными полями", как словарь, но с проверкой
# имён полей и удобным доступом через точку: result.bank_name вместо
# result["bank_name"])
# ---------------------------------------------------------------------------

@dataclass
class BankProcessingResult:
    """Результат обработки одного банка за один месяц."""
    bank_name: str
    source_pdf: str | None = None
    output_pages: list[str] = field(default_factory=list)
    status: str = "ok"          # "ok" | "no_pdf_found" | "error"
    error_message: str | None = None


@dataclass
class MonthProcessingSummary:
    """Итог обработки всех банков за один выбранный месяц."""
    year: str
    month: str
    bank_results: list[BankProcessingResult] = field(default_factory=list)

    @property
    def total_banks(self) -> int:
        return len(self.bank_results)

    @property
    def successful(self) -> int:
        return sum(1 for r in self.bank_results if r.status == "ok")

    @property
    def failed(self) -> int:
        return self.total_banks - self.successful


# ---------------------------------------------------------------------------
# Сканирование структуры папок: находим доступные годы и месяцы
# ---------------------------------------------------------------------------

def list_available_years(root_folder: str | Path) -> list[str]:
    """
    Возвращает список папок-годов внутри корневой папки, отсортированный
    по убыванию (последний год — первый в списке, удобнее для выбора
    в выпадающем списке интерфейса).

    Папкой года считается любая подпапка с именем из 4 цифр (например "2026").
    """
    root_folder = Path(root_folder)

    if not root_folder.exists() or not root_folder.is_dir():
        return []

    years = [
        p.name for p in root_folder.iterdir()
        if p.is_dir() and p.name.isdigit() and len(p.name) == 4
    ]
    return sorted(years, reverse=True)


def list_available_months(root_folder: str | Path, year: str) -> list[str]:
    """
    Возвращает список папок-месяцев внутри выбранного года,
    отсортированный по возрастанию ("01", "02", ..., "12").
    """
    year_folder = Path(root_folder) / year

    if not year_folder.exists() or not year_folder.is_dir():
        return []

    months = [
        p.name for p in year_folder.iterdir()
        if p.is_dir() and p.name.isdigit() and len(p.name) == 2
    ]
    return sorted(months)


def list_bank_folders(root_folder: str | Path, year: str, month: str) -> list[Path]:
    """Возвращает список папок банков внутри выбранных год/месяц."""
    month_folder = Path(root_folder) / year / month

    if not month_folder.exists() or not month_folder.is_dir():
        return []

    return sorted(
        [p for p in month_folder.iterdir() if p.is_dir()],
        key=lambda p: p.name.lower()
    )


def find_pdf_in_folder(folder: Path) -> Path | None:
    """
    Ищет PDF-файл внутри папки банка. Имя файла может быть любым —
    берём первый найденный файл с расширением .pdf (без учёта регистра:
    .pdf, .PDF, .Pdf — все подойдут).

    Если в папке несколько PDF — берём первый по алфавиту и это
    ожидаемое поведение для текущей структуры (один файл на банк
    на месяц). Если такое всё же произойдёт, дальнейшая логика
    просто использует первый найденный файл.
    """
    pdf_files = sorted([
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() == ".pdf"
    ])
    return pdf_files[0] if pdf_files else None


# ---------------------------------------------------------------------------
# Конвертация одного PDF в изображения
# ---------------------------------------------------------------------------

def pdf_to_page_images(pdf_path: str | Path, output_dir: str | Path,
                        dpi: int = DEFAULT_DPI) -> list[str]:
    """
    Конвертирует все страницы одного PDF в отдельные PNG-изображения.

    Возвращает список путей к сохранённым изображениям (по порядку страниц).
    """
    pdf_path = Path(pdf_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    saved_paths: list[str] = []

    # PyMuPDF по умолчанию рендерит страницы при 72 DPI.
    # Чтобы получить нужное нам разрешение, масштабируем в zoom раз.
    zoom = dpi / 72
    matrix = pymupdf.Matrix(zoom, zoom)

    with pymupdf.open(pdf_path) as doc:
        if doc.page_count == 0:
            raise ValueError("PDF не содержит страниц")

        for page_index in range(doc.page_count):
            page = doc[page_index]
            pix = page.get_pixmap(matrix=matrix)

            # Если страница получилась слишком большой (редкий случай
            # высокого DPI на крупноформатной странице) — уменьшаем.
            if max(pix.width, pix.height) > MAX_DIMENSION_PX:
                scale = MAX_DIMENSION_PX / max(pix.width, pix.height)
                smaller_matrix = pymupdf.Matrix(zoom * scale, zoom * scale)
                pix = page.get_pixmap(matrix=smaller_matrix)

            page_num = page_index + 1
            out_path = output_dir / f"page_{page_num:02d}.png"
            pix.save(str(out_path))
            saved_paths.append(str(out_path))

    return saved_paths


# ---------------------------------------------------------------------------
# Главная функция: обработка всех банков за выбранный год/месяц
# ---------------------------------------------------------------------------

def process_month(
    root_folder: str | Path,
    year: str,
    month: str,
    dpi: int = DEFAULT_DPI,
    progress_callback=None,
) -> MonthProcessingSummary:
    """
    Обрабатывает все папки банков за выбранный год и месяц:
    для каждого банка находит PDF и конвертирует его страницы
    в изображения, сохраняя их во ВРЕМЕННУЮ папку (см. get_temp_root()):

        <temp_root>/<имя_банка>/page_01.png, page_02.png, ...

    Обратите внимание: здесь НЕТ вложенности по году/месяцу — временная
    папка в любой момент времени хранит данные только одного месяца,
    который сейчас обрабатывается (её очищают перед следующим запуском).

    Параметр progress_callback — необязательная функция вида
    callback(text: str), в которую эта функция будет "докладывать"
    о прогрессе построчно. Используется интерфейсом (GUI), чтобы
    показывать пользователю живой лог в текстовом окне.
    Если callback не передан — просто ничего никуда не выводим
    (полезно для тестов/использования без интерфейса).
    """
    def report(text: str) -> None:
        if progress_callback is not None:
            progress_callback(text)

    bank_folders = list_bank_folders(root_folder, year, month)
    summary = MonthProcessingSummary(year=year, month=month)

    if not bank_folders:
        report(f"В папке {year}/{month} не найдено ни одной папки банка.")
        return summary

    # На всякий случай очищаем временную папку перед новым запуском —
    # чтобы туда не подмешались PNG от предыдущей обработки другого месяца.
    clear_temp_folder()
    temp_root = get_temp_root()

    report(f"Найдено папок банков: {len(bank_folders)}")

    for bank_folder in bank_folders:
        bank_name = bank_folder.name
        pdf_path = find_pdf_in_folder(bank_folder)

        if pdf_path is None:
            report(f"  [{bank_name}] PDF не найден — пропускаю")
            summary.bank_results.append(
                BankProcessingResult(bank_name=bank_name, status="no_pdf_found")
            )
            continue

        try:
            bank_output_dir = temp_root / bank_name
            pages = pdf_to_page_images(pdf_path, bank_output_dir, dpi=dpi)

            report(f"  [{bank_name}] OK — {len(pages)} стр. из {pdf_path.name}")
            summary.bank_results.append(
                BankProcessingResult(
                    bank_name=bank_name,
                    source_pdf=str(pdf_path),
                    output_pages=pages,
                    status="ok",
                )
            )
        except Exception as e:
            report(f"  [{bank_name}] ОШИБКА: {e}")
            summary.bank_results.append(
                BankProcessingResult(
                    bank_name=bank_name,
                    source_pdf=str(pdf_path),
                    status="error",
                    error_message=str(e),
                )
            )

    report(
        f"Готово. Успешно: {summary.successful} / {summary.total_banks}"
    )
    return summary


def get_bank_image_folders(summary: MonthProcessingSummary) -> dict[str, list[str]]:
    """
    Преобразует результат process_month() в словарь вида
    {"БанкА": ["путь/page_01.png", "путь/page_02.png"], ...} —
    удобный формат для передачи в extraction.extract_all_banks().

    Берутся только банки со статусом "ok" (успешно сконвертированные).
    Банки без найденного PDF или с ошибкой конвертации сюда не попадают —
    для них просто нечего передавать на извлечение данных.
    """
    return {
        result.bank_name: result.output_pages
        for result in summary.bank_results
        if result.status == "ok"
    }
