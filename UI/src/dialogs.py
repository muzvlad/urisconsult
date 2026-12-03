"""
Диалоговые окна: отклонение, уведомления, подтверждения.
"""
from __future__ import annotations
import shutil
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from typing import Callable, Optional, List, Dict, Any
from pathlib import Path

from src.config import (get_config, get_document_config, normalize_citizenship,
                        FONT_FAMILY, format_date, parse_user_date,
                        HR_STATUS_KEYS, HR_STATUS_LABELS, hr_status_style,
                        _icon_path)
from src.models import Worker
from src.services import get_hr_doc_types, hr_attachment_entries
from src.api_client import get_db_service as get_api_client, APIError
from src.logging_config import log_error, log_exception


# ─── Диалог отклонения анкеты ───

class RejectDialog:
    """Диалог выбора полей для отклонения."""

    def __init__(self, parent: tk.Widget, worker: Worker,
                 on_confirm: Callable[[Worker, List[Dict[str, str]]], None]):
        self.worker = worker
        self.on_confirm = on_confirm
        self.config = get_config()
        self.doc_flows, self.doc_labels, self.doc_prefixes = get_document_config()

        self.dialog = tk.Toplevel(parent)
        self.dialog.title(f"Отклонить анкету #{worker.id}")
        self.dialog.configure(bg='#f0f0f0')
        self.dialog.transient(parent)
        self.dialog.grab_set()

        # Откладываем центрирование чтобы окно не моргало
        self.dialog.after(10, lambda: self._center_window(520, 650))
        self._build_ui()

    def _center_window(self, w: int, h: int) -> None:
        self.dialog.update_idletasks()
        sw = self.dialog.winfo_screenwidth()
        sh = self.dialog.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.dialog.geometry(f"{w}x{h}+{x}+{y}")

    def _build_ui(self) -> None:
        # Заголовок
        header = tk.Frame(self.dialog, bg='#2c3e50', pady=10)
        header.pack(fill=tk.X)
        tk.Label(header, text=f"❌ Отклонить анкету #{self.worker.id}",
                 font=(FONT_FAMILY, 14, 'bold'), bg='#2c3e50', fg='white').pack(pady=5)
        tk.Label(header, text=f"{self.worker.name}",
                 font=(FONT_FAMILY, 11), bg='#2c3e50', fg='#bbb').pack()

        tk.Label(self.dialog, text="Выберите поля для исправления:",
                 font=(FONT_FAMILY, 12, 'bold'), bg='#f0f0f0').pack(pady=(12, 2))

        # Прокручиваемый список чекбоксов
        list_frame = tk.Frame(self.dialog, bg='#f0f0f0')
        list_frame.pack(fill=tk.BOTH, expand=True, padx=15, pady=(10, 0))

        canvas = tk.Canvas(list_frame, bg='white', highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=canvas.yview)
        inner_frame = tk.Frame(canvas, bg='white')

        inner_frame.bind("<Configure>",
                         lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner_frame, anchor="nw", tags="inner")
        canvas.configure(yscrollcommand=scrollbar.set)

        def on_canvas_cfg(event):
            canvas.itemconfig("inner", width=event.width)
        canvas.bind("<Configure>", on_canvas_cfg)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        canvas.bind("<MouseWheel>",
                    lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        # Поля для выбора
        self.vars: Dict[str, tk.BooleanVar] = {}
        self.comments: Dict[str, tk.Entry] = {}

        fields = [
            ('name', 'ФИО'), ('citizenship', 'Категория'), ('gender', 'Пол'),
            ('date', 'Дата рождения'), ('manager', 'Менеджер'), ('object', 'Объект'),
            ('customer', 'Заказчик'), ('object_address', 'Адрес'), ('position', 'Должность'),
            ('phone_main', 'Основной телефон'), ('phone_additional', 'Доп. телефон'),
        ]

        # Добавляем документы из конфига для данной категории
        citizenship = self.worker.citizenship
        normalized = normalize_citizenship(citizenship)

        # Документы из конфига для данной категории
        if normalized in self.doc_flows:
            for doc in self.doc_flows[normalized]:
                fields.append((doc.key, f"[Док] {doc.label}"))
        else:
            log_error(f" citizenship '{normalized}' not found in doc_flows")

        for key, label in fields:
            row = tk.Frame(inner_frame, bg='white')
            row.pack(fill=tk.X, padx=10, pady=1)

            var = tk.BooleanVar()
            self.vars[key] = var
            cb = tk.Checkbutton(row, text=label, variable=var,
                                bg='white', font=(FONT_FAMILY, 10), anchor='w')
            cb.pack(anchor=tk.W, fill=tk.X)

            entry = tk.Entry(row, bg='white', font=(FONT_FAMILY, 9), state='disabled',
                             disabledforeground='#aaa')
            entry.pack(fill=tk.X, padx=(25, 5), pady=(0, 2))
            self.comments[key] = entry

            var.trace_add('write', lambda *_, v=var, e=entry: _toggle_comment(v, e))

        def _toggle_comment(var, entry):
            if var.get():
                entry.config(state='normal')
            else:
                entry.config(state='disabled')

        # Кнопки внизу (всегда видны)
        btn_frame = tk.Frame(self.dialog, bg='#f0f0f0', pady=10)
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM)

        def do_reject():
            selected = []
            for key, var in self.vars.items():
                if var.get():
                    comment = self.comments[key].get().strip() if key in self.comments else ''
                    selected.append({'key': key, 'comment': comment})
            if not selected:
                messagebox.showwarning("Внимание", "Выберите хотя бы одно поле!", parent=self.dialog)
                return
            self.dialog.destroy()
            self.on_confirm(self.worker, selected)

        tk.Button(btn_frame, text="Отмена", command=self.dialog.destroy,
                  bg=self.config.accent_gray, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=16, relief=tk.FLAT, cursor='hand2'
                  ).pack(side=tk.LEFT, padx=(15, 5))

        tk.Button(btn_frame, text="Отклонить и отправить",
                  command=do_reject,
                  bg=self.config.accent_red, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=15, relief=tk.FLAT, cursor='hand2'
                  ).pack(side=tk.RIGHT, padx=(5, 15))


# ─── Окно уведомлений ───

class NotificationsWindow:
    """Окно со списком новых (pending) анкет."""

    def __init__(self, parent: tk.Widget,
                 on_refresh: Callable[[], None],
                 on_accept: Callable[[Worker], None],
                 on_reject: Callable[[Worker], None],
                 on_view: Callable[[Worker], None],
                 editable: bool = True):
        self.parent = parent
        self.on_refresh = on_refresh
        self.on_accept = on_accept
        self.on_reject = on_reject
        self.on_view = on_view
        self.editable = editable
        self.config = get_config()
        self.api = get_api_client()
        # Защита от двойного клика по «Принять»/«Отклонить»
        self._busy = False

        self.window = tk.Toplevel(parent)
        self.window.title("Новые анкеты")
        self.window.configure(bg='#f0f0f0')
        self.window.transient(parent)
        self.window.grab_set()
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        # Откладываем центрирование чтобы окно не моргало
        self.window.after(10, lambda: self._center_window(900, 600))
        self._build_ui()
        self.reload()

    def _center_window(self, w: int, h: int) -> None:
        self.window.update_idletasks()
        sw = self.window.winfo_screenwidth()
        sh = self.window.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.window.geometry(f"{w}x{h}+{x}+{y}")

    def _build_ui(self) -> None:
        # Заголовок
        header = tk.Frame(self.window, bg='#2c3e50', pady=10)
        header.pack(fill=tk.X)

        self.title_label = tk.Label(header, text="🔔 Новые анкеты",
                                    font=(FONT_FAMILY, 14, 'bold'), bg='#2c3e50', fg='white')
        self.title_label.pack(side=tk.LEFT, padx=15)

        tk.Button(header, text="Закрыть", command=self.close,
                  bg=self.config.accent_red, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=12, relief=tk.FLAT).pack(side=tk.RIGHT, padx=15)

        # Область прокрутки
        canvas = tk.Canvas(self.window, bg='#f0f0f0')
        scrollbar = ttk.Scrollbar(self.window, orient="vertical", command=canvas.yview)
        self.scroll_frame = tk.Frame(canvas, bg='#f0f0f0')

        self.scroll_frame.bind("<Configure>",
                               lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        canvas.bind("<MouseWheel>",
                    lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

    def reload(self) -> bool:
        """Перезагрузить список pending анкет без пересоздания окна."""
        try:
            pending = self.api.get_workers(status='pending')
        except ConnectionError:
            messagebox.showerror("Ошибка", "Сервер недоступен", parent=self.window)
            return False
        except Exception as e:
            log_exception("Ошибка загрузки уведомлений")
            messagebox.showerror("Ошибка", f"Ошибка загрузки: {e}", parent=self.window)
            return False

        for child in self.scroll_frame.winfo_children():
            child.destroy()
        self.title_label.config(text=f"🔔 Новые анкеты ({len(pending)})")

        if not pending:
            tk.Label(self.scroll_frame, text="Нет новых анкет",
                     font=(FONT_FAMILY, 12), bg='#f0f0f0', fg='#666').pack(expand=True)
            return True

        for worker in pending:
            self._create_card(worker)
        return True

    def close(self) -> None:
        """Закрыть окно уведомлений."""
        try:
            if self.window.winfo_exists():
                self.window.destroy()
        except Exception:
            pass

    def _create_card(self, worker: Worker) -> None:
        """Создать карточку анкеты."""
        from src.widgets import WorkerCardWidget

        def on_accept(w):
            self._handle_accept(w)

        def on_reject(w):
            RejectDialog(self.window, w, lambda wk, reasons: self._handle_reject(wk, reasons))

        def on_view(w):
            self.window.destroy()
            self.on_view(w)

        WorkerCardWidget(
            self.scroll_frame, worker,
            on_accept=on_accept,
            on_reject=on_reject,
            on_view=on_view,
            editable=self.editable,
        ).pack(fill=tk.X, padx=10, pady=5)

    def _handle_accept(self, worker: Worker) -> None:
        """Обработка принятия анкеты."""
        if self._busy:
            messagebox.showwarning("Подождите",
                                   "Операция уже выполняется — дождитесь окончания.",
                                   parent=self.window)
            return
        self._busy = True
        try:
            if self.api.accept_worker(worker.id):
                messagebox.showinfo("Готово", f"Анкета #{worker.id} принята!", parent=self.window)
                self.on_refresh()
                if self.window.winfo_exists():
                    self.reload()
            else:
                messagebox.showerror("Ошибка", "Не удалось обновить статус", parent=self.window)
        except ConnectionError:
            messagebox.showerror("Ошибка", "Сервер недоступен", parent=self.window)
        except Exception as e:
            log_exception(f"Error accepting worker {worker.id}")
            messagebox.showerror("Ошибка", f"Ошибка: {e}", parent=self.window)
        finally:
            self._busy = False

    def _handle_reject(self, worker: Worker, reasons: List[str]) -> None:
        """Обработка отклонения анкеты — бот отправит уведомление через 60 сек."""
        if self._busy:
            messagebox.showwarning("Подождите",
                                   "Операция уже выполняется — дождитесь окончания.",
                                   parent=self.window)
            return
        self._busy = True
        try:
            if self.api.reject_worker(worker.id, reasons):
                messagebox.showinfo("Готово",
                                    f"Анкета #{worker.id} отклонена.\n"
                                    f"Клиент получит уведомление в Telegram.",
                                    parent=self.window)
                self.on_refresh()
                if self.window.winfo_exists():
                    self.reload()
            else:
                messagebox.showerror("Ошибка", "Не удалось обновить статус", parent=self.window)
        except ConnectionError:
            messagebox.showerror("Ошибка", "Сервер недоступен", parent=self.window)
        except Exception as e:
            log_exception(f"Error rejecting worker {worker.id}")
            messagebox.showerror("Ошибка", f"Ошибка: {e}", parent=self.window)
        finally:
            self._busy = False


# ─── Диалог подтверждения ───

def ask_yes_no(parent: tk.Widget, title: str, message: str) -> bool:
    """Диалог Да/Нет."""
    return messagebox.askyesno(title, message, parent=parent)


def show_info(parent: tk.Widget, title: str, message: str) -> None:
    """Информационное сообщение."""
    messagebox.showinfo(title, message, parent=parent)


def show_warning(parent: tk.Widget, title: str, message: str) -> None:
    """Предупреждение."""
    messagebox.showwarning(title, message, parent=parent)


def show_error(parent: tk.Widget, title: str, message: str) -> None:
    """Ошибка."""
    messagebox.showerror(title, message, parent=parent)


# ─── Диалог редактирования сотрудника ───

class EditDialog:
    """Диалог редактирования всех полей сотрудника."""

    def __init__(self, parent: tk.Widget, worker: Worker,
                 on_save: Callable[[Dict[str, str]], bool]):
        self.worker = worker
        self.on_save = on_save
        self.config = get_config()

        self.dialog = tk.Toplevel(parent)
        self.dialog.title(f"Редактировать анкету #{worker.id}")
        self.dialog.configure(bg='#f0f0f0')
        self.dialog.transient(parent)
        self.dialog.grab_set()

        self._center_window(550, 650)
        self._build_ui()

    def _center_window(self, w: int, h: int) -> None:
        self.dialog.update_idletasks()
        sw = self.dialog.winfo_screenwidth()
        sh = self.dialog.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.dialog.geometry(f"{w}x{h}+{x}+{y}")

    def _build_ui(self) -> None:
        header = tk.Frame(self.dialog, bg='#2c3e50', pady=10)
        header.pack(fill=tk.X)
        tk.Label(header, text=f"✏️ Редактировать анкету #{self.worker.id}",
                 font=(FONT_FAMILY, 14, 'bold'), bg='#2c3e50', fg='white').pack(pady=5)
        tk.Label(header, text=self.worker.name,
                 font=(FONT_FAMILY, 11), bg='#2c3e50', fg='#bbb').pack()

        # Прокручиваемая область
        canvas_frame = tk.Frame(self.dialog, bg='#f0f0f0')
        canvas_frame.pack(fill=tk.BOTH, expand=True, padx=15, pady=10)

        canvas = tk.Canvas(canvas_frame, bg='white', highlightthickness=0)
        scrollbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg='white')

        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw", tags="inner")
        canvas.configure(yscrollcommand=scrollbar.set)

        def on_canvas_cfg(event):
            canvas.itemconfig("inner", width=event.width)
        canvas.bind("<Configure>", on_canvas_cfg)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        canvas.bind("<MouseWheel>",
                    lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        # Поля для редактирования
        fields = [
            ('name', 'ФИО'),
            ('citizenship', 'Категория'),
            ('gender', 'Пол'),
            ('date', 'Дата рождения'),
            ('manager', 'Менеджер'),
            ('object', 'Объект'),
            ('customer', 'Заказчик'),
            ('object_address', 'Адрес объекта'),
            ('position', 'Должность'),
            ('phone_main', 'Основной телефон'),
            ('phone_additional', 'Доп. телефон'),
        ]

        self.entries: Dict[str, tk.Entry] = {}
        for key, label in fields:
            row = tk.Frame(inner, bg='white')
            row.pack(fill=tk.X, padx=10, pady=3)
            tk.Label(row, text=f"{label}:", bg='white', font=(FONT_FAMILY, 10, 'bold'),
                     width=18, anchor='w').pack(side=tk.LEFT)
            entry = tk.Entry(row, font=(FONT_FAMILY, 10))
            entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
            entry.insert(0, getattr(self.worker, key, '') or '')
            self.entries[key] = entry

        # Кнопки
        btn_frame = tk.Frame(self.dialog, bg='#f0f0f0', pady=10)
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM)

        tk.Button(btn_frame, text="Отмена", command=self.dialog.destroy,
                  bg=self.config.accent_gray, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=16, relief=tk.FLAT, cursor='hand2'
                  ).pack(side=tk.LEFT, padx=(15, 5))

        tk.Button(btn_frame, text="Сохранить",
                  command=self._save,
                  bg=self.config.accent_green, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=15, relief=tk.FLAT, cursor='hand2'
                  ).pack(side=tk.RIGHT, padx=(5, 15))

    def _save(self) -> None:
        """Сохранить изменения.

        Окно закрывается только после подтверждения сервера: при ошибке
        введённые данные остаются на месте, их можно повторить.
        """
        values = {key: entry.get().strip() for key, entry in self.entries.items()}
        if self.on_save(values):
            self.dialog.destroy()


# ─── Диалог добавления встречи ───

class MeetingDialog:
    """Диалог добавления встречи сотруднику."""

    def __init__(self, parent: tk.Widget, worker: Worker,
                 on_added: Callable[[], None]):
        self.worker = worker
        self.on_added = on_added
        self.api = get_api_client()
        self.config = get_config()

        self.dialog = tk.Toplevel(parent)
        self.dialog.title(f"Новая встреча — {worker.name}")
        self.dialog.configure(bg='#f0f0f0')
        self.dialog.transient(parent)
        self.dialog.grab_set()

        self._center_window(520, 430)
        self._build_ui()

    def _center_window(self, w: int, h: int) -> None:
        self.dialog.update_idletasks()
        sw = self.dialog.winfo_screenwidth()
        sh = self.dialog.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.dialog.geometry(f"{w}x{h}+{x}+{y}")

    def _build_ui(self) -> None:
        header = tk.Frame(self.dialog, bg='#2c3e50', pady=10)
        header.pack(fill=tk.X)
        tk.Label(header, text=f"📅 Новая встреча",
                 font=(FONT_FAMILY, 13, 'bold'), bg='#2c3e50', fg='white').pack()
        tk.Label(header, text=self.worker.name,
                 font=(FONT_FAMILY, 10), bg='#2c3e50', fg='#bbb').pack()

        # Кнопки первыми (side=BOTTOM), чтобы заняли место
        btn_frame = tk.Frame(self.dialog, bg='#f0f0f0', pady=10)
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM)

        tk.Button(btn_frame, text="Отмена", command=self.dialog.destroy,
                  bg=self.config.accent_gray, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=16, relief=tk.FLAT, cursor='hand2'
                  ).pack(side=tk.LEFT, padx=(15, 5))

        tk.Button(btn_frame, text="Добавить",
                  command=self._save,
                  bg=self.config.accent_green, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=15, relief=tk.FLAT, cursor='hand2'
                  ).pack(side=tk.RIGHT, padx=(5, 15))

        # Форма заполняет оставшееся пространство
        form = tk.Frame(self.dialog, bg='#f0f0f0', padx=20, pady=15)
        form.pack(fill=tk.BOTH, expand=True)

        tk.Label(form, text="Дата и время (дд.мм.гггг чч:мм):",
                 font=(FONT_FAMILY, 10), bg='#f0f0f0').pack(anchor=tk.W)
        dt_row = tk.Frame(form, bg='#f0f0f0')
        dt_row.pack(fill=tk.X, pady=(0, 10))
        self.date_entry = tk.Entry(dt_row, font=(FONT_FAMILY, 11), width=15)
        self.date_entry.pack(side=tk.LEFT, padx=(0, 5))
        self.date_entry.insert(0, __import__('datetime').date.today().strftime('%d.%m.%Y'))
        self.time_entry = tk.Entry(dt_row, font=(FONT_FAMILY, 11), width=8)
        self.time_entry.pack(side=tk.LEFT)
        self.time_entry.insert(0, __import__('datetime').datetime.now().strftime('%H:%M'))

        tk.Label(form, text="Примечание:", font=(FONT_FAMILY, 10), bg='#f0f0f0').pack(anchor=tk.W)
        self.note_text = tk.Text(form, font=(FONT_FAMILY, 11), width=50, height=6, wrap=tk.WORD)
        self.note_text.pack(fill=tk.BOTH, expand=True, pady=(0, 5))

    def _save(self) -> None:
        if getattr(self, '_saving', False):
            return  # защита от повторного клика «Сохранить»
        date_text = self.date_entry.get().strip()
        time_str = self.time_entry.get().strip()
        iso_date = parse_user_date(date_text)
        if not iso_date:
            messagebox.showwarning("Внимание", "Дата должна быть в формате дд.мм.гггг",
                                   parent=self.dialog)
            return
        if len(time_str) != 5 or time_str[2] != ':':
            messagebox.showwarning("Ошибка", "Время должно быть в формате чч:мм",
                                   parent=self.dialog)
            return
        try:
            from datetime import datetime
            datetime.strptime(time_str, "%H:%M")
        except ValueError:
            messagebox.showwarning("Ошибка", "Время должно быть в формате чч:мм",
                                   parent=self.dialog)
            return
        date_value = f"{date_text} {time_str}"
        note = self.note_text.get("1.0", tk.END).strip()
        self._saving = True
        try:
            if not self.api.add_meeting(self.worker.id, date_value, note):
                messagebox.showerror("Ошибка", "Не удалось добавить встречу",
                                     parent=self.dialog)
                return
            self.dialog.destroy()
            self.on_added()
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось добавить встречу:\n{e}", parent=self.dialog)
        finally:
            self._saving = False

# ─── Комментарий ───

class NoteDialog:
    """Диалог добавления/изменения комментария."""

    def __init__(self, parent: tk.Widget, worker: Worker,
                 on_save: Callable[[str], bool],
                 note: Optional[dict] = None):
        self.worker = worker
        self.on_save = on_save
        self.note = note
        self.config = get_config()

        self.dialog = tk.Toplevel(parent)
        title = "Изменить комментарий" if note else "Новый комментарий"
        self.dialog.title(f"{title} — {worker.name}")
        self.dialog.configure(bg='#f0f0f0')
        self.dialog.transient(parent)
        self.dialog.grab_set()
        self.dialog.after(10, lambda: self._center_window(520, 340))
        self._build_ui()

    def _center_window(self, w: int, h: int) -> None:
        self.dialog.update_idletasks()
        sw = self.dialog.winfo_screenwidth()
        sh = self.dialog.winfo_screenheight()
        self.dialog.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _build_ui(self) -> None:
        header = tk.Frame(self.dialog, bg='#2c3e50', pady=10)
        header.pack(fill=tk.X)
        text = "Изменить комментарий" if self.note else "Новый комментарий"
        tk.Label(header, text=text, font=(FONT_FAMILY, 13, 'bold'),
                 bg='#2c3e50', fg='white').pack()
        tk.Label(header, text=self.worker.name, font=(FONT_FAMILY, 10),
                 bg='#2c3e50', fg='#bbb').pack()

        form = tk.Frame(self.dialog, bg='#f0f0f0', padx=20, pady=15)
        form.pack(fill=tk.BOTH, expand=True)
        self.text = tk.Text(form, height=6, width=50, wrap=tk.WORD, font=(FONT_FAMILY, 10))
        self.text.pack(fill=tk.BOTH, expand=True)
        if self.note:
            self.text.insert('1.0', self.note.get('text', ''))
        self.text.focus_set()

        btn_frame = tk.Frame(self.dialog, bg='#f0f0f0', pady=10)
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Button(btn_frame, text="Отмена", command=self.dialog.destroy,
                  bg=self.config.accent_gray, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=16, relief=tk.FLAT, cursor='hand2').pack(side=tk.LEFT, padx=(15, 5))
        tk.Button(btn_frame, text="Сохранить", command=self._save,
                  bg=self.config.accent_green, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=15, relief=tk.FLAT, cursor='hand2').pack(side=tk.RIGHT, padx=(5, 15))

    def _save(self) -> None:
        text = self.text.get('1.0', tk.END).strip()
        if not text:
            messagebox.showwarning("Внимание", "Комментарий не может быть пустым",
                                   parent=self.dialog)
            return
        # Окно закрывается только после подтверждения сервера
        if self.on_save(text):
            self.dialog.destroy()


# ─── Юридическое лицо ───

class LegalEntityDialog:
    """Диалог изменения юридического лица."""

    def __init__(self, parent: tk.Widget, worker: Worker,
                 on_save: Callable[[str], bool]):
        self.worker = worker
        self.on_save = on_save
        self.config = get_config()

        self.dialog = tk.Toplevel(parent)
        self.dialog.title(f"Юр. лицо — {worker.name}")
        self.dialog.configure(bg='#f0f0f0')
        self.dialog.transient(parent)
        self.dialog.grab_set()
        self.dialog.after(10, lambda: self._center_window(460, 230))
        self._build_ui()

    def _center_window(self, w: int, h: int) -> None:
        self.dialog.update_idletasks()
        sw = self.dialog.winfo_screenwidth()
        sh = self.dialog.winfo_screenheight()
        self.dialog.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _build_ui(self) -> None:
        header = tk.Frame(self.dialog, bg='#2c3e50', pady=10)
        header.pack(fill=tk.X)
        tk.Label(header, text="Юридическое лицо", font=(FONT_FAMILY, 13, 'bold'),
                 bg='#2c3e50', fg='white').pack()
        tk.Label(header, text=self.worker.name, font=(FONT_FAMILY, 10),
                 bg='#2c3e50', fg='#bbb').pack()

        form = tk.Frame(self.dialog, bg='#f0f0f0', padx=20, pady=15)
        form.pack(fill=tk.BOTH, expand=True)
        self.entry = tk.Entry(form, font=(FONT_FAMILY, 11))
        self.entry.pack(fill=tk.X)
        self.entry.insert(0, self.worker.legal_entity or '')
        self.entry.focus_set()

        btn_frame = tk.Frame(self.dialog, bg='#f0f0f0', pady=10)
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Button(btn_frame, text="Отмена", command=self.dialog.destroy,
                  bg=self.config.accent_gray, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=16, relief=tk.FLAT, cursor='hand2').pack(side=tk.LEFT, padx=(15, 5))
        tk.Button(btn_frame, text="Сохранить", command=self._save,
                  bg=self.config.accent_green, fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=15, relief=tk.FLAT, cursor='hand2').pack(side=tk.RIGHT, padx=(5, 15))

    def _save(self) -> None:
        value = self.entry.get().strip()
        # Окно закрывается только после подтверждения сервера
        if self.on_save(value):
            self.dialog.destroy()


# ─── Вход и пользователи (спека 062) ───

class LoginDialog:
    """Модальное окно входа: возвращает ответ API с токеном сессии."""

    def __init__(self, parent: tk.Widget | None, api):
        self.api = api
        self.result: Dict[str, Any] = {}

        # parent может быть None — тогда Toplevel создаётся без родителя
        self.window = tk.Toplevel(parent) if parent else tk.Toplevel()
        self.window.title("Вход в URIS Consult")
        self.window.configure(bg='#f0f0f0')
        # Установить нашу иконку вместо стандартного пера Python
        try:
            ico = _icon_path("icon.ico")
            self.window.iconbitmap(str(ico))
        except Exception:
            pass
        if parent:
            self.window.transient(parent)
        self.window.grab_set()
        self.window.resizable(False, False)
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        self.window.after(10, self._center_window)

        tk.Frame(self.window, bg='#2c3e50', height=60).pack(fill=tk.X)
        tk.Label(self.window, text="URIS Consult", font=(FONT_FAMILY, 16, 'bold'),
                 bg='#2c3e50', fg='white').place(x=20, y=16)

        form = tk.Frame(self.window, bg='#f0f0f0', padx=25, pady=20)
        form.pack(fill=tk.BOTH, expand=True)
        tk.Label(form, text="Логин:", bg='#f0f0f0', font=(FONT_FAMILY, 10)).pack(anchor=tk.W)
        self.login_var = tk.StringVar()
        tk.Entry(form, textvariable=self.login_var, font=(FONT_FAMILY, 11)).pack(
            fill=tk.X, pady=(2, 10))
        tk.Label(form, text="Пароль:", bg='#f0f0f0', font=(FONT_FAMILY, 10)).pack(anchor=tk.W)
        self.password_var = tk.StringVar()
        self.password_entry = tk.Entry(form, textvariable=self.password_var,
                                       show='*', font=(FONT_FAMILY, 11))
        self.password_entry.pack(fill=tk.X, pady=2)
        self.password_entry.bind('<Return>', lambda _e: self._submit())
        self.password_entry.focus_set()

        buttons = tk.Frame(self.window, bg='#f0f0f0', pady=12)
        buttons.pack(fill=tk.X)
        tk.Button(buttons, text="Войти", command=self._submit,
                  bg='#2c3e50', fg='white', font=(FONT_FAMILY, 10, 'bold'),
                  padx=18, relief=tk.FLAT, cursor='hand2').pack()

    def _center_window(self) -> None:
        self.window.update_idletasks()
        w, h = 360, 240
        sw = self.window.winfo_screenwidth()
        sh = self.window.winfo_screenheight()
        self.window.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def show(self) -> dict:
        """Показать окно и дождаться входа."""
        self.window.wait_window()
        return self.result

    def _close(self) -> None:
        self.result = {}
        self.window.destroy()

    def _submit(self) -> None:
        login = self.login_var.get().strip()
        password = self.password_var.get()
        if not login or not password:
            messagebox.showwarning("Внимание", "Введите логин и пароль",
                                   parent=self.window)
            return
        try:
            self.result = self.api.login(login, password)
        except APIError as e:
            messagebox.showerror("Ошибка входа", "Неверный логин или пароль",
                                 parent=self.window)
            self.password_var.set('')
            self.password_entry.focus_set()
            return
        except Exception as e:
            messagebox.showerror("Ошибка входа", f"Сервер недоступен: {e}",
                                 parent=self.window)
            return
        self.window.destroy()


class UsersDialog:
    """Управление пользователями: только для роли администратора."""

    def __init__(self, parent: tk.Widget, api):
        self.parent = parent
        self.api = api
        self.config = get_config()

        self.window = tk.Toplevel(parent)
        self.window.title("Пользователи")
        self.window.configure(bg='#f0f0f0')
        self.window.transient(parent)
        self.window.grab_set()
        # Убрать стандартный значок Tk в заголовке
        try:
            self.window.iconbitmap('')
        except Exception:
            pass
        self.window.after(10, lambda: self._center_window(520, 420))
        self._build_ui()
        self._load()

    def _center_window(self, w: int, h: int) -> None:
        self.window.update_idletasks()
        sw = self.window.winfo_screenwidth()
        sh = self.window.winfo_screenheight()
        self.window.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _build_ui(self) -> None:
        header = tk.Frame(self.window, bg='#2c3e50', pady=10)
        header.pack(fill=tk.X)
        tk.Label(header, text="Пользователи", font=(FONT_FAMILY, 14, 'bold'),
                 bg='#2c3e50', fg='white').pack(side=tk.LEFT, padx=15)

        self.listbox = tk.Listbox(self.window, font=(FONT_FAMILY, 10), height=8)
        self.listbox.pack(fill=tk.BOTH, expand=True, padx=15, pady=(12, 5))

        form = tk.LabelFrame(self.window, text="Новый пользователь", bg='#f0f0f0',
                             font=(FONT_FAMILY, 10, 'bold'), padx=10, pady=8)
        form.pack(fill=tk.X, padx=15, pady=5)
        self.login_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.role_var = tk.StringVar(value='Специалист')
        for label, var, is_password in (('Логин', self.login_var, False),
                                        ('Пароль', self.password_var, True)):
            row = tk.Frame(form, bg='#f0f0f0')
            row.pack(fill=tk.X, pady=2)
            tk.Label(row, text=f"{label}:", bg='#f0f0f0', width=8,
                     anchor='w', font=(FONT_FAMILY, 10)).pack(side=tk.LEFT)
            tk.Entry(row, textvariable=var, show='*' if is_password else '',
                     font=(FONT_FAMILY, 10)).pack(side=tk.LEFT, fill=tk.X, expand=True)
        role_row = tk.Frame(form, bg='#f0f0f0')
        role_row.pack(fill=tk.X, pady=2)
        tk.Label(role_row, text="Роль:", bg='#f0f0f0', width=8,
                 anchor='w', font=(FONT_FAMILY, 10)).pack(side=tk.LEFT)
        ttk.Combobox(role_row, textvariable=self.role_var, state='readonly',
                     values=['Специалист', 'Руководство'], width=16,
                     font=(FONT_FAMILY, 10)).pack(side=tk.LEFT)

        buttons = tk.Frame(self.window, bg='#f0f0f0')
        buttons.pack(fill=tk.X, padx=15, pady=(0, 18))
        
        btn_style = {
            'font': (FONT_FAMILY, 11, 'bold'),
            'padx': 22, 'pady': 10,
            'relief': tk.FLAT,
            'cursor': 'hand2'
        }
        
        tk.Button(buttons, text="Добавить", command=self._add,
                  bg=self.config.accent_green, fg='white', activebackground='#229954',
                  activeforeground='white', **btn_style).pack(side=tk.LEFT, padx=(0, 10))
        tk.Button(buttons, text="Удалить", command=self._delete,
                  bg=self.config.accent_red, fg='white', activebackground='#C0392B',
                  activeforeground='white', **btn_style).pack(side=tk.LEFT, padx=10)
        tk.Button(buttons, text="Закрыть", command=self.window.destroy,
                  bg=self.config.accent_gray, fg='white', activebackground='#7F8C8D',
                  activeforeground='white', **btn_style).pack(side=tk.RIGHT, padx=(10, 0))

    def _load(self) -> None:
        self.listbox.delete(0, tk.END)
        self._users = self.api.list_users()
        role_names = {'specialist': 'Специалист', 'manager': 'Руководство'}
        for user in self._users:
            role = role_names.get(user.get('role', ''), user.get('role', ''))
            # created_at из БД в ISO (YYYY-MM-DD HH:MM:SS) -> DD.MM.YYYY HH:MM
            created_raw = user.get('created_at', '')
            if created_raw:
                try:
                    from datetime import datetime
                    dt = datetime.fromisoformat(created_raw.replace('Z', '+00:00'))
                    created_fmt = dt.strftime('%d.%m.%Y %H:%M')
                except Exception:
                    created_fmt = created_raw
            else:
                created_fmt = ''
            self.listbox.insert(tk.END,
                                f"{user.get('login', '')} — {role} — создан: {created_fmt}")

    def _add(self) -> None:
        login = self.login_var.get().strip()
        password = self.password_var.get()
        role = 'specialist' if self.role_var.get() == 'Специалист' else 'manager'
        if len(login) < 3 or len(password) < 8:
            messagebox.showwarning("Внимание", "Логин от 3 символов, пароль от 8",
                                   parent=self.window)
            return
        try:
            if not self.api.create_user(login, password, role):
                show_error(self.window, "Ошибка", "Не удалось добавить пользователя")
                return
        except APIError as e:
            messagebox.showerror("Ошибка", e.message or "Не удалось добавить пользователя",
                                 parent=self.window)
            return
        self.login_var.set('')
        self.password_var.set('')
        self._load()

    def _delete(self) -> None:
        selection = self.listbox.curselection()
        if not selection:
            show_warning(self.window, "Внимание", "Выберите пользователя")
            return
        user = self._users[selection[0]]
        login = user.get('login', '')
        if not ask_yes_no(self.window, "Удаление", f"Удалить пользователя {login}?"):
            return
        try:
            self.api.delete_user(login)
        except APIError as e:
            messagebox.showerror("Ошибка", e.message or "Не удалось удалить пользователя",
                                 parent=self.window)
            return
        self._load()


# ─── Скрепка: HR-вложения карточки ───

class HRAttachmentsMenu:
    """Меню скрепки: открыть, скачать, добавить и удалить конкретный файл."""

    def __init__(self, parent: tk.Widget, worker: Worker, api,
                 doc_service, editable: bool, on_changed: Callable[[], None],
                 documents: Optional[Dict] = None):
        self.worker = worker
        self.api = api
        self.doc_service = doc_service
        self.on_changed = on_changed
        self.menu = tk.Menu(parent, tearoff=0)

        # Список документов загружается заранее (вне GUI-потока)
        if documents is None:
            documents = api.get_documents(worker.id)
        entries = hr_attachment_entries(documents,
                                        get_hr_doc_types(), editable)
        if not entries:
            self.menu.add_command(label="Нет вложений", state='disabled')
        for label, action, value in entries:
            self.menu.add_command(
                label=label,
                command=lambda a=action, v=value: self._run(a, v))
        self.menu.add_separator()
        self.menu.add_command(label="Закрыть", command=self.menu.grab_release)

    def show(self, x: int, y: int) -> None:
        """Показать меню у кнопки."""
        try:
            self.menu.tk_popup(x, y)
        finally:
            self.menu.grab_release()

    def _run(self, action: str, value: str) -> None:
        try:
            if action == 'open':
                path = self.api.download_file(self.worker.id, value)
                if path:
                    self.doc_service.open_file(path)
                else:
                    show_error(self.menu, "Ошибка", "Не удалось скачать файл")
            elif action == 'download':
                self._save_as(value)
            elif action == 'add':
                self._add(value)
            elif action == 'delete':
                self._delete(value)
        except APIError as e:
            show_error(self.menu, "Ошибка", e.message or str(e))
        except Exception as e:
            show_error(self.menu, "Ошибка", str(e))
        finally:
            if action in ('add', 'delete'):
                self.on_changed()

    def _save_as(self, filename: str) -> None:
        path = self.api.download_file(self.worker.id, filename)
        if not path:
            show_error(self.menu, "Ошибка", "Не удалось скачать файл")
            return
        target = filedialog.asksaveasfilename(initialfile=filename,
                                              title=f"Сохранить {filename}")
        if target:
            shutil.copy2(path, target)

    def _add(self, doc_type: str) -> None:
        file_path = filedialog.askopenfilename(
            title=f"Добавить: {get_hr_doc_types().get(doc_type, doc_type)}",
            filetypes=[("Изображения и PDF", "*.jpg *.jpeg *.png *.bmp *.gif *.pdf"),
                       ("Все файлы", "*.*")])
        if not file_path:
            return
        if not self.api.add_document(self.worker.id, doc_type, Path(file_path)):
            show_error(self.menu, "Ошибка", "Не удалось добавить вложение")

    def _delete(self, filename: str) -> None:
        if not ask_yes_no(self.menu, "Удаление",
                          f"Удалить вложение {filename}?\nЭто действие необратимо."):
            return
        if not self.api.delete_hr_document(self.worker.id, filename):
            show_error(self.menu, "Ошибка", "Не удалось удалить вложение")
