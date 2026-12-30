import sys
from PySide6.QtWidgets import QApplication
from foxy.ui.app_icon import create_app_icon
from foxy.ui.mainwindow import MainWindow
from foxy.ui.theme import STYLE


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Foxy Chess Analyzer")
    app.setWindowIcon(create_app_icon())
    app.setStyleSheet(STYLE)
    w = MainWindow()
    app.aboutToQuit.connect(w.service.shutdown)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
