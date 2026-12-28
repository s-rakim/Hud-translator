"""A text box in its own process that logs every edit. Used by typing_check."""
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QLineEdit

log = Path(sys.argv[1])
app = QApplication([])
box = QLineEdit()
box.setWindowTitle(sys.argv[2])
box.setGeometry(*map(int, sys.argv[3:7]))


def record(line: str) -> None:
    with log.open("a", encoding="utf-8") as file:
        file.write(line + "\n")


box.textEdited.connect(record)
box.returnPressed.connect(lambda: (record(box.text() + "<enter>"), box.clear()))
box.show()
box.activateWindow()
sys.exit(app.exec())
