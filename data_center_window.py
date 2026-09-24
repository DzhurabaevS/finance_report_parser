"""
data_center_window.py
----------------------
Отдельное окно программы — "Данные и отчёты". Здесь пользователь,
далёкий от IT, может:

1. Увидеть сводку — сколько банков и за какие месяцы накоплено в базе.
2. Создать новый отчёт (Excel или CSV) за выбранный период — одной кнопкой.
3. Увидеть список ВСЕХ уже созданных отчётов (не только последнего) —
   с датой создания и размером, как в обычном файловом менеджере.
4. "Скачать" любой из них — то есть скопировать в удобное место
   (Рабочий стол, флешка, сетевая папка) — или открыть сразу в Excel.
5. Удалить ненужные старые отчёты, если накопилось слишком много.

Это отдельное окно (Toplevel), открывается кнопкой из главного окна
программы — не мешает основному процессу конвертации/извлечения.
"""

import os
import platform
import subprocess
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import storage
from excel_export import export_to_csv, export_to_excel
from exports_manager import (
    copy_file_to,
    delete_export_file,
    generate_export_filename,
    list_export_files,
)

ALL_PERIODS_LABEL = "Все периоды"


class DataCenterWindow(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Данные и отчёты")
        self.geometry("820x640")
        self.minsize(700, 500)

        self._build_widgets()
        self._refresh_summary()
        self._refresh_period_options()
        self._refresh_files_list()

    # ------------------------------------------------------------------
    # Построение интерфейса
    # ------------------------------------------------------------------

    def _build_widgets(self) -> None:
        padding = {"padx": 10, "pady": 6}

        # --- Сводка по базе данных ---
        summary_frame = ttk.LabelFrame(self, text="Что накоплено в базе")
        summary_frame.pack(fill="x", **padding)

        self.summary_label = ttk.Label(summary_frame, text="Загрузка...", justify="left")
        self.summary_label.pack(anchor="w", padx=10, pady=10)

        # --- Создание нового отчёта ---
        create_frame = ttk.LabelFrame(self, text="Создать новый отчёт")
        create_frame.pack(fill="x", **padding)

        ttk.Label(create_frame, text="Период:").grid(row=0, column=0, padx=10, pady=10, sticky="w")
        self.period_var = tk.StringVar()
        self.period_combo = ttk.Combobox(create_frame, textvariable=self.period_var, state="readonly", width=20)
        self.period_combo.grid(row=0, column=1, padx=(0, 20), pady=10, sticky="w")

        ttk.Button(
            create_frame, text="Создать Excel (.xlsx)", command=lambda: self._create_report("xlsx")
        ).grid(row=0, column=2, padx=5, pady=10)

        ttk.Button(
            create_frame, text="Создать CSV", command=lambda: self._create_report("csv")
        ).grid(row=0, column=3, padx=5, pady=10)

        # --- Список готовых отчётов ---
        files_frame = ttk.LabelFrame(self, text="Готовые отчёты")
        files_frame.pack(fill="both", expand=True, **padding)

        columns = ("name", "type", "size", "created")
        self.files_tree = ttk.Treeview(files_frame, columns=columns, show="headings", height=12)
        self.files_tree.heading("name", text="Имя файла")
        self.files_tree.heading("type", text="Тип")
        self.files_tree.heading("size", text="Размер")
        self.files_tree.heading("created", text="Создан")
        self.files_tree.column("name", width=320)
        self.files_tree.column("type", width=70, anchor="center")
        self.files_tree.column("size", width=90, anchor="e")
        self.files_tree.column("created", width=160, anchor="center")
        self.files_tree.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=10)

        scrollbar = ttk.Scrollbar(files_frame, command=self.files_tree.yview)
        scrollbar.pack(side="left", fill="y", pady=10)
        self.files_tree.configure(yscrollcommand=scrollbar.set)

        # --- Кнопки действий над выбранным файлом ---
        actions_frame = ttk.Frame(files_frame)
        actions_frame.pack(side="left", fill="y", padx=10, pady=10)

        ttk.Button(actions_frame, text="Открыть", command=self._open_selected_file).pack(fill="x", pady=3)
        ttk.Button(actions_frame, text="Скачать (сохранить как)...", command=self._download_selected_file).pack(fill="x", pady=3)
        ttk.Button(actions_frame, text="Удалить", command=self._delete_selected_file).pack(fill="x", pady=3)
        ttk.Button(actions_frame, text="Обновить список", command=self._refresh_files_list).pack(fill="x", pady=(20, 3))

    # ------------------------------------------------------------------
    # Сводка по базе
    # ------------------------------------------------------------------

    def _refresh_summary(self) -> None:
        periods = storage.get_available_periods()

        if not periods:
            self.summary_label.configure(text="База пока пуста — данных ещё не извлекали.")
            return

        all_data = storage.get_all_data()
        banks = sorted(set(row.bank_name for row in all_data))
        period_labels = [f"{y}-{m}" for y, m in periods]

        text = (
            f"Банков в базе: {len(banks)}\n"
            f"Периодов накоплено: {len(periods)}  ({period_labels[0]} — {period_labels[-1]})\n"
            f"Всего записей: {len(all_data)}"
        )
        self.summary_label.configure(text=text)

    def _refresh_period_options(self) -> None:
        periods = storage.get_available_periods()
        options = [ALL_PERIODS_LABEL] + [f"{y}-{m}" for y, m in periods]
        self.period_combo["values"] = options
        if options:
            self.period_combo.current(0)

    # ------------------------------------------------------------------
    # Создание нового отчёта
    # ------------------------------------------------------------------

    def _create_report(self, extension: str) -> None:
        period_label = self.period_var.get()
        if not period_label:
            messagebox.showerror("Не выбран период", "Выберите период из списка.")
            return

        if period_label == ALL_PERIODS_LABEL:
            rows = storage.get_all_data()
        else:
            year, month = period_label.split("-")
            rows = storage.get_data_for_period(year, month)

        if not rows:
            messagebox.showwarning("Нет данных", "За выбранный период данных в базе не найдено.")
            return

        output_path = generate_export_filename(period_label, extension)

        try:
            if extension == "xlsx":
                export_to_excel(rows, output_path)
            else:
                export_to_csv(rows, output_path)
        except Exception as e:
            messagebox.showerror("Ошибка создания отчёта", str(e))
            return

        messagebox.showinfo("Готово", f"Отчёт создан: {output_path.name}")
        self._refresh_files_list()

    # ------------------------------------------------------------------
    # Действия над готовыми файлами
    # ------------------------------------------------------------------

    def _refresh_files_list(self) -> None:
        for item in self.files_tree.get_children():
            self.files_tree.delete(item)

        for file_info in list_export_files():
            self.files_tree.insert("", "end", iid=str(file_info.path), values=(
                file_info.name,
                file_info.extension,
                f"{file_info.size_kb:.0f} КБ",
                file_info.created_at.strftime("%Y-%m-%d %H:%M"),
            ))

        self._refresh_summary()

    def _get_selected_path(self):
        selection = self.files_tree.selection()
        if not selection:
            messagebox.showinfo("Файл не выбран", "Сначала выберите файл в списке.")
            return None
        from pathlib import Path
        return Path(selection[0])

    def _open_selected_file(self) -> None:
        path = self._get_selected_path()
        if path is None:
            return

        try:
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":
                subprocess.run(["open", str(path)])
            else:
                subprocess.run(["xdg-open", str(path)])
        except Exception as e:
            messagebox.showerror("Не удалось открыть файл", str(e))

    def _download_selected_file(self) -> None:
        path = self._get_selected_path()
        if path is None:
            return

        destination = filedialog.asksaveasfilename(
            title="Сохранить файл как",
            initialfile=path.name,
            defaultextension=path.suffix,
        )
        if not destination:
            return

        try:
            copy_file_to(path, destination)
            messagebox.showinfo("Готово", f"Файл сохранён: {destination}")
        except Exception as e:
            messagebox.showerror("Ошибка сохранения", str(e))

    def _delete_selected_file(self) -> None:
        path = self._get_selected_path()
        if path is None:
            return

        confirmed = messagebox.askyesno(
            "Удалить файл?",
            f"Удалить {path.name}? Это действие нельзя отменить."
        )
        if not confirmed:
            return

        delete_export_file(path)
        self._refresh_files_list()
