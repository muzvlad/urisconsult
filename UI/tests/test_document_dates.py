"""
Тесты дат документов в UI (спека 070).

created_at — дата первой загрузки, updated_at — дата последней замены.
В карточке рядом с «Залит:» показывается «Обновлён:», если документ
перезаливался после первой загрузки.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.models import Worker
from src.services import DocumentInfo, DocumentService


class TestDocumentDatesPropagation:
    def test_service_passes_updated_at(self):
        """DocumentService прокидывает updated_at из ответа API."""
        api = MagicMock()
        api.get_documents.return_value = {
            'passport': [{'filename': 'pas.jpg', 'created_at': '2026-01-01T10:00:00',
                          'updated_at': '2026-02-01T12:30:00'}],
        }
        api.download_file.return_value = None

        flow_doc = SimpleNamespace(key='passport', label='Паспорт', prefix='pas')
        with patch('src.api_client.get_db_service', return_value=api), \
                patch('src.services.get_document_config',
                      return_value=({'Патент': [flow_doc]},
                                    {'passport': 'Паспорт'},
                                    {'passport': 'pas'})):
            service = DocumentService()
            docs = service.get_worker_documents(
                Worker(id='00001', name='Иванов Иван', citizenship='Патент'))

        passport = next(d for d in docs if d.doc_type == 'passport')
        assert passport.uploaded_at == '2026-01-01T10:00:00'
        assert passport.updated_at == '2026-02-01T12:30:00'


class TestDocumentViewerDates:
    def _labels(self, widget):
        texts = []
        for child in widget.winfo_children():
            texts.extend(_collect_labels(child))
        return texts

    def test_updated_label_shown_after_replace(self, tk_root):
        from src.widgets import DocumentViewer

        info = DocumentInfo(
            doc_type='passport', label='Паспорт', prefix='pas',
            filename='pas.jpg', exists=False,
            uploaded_at='2026-01-01T10:00:00',
            updated_at='2026-02-01T12:30:00',
        )
        viewer = DocumentViewer(tk_root, info)
        texts = self._labels(viewer)
        assert any(t.startswith('Залит:') for t in texts)
        assert any(t.startswith('Обновлён:') for t in texts)
        viewer.destroy()

    def test_no_updated_label_for_fresh_upload(self, tk_root):
        from src.widgets import DocumentViewer

        info = DocumentInfo(
            doc_type='passport', label='Паспорт', prefix='pas',
            filename='pas.jpg', exists=False,
            uploaded_at='2026-01-01T10:00:00',
            updated_at='2026-01-01T10:00:00',
        )
        viewer = DocumentViewer(tk_root, info)
        texts = self._labels(viewer)
        assert any(t.startswith('Залит:') for t in texts)
        assert not any(t.startswith('Обновлён:') for t in texts)
        viewer.destroy()


def _collect_labels(widget):
    import tkinter as tk
    texts = []
    if isinstance(widget, tk.Label):
        text = widget.cget('text')
        if text:
            texts.append(str(text))
    for child in widget.winfo_children():
        texts.extend(_collect_labels(child))
    return texts
