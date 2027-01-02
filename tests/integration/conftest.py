"""Ensure Qt deferred deletions flush cleanly between integration tests."""

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QCoreApplication, QEvent


@pytest.fixture(autouse=True)
def _flush_qt_deferred_deletes() -> Iterator[None]:
    """Process DeferredDelete events after widget fixtures tear down.

    QApplication.processEvents() does not flush QEvent.DeferredDelete posted by
    deleteLater(). Leaving pending C++ widget deletions queued across tests lets
    Python cyclic GC race with Shiboken wrapper teardown during a later test.
    """
    yield
    app = QCoreApplication.instance()
    if app is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
