"""
vision_ocr.py
-------------
Обёртка над Google Cloud Vision API (document_text_detection) +
восстановление табличной структуры отчёта по координатам слов.

ПОЧЕМУ ПРОСТОЙ ТЕКСТ ИЗ VISION НЕ ПОДХОДИТ НАПРЯМУЮ:
response.full_text_annotation.text отдаёт удобный для чтения текст,
но порядок строк в нём определяется внутренней группировкой Google
в "блоки" (обычно — весь левый столбец сверху вниз, потом весь
правый), а не построчно слева направо, как выглядит таблица
визуально. На двухколоночных (кыргызский + русский + 3 колонки сумм)
отчётах это перемешивает подписи и суммы из разных строк — именно
это мы увидели на test_page_sample.png.

Поэтому здесь используется другой путь: берём КАЖДОЕ слово с его
координатами (bounding box), а не готовый текст, и сами
восстанавливаем строки таблицы по координате Y, а порядок слов
внутри строки — по координате X. Это даёт правильную привязку
"подпись строки -> суммы в этой строке" независимо от того, как
Vision сгруппировал текст в блоки/параграфы.

ВАЖНО: это эвристика, а не гарантия. Хорошо работает на "плоских"
табличных отчётах (как большинство банковских балансов), но может
давать сбои на нестандартной вёрстке (объединённые ячейки, повёрнутый
текст, сканы низкого качества). Поле "quote" в результате извлечения
(см. extraction.py) существует специально для того, чтобы можно было
быстро сверить с оригиналом вручную.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from google.cloud import vision

from config_store import load_config

# Кыргызский и русский — отчёты бывают на обоих языках (см.
# FOLDER_STRUCTURE.md) и нередко на одной странице сразу оба —
# даём Vision подсказку про оба сразу, это улучшает точность OCR.
LANGUAGE_HINTS = ["ru", "ky"]


def ensure_credentials_configured() -> None:
    """
    Убеждается, что Vision API сможет авторизоваться, ПЕРЕД тем как
    создавать клиента (иначе google-cloud кидает малопонятную ошибку
    из недр grpc).

    Порядок проверки:
      1. Если переменная окружения GOOGLE_APPLICATION_CREDENTIALS уже
         задана (например, пользователь настроил её сам через .bat-файл
         запуска) — ничего не делаем, доверяем этой настройке.
      2. Иначе смотрим в app_config.json (ключ "google_credentials_path",
         задаётся через кнопку "Ключ Google Vision..." в gui_app.py) и,
         если путь там есть и файл существует, выставляем переменную
         окружения программно для текущего процесса.

         Обратите внимание: в app_config.json хранится только ПУТЬ
         к файлу ключа, а не содержимое самого ключа — сам секрет
         остаётся в отдельном json-файле сервисного аккаунта, который
         пользователь выбирает через диалог. Это безопаснее, чем
         хранить сам ключ (или API-ключ Anthropic, как обсуждалось
         раньше) прямо в открытом конфиге программы.
      3. Если ни то, ни другое не найдено — кидаем понятную ошибку
         вместо путаной ошибки авторизации из google-cloud/grpc.
    """
    if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        return

    config = load_config()
    creds_path = config.get("google_credentials_path")

    if creds_path and Path(creds_path).exists():
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = creds_path
        return

    raise RuntimeError(
        "Не настроен ключ доступа к Google Cloud Vision API. "
        "Задайте его через кнопку «Ключ Google Vision...» в программе "
        "(выберите json-файл сервисного аккаунта), либо вручную "
        "установите переменную окружения GOOGLE_APPLICATION_CREDENTIALS."
    )


@dataclass
class _Word:
    """Одно распознанное слово с координатами (в пикселях страницы)."""
    text: str
    x_left: float
    x_right: float
    y_top: float
    y_bottom: float

    @property
    def y_center(self) -> float:
        return (self.y_top + self.y_bottom) / 2

    @property
    def height(self) -> float:
        return max(self.y_bottom - self.y_top, 1.0)


def _extract_words(image_path: str | Path) -> list[_Word]:
    """Отправляет одну картинку в Vision и возвращает плоский список слов с координатами."""
    ensure_credentials_configured()

    client = vision.ImageAnnotatorClient()

    with open(image_path, "rb") as f:
        content = f.read()

    image = vision.Image(content=content)
    image_context = vision.ImageContext(language_hints=LANGUAGE_HINTS)

    response = client.document_text_detection(image=image, image_context=image_context)

    if response.error.message:
        raise RuntimeError(f"Vision API вернул ошибку: {response.error.message}")

    words: list[_Word] = []
    annotation = response.full_text_annotation

    for page in annotation.pages:
        for block in page.blocks:
            for paragraph in block.paragraphs:
                for word in paragraph.words:
                    text = "".join(symbol.text for symbol in word.symbols)
                    xs = [v.x for v in word.bounding_box.vertices]
                    ys = [v.y for v in word.bounding_box.vertices]
                    words.append(_Word(
                        text=text,
                        x_left=min(xs), x_right=max(xs),
                        y_top=min(ys), y_bottom=max(ys),
                    ))

    return words


@dataclass
class _TableRow:
    """Одна восстановленная строка таблицы (слова ещё не отсортированы)."""
    words: list[_Word]

    @property
    def full_text(self) -> str:
        """Весь текст строки слева направо — используется как 'quote' для проверки."""
        return " ".join(w.text for w in sorted(self.words, key=lambda w: w.x_left))


def _group_words_into_rows(words: list[_Word]) -> list[_TableRow]:
    """
    Кластеризует слова в строки таблицы по вертикальной координате.

    Слово присоединяется к уже открытой строке, если центр его высоты
    попадает в вертикальный диапазон этой строки (с допуском в половину
    высоты слова); иначе начинается новая строка.

    ИЗВЕСТНОЕ ОГРАНИЧЕНИЕ: если подпись на одном языке переносится на
    2 строки, а на другом языке умещается в одну (см. пример на
    test_page_sample.png — кыргызская подпись "Кардарлардын
    кредиттерине..." двухстрочная, русская "Резерв на возможные
    потери..." однострочная), вторая строка кыргызского текста может
    попасть в отдельную "строку таблицы" без сопоставления. Это не
    страшно для извлечения: мы всё равно ищем русский alias, а лишняя
    строка с обрывком кыргызского текста просто ни с чем не совпадёт.
    """
    if not words:
        return []

    words_sorted = sorted(words, key=lambda w: w.y_top)
    rows: list[list[_Word]] = []

    for w in words_sorted:
        placed = False
        for row in rows:
            row_y_top = min(rw.y_top for rw in row)
            row_y_bottom = max(rw.y_bottom for rw in row)
            tolerance = w.height * 0.5
            if row_y_top - tolerance <= w.y_center <= row_y_bottom + tolerance:
                row.append(w)
                placed = True
                break
        if not placed:
            rows.append([w])

    rows.sort(key=lambda row: min(rw.y_top for rw in row))
    return [_TableRow(words=row) for row in rows]


# Токен считается "похожим на число", если после удаления пробелов,
# точек, запятых, скобок и минуса в нём остались только цифры
# (и хотя бы одна цифра есть).
_NUMERIC_TOKEN_RE = re.compile(r"^[()\d.,\s-]*\d[()\d.,\s-]*$")


def _looks_numeric(text: str) -> bool:
    return bool(_NUMERIC_TOKEN_RE.match(text))


def normalize_number(raw: str) -> float | None:
    """
    Превращает "грязную" числовую строку из OCR в float.

    Разделители разрядов Vision распознаёт нестабильно (пробел иногда
    пропущен, иногда заменён точкой — см. "1132 559" и "1.011 239" из
    первого теста) — поэтому вместо попытки угадать, где именно
    ошибка, все нецифровые символы просто выбрасываются, и группы
    по 3 цифры собираются заново с конца.

    Скобки вокруг числа — стандартная бухгалтерская запись
    отрицательного значения, например "(1 605 822)".
    """
    if raw is None:
        return None

    is_negative = "(" in raw and ")" in raw
    digits = re.sub(r"[^\d]", "", raw)

    if not digits:
        return None

    value = float(digits)
    return -value if is_negative else value


def _split_row_into_label_and_numbers(row: _TableRow) -> tuple[str, list[float]]:
    """
    Делит строку на "текстовую часть" (подписи, возможно на нескольких
    языках) и упорядоченный список чисел слева направо (= колонки
    периодов).

    Соседние числовые токены с небольшим зазором между ними считаются
    частями ОДНОГО числа (Vision иногда режет "6 982 375" на несколько
    слов из-за пробела-разделителя разрядов); широкий зазор — это уже
    следующая колонка периода.
    """
    words = sorted(row.words, key=lambda w: w.x_left)

    label_parts: list[str] = []
    number_groups: list[list[_Word]] = []

    for w in words:
        if _looks_numeric(w.text):
            if (number_groups
                    and w.x_left - number_groups[-1][-1].x_right < w.height * 2):
                number_groups[-1].append(w)
            else:
                number_groups.append([w])
        else:
            label_parts.append(w.text)

    numbers = []
    for group in number_groups:
        raw = "".join(gw.text for gw in group)
        value = normalize_number(raw)
        if value is not None:
            numbers.append(value)

    return " ".join(label_parts), numbers


def extract_table_rows(image_path: str | Path) -> list[tuple[str, list[float], str]]:
    """
    Главная функция модуля: прогоняет одну картинку через Vision
    и возвращает список строк вида (label_text, числа, raw_quote):

        label_text — текст подписи строки (на одном или двух языках),
        числа       — список чисел слева направо (обычно = колонки
                      периодов, самый свежий период первым — см.
                      предупреждение в extraction.py про то, что это
                      допущение, а не гарантия для всех банков),
        raw_quote   — исходный текст всей строки целиком, для ручной
                      проверки (см. extraction_notes в fields_schema.json).
    """
    words = _extract_words(image_path)
    rows = _group_words_into_rows(words)

    result = []
    for row in rows:
        label_text, numbers = _split_row_into_label_and_numbers(row)
        if label_text.strip():
            result.append((label_text, numbers, row.full_text))
    return result
