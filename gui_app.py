"""
gui_app.py
----------
Графический интерфейс программы. Это единственный файл, который
пользователь реально запускает (или единственный .exe, если собрать
через PyInstaller).

Используется tkinter — он входит в стандартную библиотеку Python
(не нужно ничего доустанавливать) и надёжно собирается в .exe.

ЛОГИКА РАБОТЫ ОКНА (ДВА ШАГА):

Шаг 1 — конвертация:
  Пользователь выбирает корневую папку "Финансовые отчетности", год,
  месяц, и жмёт "1. Конвертировать PDF в PNG". Программа проходит по
  всем банкам за этот месяц и превращает их PDF в картинки, которые
  временно (!) сохраняются во внутреннюю служебную папку рядом с
  программой (report_scanner.get_temp_root()) — пользователю не нужно
  выбирать её вручную, эти картинки не предназначены для долгого
  хранения.

Шаг 2 — извлечение данных:
  Кнопка "2. Извлечь данные (LLM)" становится доступна только после
  успешного завершения Шага 1 (хотя бы один банк сконвертирован).
  При нажатии программа берёт картинки из временной папки и извлекает
  из них данные — СЕЙЧАС ЭТО ЗАГЛУШКА (см. extraction.py), реальный
  вызов LLM ещё не подключен. После извлечения временные картинки
  удаляются — они больше не нужны.

  Экспорт результатов в Excel по шаблону — намеренно ЕЩЁ НЕ СДЕЛАН:
  ждём, пока будет готов сам шаблон. Пока результаты извлечения просто
  показываются в логе.

ВАЖНО ПРО МНОГОПОТОЧНОСТЬ:
Обработка PDF (и в будущем — обращение к LLM) может занять какое-то
время. Если делать это прямо в основном потоке программы, окно
"зависнет" и не будет отвечать на клики. Чтобы этого избежать, оба шага
запускаются в отдельном потоке (threading), а результаты передаются
в главное окно через очередь (queue) — это стандартный безопасный
способ работы с tkinter из другого потока.
"""

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from config_store import load_config, update_config
from extraction import extract_all_banks
from report_scanner import (
    clear_temp_folder,
    get_bank_image_folders,
    get_temp_root,
    list_available_months,
    list_available_years,
    process_month,
)

APP_TITLE = "Обработка отчётов банков"


class App(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title(APP_TITLE)
        self.geometry("760x600")
        self.minsize(680, 500)

        # Очередь для безопасной передачи сообщений из фонового потока
        # в главный поток интерфейса (напрямую трогать виджеты tkinter
        # из другого потока нельзя — это может привести к падению
        # или странному поведению программы).
        self._log_queue: queue.Queue[str] = queue.Queue()

        # Здесь хранится результат Шага 1 (конвертации), нужен Шагу 2
        # (извлечению), чтобы знать, какие картинки каким банкам
        # соответствуют. Пока Шаг 1 не выполнен успешно — остаётся None.
        self._last_conversion_summary = None

        # Загружаем сохранённые с прошлого раза настройки (путь к папке
        # с отчётами), чтобы пользователю не приходилось каждый раз
        # выбирать её заново.
        self._config = load_config()

        self._build_widgets()
        self._restore_last_paths()

        # Каждые 100 мс проверяем, не появились ли новые строки лога
        # от фонового потока, и если да — добавляем их в окно.
        self.after(100, self._poll_log_queue)

    # ------------------------------------------------------------------
    # Построение интерфейса
    # ------------------------------------------------------------------

    def _build_widgets(self) -> None:
        padding = {"padx": 10, "pady": 6}

        # --- Блок выбора корневой папки ---
        root_frame = ttk.LabelFrame(self, text="Корневая папка с отчётами (\"Финансовые отчетности\")")
        root_frame.pack(fill="x", **padding)

        self.root_folder_var = tk.StringVar()
        root_entry = ttk.Entry(root_frame, textvariable=self.root_folder_var, state="readonly")
        root_entry.pack(side="left", fill="x", expand=True, padx=(10, 5), pady=8)

        ttk.Button(
            root_frame, text="Обзор...", command=self._choose_root_folder
        ).pack(side="left", padx=(0, 10), pady=8)

        # --- Блок выбора года и месяца ---
        period_frame = ttk.LabelFrame(self, text="Год и месяц для обработки")
        period_frame.pack(fill="x", **padding)

        ttk.Label(period_frame, text="Год:").grid(row=0, column=0, padx=10, pady=8, sticky="w")
        self.year_var = tk.StringVar()
        self.year_combo = ttk.Combobox(
            period_frame, textvariable=self.year_var, state="readonly", width=12
        )
        self.year_combo.grid(row=0, column=1, padx=(0, 20), pady=8, sticky="w")
        self.year_combo.bind("<<ComboboxSelected>>", self._on_year_selected)

        ttk.Label(period_frame, text="Месяц:").grid(row=0, column=2, padx=10, pady=8, sticky="w")
        self.month_var = tk.StringVar()
        self.month_combo = ttk.Combobox(
            period_frame, textvariable=self.month_var, state="readonly", width=12
        )
        self.month_combo.grid(row=0, column=3, padx=(0, 10), pady=8, sticky="w")

        # --- Шаг 1: кнопка конвертации ---
        step1_frame = ttk.LabelFrame(self, text="Шаг 1")
        step1_frame.pack(fill="x", **padding)

        self.convert_button = ttk.Button(
            step1_frame, text="1. Конвертировать PDF в PNG", command=self._start_conversion
        )
        self.convert_button.pack(side="left", padx=10, pady=8)

        self.conversion_status_label = ttk.Label(step1_frame, text="")
        self.conversion_status_label.pack(side="left", padx=10)

        # --- Шаг 2: кнопка извлечения данных ---
        step2_frame = ttk.LabelFrame(self, text="Шаг 2")
        step2_frame.pack(fill="x", **padding)

        # Кнопка Шага 2 изначально ЗАБЛОКИРОВАНА — станет доступна
        # только после успешного завершения Шага 1 (см. _on_conversion_finished).
        self.extract_button = ttk.Button(
            step2_frame,
            text="2. Извлечь данные (LLM)",
            command=self._start_extraction,
            state="disabled",
        )
        self.extract_button.pack(side="left", padx=10, pady=8)

        self.extraction_status_label = ttk.Label(step2_frame, text="")
        self.extraction_status_label.pack(side="left", padx=10)

        # --- Окно лога (общее для обоих шагов) ---
        log_frame = ttk.LabelFrame(self, text="Ход выполнения")
        log_frame.pack(fill="both", expand=True, **padding)

        self.log_text = tk.Text(log_frame, state="disabled", wrap="word")
        self.log_text.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=8)

        scrollbar = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        scrollbar.pack(side="right", fill="y", padx=(0, 10), pady=8)
        self.log_text.configure(yscrollcommand=scrollbar.set)

    def _restore_last_paths(self) -> None:
        """Подставляет в поле путь к корневой папке, выбранный в прошлый раз."""
        last_root = self._config.get("last_root_folder", "")

        if last_root and Path(last_root).exists():
            self.root_folder_var.set(last_root)
            self._refresh_years()

    # ------------------------------------------------------------------
    # Обработчики выбора папки и периода
    # ------------------------------------------------------------------

    def _choose_root_folder(self) -> None:
        folder = filedialog.askdirectory(title="Выберите корневую папку с отчётами")
        if not folder:
            return  # пользователь нажал "Отмена"

        self.root_folder_var.set(folder)
        update_config(last_root_folder=folder)
        self._refresh_years()

    def _refresh_years(self) -> None:
        """Сканирует корневую папку и обновляет список доступных годов."""
        root_folder = self.root_folder_var.get()
        years = list_available_years(root_folder)

        self.year_combo["values"] = years
        self.month_combo["values"] = []
        self.year_var.set("")
        self.month_var.set("")
        self._reset_pipeline_state()

        if not years:
            messagebox.showwarning(
                "Годы не найдены",
                "В выбранной папке не найдено ни одной папки-года "
                "(ожидались подпапки вида '2026', '2025' и т.д.)."
            )

    def _on_year_selected(self, event=None) -> None:
        """При выборе года — обновляет список доступных месяцев."""
        root_folder = self.root_folder_var.get()
        year = self.year_var.get()

        months = list_available_months(root_folder, year)
        self.month_combo["values"] = months
        self.month_var.set("")
        self._reset_pipeline_state()

        if not months:
            messagebox.showwarning(
                "Месяцы не найдены",
                f"В папке {year} не найдено ни одной папки-месяца "
                "(ожидались подпапки вида '01', '02' и т.д.)."
            )

    def _reset_pipeline_state(self) -> None:
        """
        Сбрасывает состояние Шага 2 при смене года/месяца/папки —
        нельзя запускать извлечение данных для нового месяца, если
        конвертация (Шаг 1) для него ещё не выполнялась.
        """
        self._last_conversion_summary = None
        self.extract_button.configure(state="disabled")
        self.extraction_status_label.configure(text="")

    # ------------------------------------------------------------------
    # ШАГ 1: конвертация PDF -> PNG
    # ------------------------------------------------------------------

    def _start_conversion(self) -> None:
        root_folder = self.root_folder_var.get()
        year = self.year_var.get()
        month = self.month_var.get()

        missing = []
        if not root_folder:
            missing.append("корневая папка")
        if not year:
            missing.append("год")
        if not month:
            missing.append("месяц")

        if missing:
            messagebox.showerror(
                "Не все поля заполнены",
                "Пожалуйста, укажите: " + ", ".join(missing)
            )
            return

        # Блокируем обе кнопки на время конвертации: кнопку Шага 1 —
        # чтобы не запустить обработку повторно поверх текущей; кнопку
        # Шага 2 — потому что результаты предыдущей конвертации (если
        # были) больше не актуальны, пока не завершится новая.
        self.convert_button.configure(state="disabled")
        self.extract_button.configure(state="disabled")
        self._clear_log()
        self.conversion_status_label.configure(text="Конвертация...")
        self.extraction_status_label.configure(text="")

        worker = threading.Thread(
            target=self._run_conversion_in_background,
            args=(root_folder, year, month),
            daemon=True,  # поток завершится вместе с программой
        )
        worker.start()

    def _run_conversion_in_background(self, root_folder, year, month) -> None:
        """
        Выполняется в ФОНОВОМ ПОТОКЕ. Не должна напрямую трогать виджеты
        tkinter — вместо этого кладёт сообщения в очередь self._log_queue,
        которую главный поток вычитывает в _poll_log_queue().
        """
        try:
            summary = process_month(
                root_folder=root_folder,
                year=year,
                month=month,
                progress_callback=self._log_queue.put,
            )
            # Кладём в очередь специальное сообщение с самим объектом
            # summary — он нужен главному потоку, чтобы сохранить его
            # для последующего Шага 2 (список банков с их картинками).
            self._log_queue.put(("__CONVERSION_DONE__", summary))
        except Exception as e:
            self._log_queue.put(f"Критическая ошибка конвертации: {e}")
            self._log_queue.put(("__CONVERSION_DONE__", None))

    def _on_conversion_finished(self, summary) -> None:
        self.convert_button.configure(state="normal")

        if summary is None:
            self.conversion_status_label.configure(text="Завершено с ошибкой")
            return

        self._last_conversion_summary = summary
        self.conversion_status_label.configure(
            text=f"Готово: {summary.successful} / {summary.total_banks} банков"
        )

        # Разрешаем переход к Шагу 2, только если есть хотя бы один
        # успешно сконвертированный банк — иначе извлекать нечего.
        if summary.successful > 0:
            self.extract_button.configure(state="normal")
        else:
            self._append_log(
                "Ни один банк не сконвертирован успешно — "
                "Шаг 2 (извлечение данных) недоступен."
            )

    # ------------------------------------------------------------------
    # ШАГ 2: извлечение данных (пока заглушка вместо реального LLM)
    # ------------------------------------------------------------------

    def _start_extraction(self) -> None:
        if self._last_conversion_summary is None:
            # На практике сюда не должны попасть, т.к. кнопка неактивна
            # до успешной конвертации, но проверка не помешает.
            messagebox.showerror(
                "Нет данных для извлечения",
                "Сначала выполните Шаг 1 — конвертацию PDF в PNG."
            )
            return

        self.convert_button.configure(state="disabled")
        self.extract_button.configure(state="disabled")
        self.extraction_status_label.configure(text="Извлечение данных...")

        bank_image_folders = get_bank_image_folders(self._last_conversion_summary)

        worker = threading.Thread(
            target=self._run_extraction_in_background,
            args=(bank_image_folders,),
            daemon=True,
        )
        worker.start()

    def _run_extraction_in_background(self, bank_image_folders: dict) -> None:
        """
        Выполняется в ФОНОВОМ ПОТОКЕ. Извлекает данные (пока заглушка,
        см. extraction.py), после чего удаляет временную папку с PNG —
        она больше не нужна после того, как данные извлечены.
        """
        try:
            results = extract_all_banks(
                bank_image_folders,
                progress_callback=self._log_queue.put,
            )

            # Временные картинки больше не нужны — данные уже извлечены.
            self._log_queue.put(
                f"Удаляю временную папку с картинками ({get_temp_root()})..."
            )
            clear_temp_folder()
            self._log_queue.put("Временная папка удалена.")

            self._log_queue.put(
                "ПРИМЕЧАНИЕ: экспорт в Excel пока не реализован — "
                "ждём готовый шаблон. Извлечённые данные показаны только в логе."
            )

            self._log_queue.put(("__EXTRACTION_DONE__", results))
        except Exception as e:
            self._log_queue.put(f"Критическая ошибка извлечения: {e}")
            self._log_queue.put(("__EXTRACTION_DONE__", None))

    def _on_extraction_finished(self, results) -> None:
        self.convert_button.configure(state="normal")

        if results is None:
            self.extraction_status_label.configure(text="Завершено с ошибкой")
            # Оставляем кнопку Шага 2 недоступной — состояние сброшено,
            # нужно заново запустить Шаг 1 для этого месяца.
            self._last_conversion_summary = None
            return

        successful = sum(1 for r in results if r.status == "ok")
        self.extraction_status_label.configure(
            text=f"Готово: {successful} / {len(results)} банков (заглушка)"
        )

        # После завершения Шага 2 сбрасываем состояние — временные
        # картинки удалены, повторно нажать "Извлечь данные" без новой
        # конвертации уже нельзя (нечего извлекать).
        self._last_conversion_summary = None
        self.extract_button.configure(state="disabled")

    # ------------------------------------------------------------------
    # Общая инфраструктура: очередь сообщений и текстовый лог
    # ------------------------------------------------------------------

    def _poll_log_queue(self) -> None:
        """
        Периодически проверяет очередь сообщений от фонового потока
        и переносит их в текстовое окно лога. Это единственное безопасное
        место, где можно обновлять виджеты tkinter на основе того,
        что происходит в фоновом потоке.

        Сообщения бывают двух видов:
          - обычная строка -> просто добавляется в лог
          - кортеж ("__CONVERSION_DONE__", summary) или
            ("__EXTRACTION_DONE__", results) -> сигнал о завершении
            одного из шагов, обрабатывается отдельно
        """
        try:
            while True:
                message = self._log_queue.get_nowait()

                if isinstance(message, tuple):
                    tag, payload = message
                    if tag == "__CONVERSION_DONE__":
                        self._on_conversion_finished(payload)
                    elif tag == "__EXTRACTION_DONE__":
                        self._on_extraction_finished(payload)
                else:
                    self._append_log(message)
        except queue.Empty:
            pass

        self.after(100, self._poll_log_queue)

    def _append_log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")  # автопрокрутка вниз
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")


def main() -> None:
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
