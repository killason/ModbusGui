import sys
import serial
import serial.tools.list_ports
from time import perf_counter, strftime
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QTextEdit,
    QPushButton, QLabel, QComboBox, QAction, QSplitter, QToolBar, QGroupBox,
    QGridLayout, QMessageBox, QCheckBox
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QPalette, QPixmap, QPainter, QColor
import json
import os
import datetime

class LedIndicator(QLabel):
    def __init__(self, color=Qt.red, diameter=18, parent=None):
        super().__init__(parent)
        self.diameter = diameter
        self.setFixedSize(diameter, diameter)
        self.setFrameStyle(QLabel.NoFrame)  
        self.setStyleSheet("border: none;") 
        self.setFocusPolicy(Qt.NoFocus)
        self.set_color(color)

    def set_color(self, color):
        pixmap = QPixmap(self.diameter, self.diameter)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(0, 0, self.diameter-1, self.diameter-1)
        painter.end()
        self.setPixmap(pixmap)

class SerialToolGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings_path = os.path.join(os.path.expanduser('~'), '.serial_tool_config.json')
        self.setWindowTitle("Serial Tool - RS485 / Modbus / SLIP")
        self.setMinimumSize(1200, 800)

        self.serial_port = None
        self.read_timer = QTimer()
        self.read_timer.timeout.connect(self.read_serial_data)

        self.displayFormat = 'HEX'
        self.decodeFormat = 'HEX'
        self.start_time = perf_counter()

        self.rx_timer = QTimer()
        self.rx_timer.setSingleShot(True)
        self.rx_timer.timeout.connect(lambda: self.set_indicator_color(self.indicators["RX"], Qt.red))

        self.tx_timer = QTimer()
        self.tx_timer.setSingleShot(True)
        self.tx_timer.timeout.connect(lambda: self.set_indicator_color(self.indicators["TX"], Qt.red))

        self._ports_last = []
        self.ports_timer = QTimer(self)
        self.ports_timer.timeout.connect(self.check_ports_update)
        self.ports_timer.start(1500)  # Проверять раз в 1.5 секунды

        self.log_file = None
        self.log_active = False
        self.log_start_time = None
        self.last_log_time = None
        self.log_filename = None

        self._createMenu()
        self._createToolbar()
        self._createUI()
        self.load_port_settings()

    def _createMenu(self):
        menuBar = self.menuBar()
        fileMenu = menuBar.addMenu("Файл")
        fileMenu.addAction(QAction("Новый проект", self))
        fileMenu.addAction(QAction("Открыть проект", self))
        fileMenu.addAction(QAction("Сохранить проект", self))
        fileMenu.addSeparator()
        fileMenu.addAction(QAction("Открыть лог", self))
        fileMenu.addAction(QAction("Сохранить лог", self))
        fileMenu.addSeparator()
        fileMenu.addAction(QAction("Выход", self))

        settingsMenu = menuBar.addMenu("Настройки")
        displaySettingsMenu = settingsMenu.addMenu("Настройки отображения данных")

        formatMenu = displaySettingsMenu.addMenu("Формат данных")
        for fmt in ["HEX", "ASCII", "DEC", "BIN"]:
            action = QAction(fmt, self)
            action.triggered.connect(lambda checked, f=fmt: self.set_display_format(f))
            formatMenu.addAction(action)

        decodeMenu = displaySettingsMenu.addMenu("Формат расшифровки")
        for fmt in ["HEX", "ASCII", "DEC", "BIN", "РАСШИФРОВКА"]:
            action = QAction(fmt, self)
            action.triggered.connect(lambda checked, f=fmt: self.set_decode_format(f))
            decodeMenu.addAction(action)

    def _createToolbar(self):
        toolbar = QToolBar("Управление")
        self.addToolBar(toolbar)

        # Кнопки Пуск, Пауза, Стоп
        self.playBtn = QPushButton("▶ Пуск")
        self.pauseBtn = QPushButton("⏸ Пауза")
        self.stopBtn = QPushButton("■ Стоп")
        toolbar.addWidget(self.playBtn)
        toolbar.addWidget(self.pauseBtn)
        toolbar.addWidget(self.stopBtn)

        self.portCombo = QComboBox()
        self.refresh_ports()
        toolbar.addWidget(QLabel("Порт: "))
        toolbar.addWidget(self.portCombo)

        self.baudCombo = QComboBox()
        self.baudCombo.addItems([
            "300", "600", "1200", "2400", "4800", "9600",
            "14400", "19200", "38400", "57600", "115200",
            "128000", "256000"
        ])
        toolbar.addWidget(QLabel("Скорость: "))
        toolbar.addWidget(self.baudCombo)

        self.dataBitsCombo = QComboBox()
        self.dataBitsCombo.addItems(["5", "6", "7", "8"])
        toolbar.addWidget(QLabel("Биты данных: "))
        toolbar.addWidget(self.dataBitsCombo)

        self.parityCombo = QComboBox()
        self.parityCombo.addItems(["None", "Even", "Odd", "Mark", "Space"])
        toolbar.addWidget(QLabel("Чётность: "))
        toolbar.addWidget(self.parityCombo)

        self.stopBitsCombo = QComboBox()
        self.stopBitsCombo.addItems(["1", "1.5", "2"])
        toolbar.addWidget(QLabel("Стоп-биты: "))
        toolbar.addWidget(self.stopBitsCombo)

        openPortBtn = QPushButton("Открыть порт")
        openPortBtn.clicked.connect(self.open_serial_port)
        toolbar.addWidget(openPortBtn)

        closePortBtn = QPushButton("Закрыть порт")
        closePortBtn.clicked.connect(self.close_serial_port)
        toolbar.addWidget(closePortBtn)

    def _createUI(self):
        centralWidget = QWidget()
        self.setCentralWidget(centralWidget)

        mainVLayout = QVBoxLayout()
        centralWidget.setLayout(mainVLayout)

        mainLayout = QHBoxLayout()
        mainVLayout.addLayout(mainLayout)

        splitter = QSplitter(Qt.Horizontal)
        mainLayout.addWidget(splitter)

        self.logWindow = QTextEdit()
        self.logWindow.setReadOnly(True)
        #self.logWindow.setPlaceholderText("Окно данных")
        splitter.addWidget(self.logWindow)

        self.decodeWindow = QTextEdit()
        self.decodeWindow.setReadOnly(True)
        #self.decodeWindow.setPlaceholderText("Окно расшифровки")
        splitter.addWidget(self.decodeWindow)

        splitter.setSizes([700, 500])

        rightPanel = QVBoxLayout()
        rightPanel.addWidget(QLabel("Режим приёма (Левое окно):"))
        self.receiveLeftCombo = QComboBox()
        self.receiveLeftCombo.addItems(["HEX", "ASCII", "DEC", "BIN"])
        rightPanel.addWidget(self.receiveLeftCombo)

        rightPanel.addWidget(QLabel("Режим приёма (Правое окно):"))
        self.receiveRightCombo = QComboBox()
        self.receiveRightCombo.addItems(["HEX", "ASCII", "DEC", "BIN", "РАСШИФРОВКА"])
        rightPanel.addWidget(self.receiveRightCombo)

        self.modeTransmitBtn = QPushButton("Режим передачи")
        self.masterEmulationBtn = QPushButton("Эмуляция мастера")
        self.slaveEmulationBtn = QPushButton("Эмуляция слейва")
        rightPanel.addWidget(self.modeTransmitBtn)
        rightPanel.addWidget(self.masterEmulationBtn)
        rightPanel.addWidget(self.slaveEmulationBtn)

        rightPanelWidget = QWidget()
        rightPanelWidget.setLayout(rightPanel)
        mainLayout.addWidget(rightPanelWidget)

        # Нижняя панель индикаторов и управления
        bottomPanel = QHBoxLayout()
        mainVLayout.addLayout(bottomPanel)

        indicatorGroup = QGroupBox("Сигналы порта")  # Новое название
        indicatorLayout = QGridLayout()
        self.indicators = {}
        line_labels = ["RTS", "CTS", "DSR", "DTR", "RI", "RX", "TX"]

        # --- Добавляем подписи над индикаторами ---
        for i, label in enumerate(line_labels):
            caption = QLabel(label)
            caption.setAlignment(Qt.AlignCenter)
            indicatorLayout.addWidget(caption, 0, i)

        # --- Добавляем сами индикаторы ---
        for i, label in enumerate(line_labels):
            led = LedIndicator(Qt.red)
            indicatorLayout.addWidget(led, 1, i)
            self.indicators[label] = led

        indicatorGroup.setLayout(indicatorLayout)
        indicatorGroup.setFixedHeight(80)
        bottomPanel.addWidget(indicatorGroup)

        controlGroup = QGroupBox("Управление портом")
        controlLayout = QGridLayout()
        self.rtsToggle = QCheckBox("RTS")
        self.dtrToggle = QCheckBox("DTR")
        controlLayout.addWidget(self.rtsToggle, 0, 0)
        controlLayout.addWidget(self.dtrToggle, 0, 1)
        controlGroup.setLayout(controlLayout)
        controlGroup.setFixedHeight(60)
        bottomPanel.addWidget(controlGroup)

        self.rtsToggle.stateChanged.connect(self.on_rts_toggle)
        self.dtrToggle.stateChanged.connect(self.on_dtr_toggle)

        self.playBtn.clicked.connect(self.start_logging)
        self.pauseBtn.clicked.connect(self.pause_logging)
        self.stopBtn.clicked.connect(self.stop_logging)

    def on_rts_toggle(self, state):
        if self.serial_port and self.serial_port.is_open:
            try:
                self.serial_port.rts = bool(state)
            except Exception as e:
                QMessageBox.warning(self, "Ошибка", f"Не удалось установить RTS: {e}")

    def on_dtr_toggle(self, state):
        if self.serial_port and self.serial_port.is_open:
            try:
                self.serial_port.dtr = bool(state)
            except Exception as e:
                QMessageBox.warning(self, "Ошибка", f"Не удалось установить DTR: {e}")

    def set_display_format(self, fmt):
        self.receiveLeftCombo.setCurrentText(fmt)
        self.displayFormat = fmt

    def set_decode_format(self, fmt):
        self.receiveRightCombo.setCurrentText(fmt)
        self.decodeFormat = fmt

    def format_bytes(self, data: bytes, mode: str) -> str:
        def escape(s):
            return s.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')

        try:
            if mode == "HEX":
                return data.hex(" ").upper()
            elif mode == "ASCII":
                return escape(data.decode('ascii', errors='replace'))
            elif mode == "DEC":
                return ' '.join(str(b) for b in data)
            elif mode == "BIN":
                return ' '.join(format(b, '08b') for b in data)
            elif mode == "РАСШИФРОВКА":
                return "[РАСШИФРОВКА ПОКА НЕ РЕАЛИЗОВАНА]"
        except Exception as e:
            return f"[Ошибка формата: {e}]"
        return repr(data)

    def open_serial_port(self):
        port = self.portCombo.currentData()
        if not port:
            QMessageBox.warning(self, "Ошибка", "COM-порт не выбран.")
            return
        try:
            baud = int(self.baudCombo.currentText())
            bytesize = int(self.dataBitsCombo.currentText())
            parity_map = {
                "None": serial.PARITY_NONE,
                "Even": serial.PARITY_EVEN,
                "Odd": serial.PARITY_ODD,
                "Mark": serial.PARITY_MARK,
                "Space": serial.PARITY_SPACE,
            }
            parity = parity_map.get(self.parityCombo.currentText(), serial.PARITY_NONE)
            stopbits_map = {
                "1": serial.STOPBITS_ONE,
                "1.5": serial.STOPBITS_ONE_POINT_FIVE,
                "2": serial.STOPBITS_TWO,
            }
            stopbits = stopbits_map.get(self.stopBitsCombo.currentText(), serial.STOPBITS_ONE)

            self.serial_port = serial.Serial(
                port=port,
                baudrate=baud,
                bytesize=bytesize,
                parity=parity,
                stopbits=stopbits,
                timeout=0.1,
            )
            self.read_timer.start(100)
            self.start_time = perf_counter()  # Сброс счётчика времени
            #QMessageBox.information(self, "Успех", f"Порт {port} открыт успешно.")
        except Exception as e:
            QMessageBox.critical(self, "Ошибка открытия порта", str(e))

    def close_serial_port(self):
        if self.serial_port and self.serial_port.is_open:
            self.read_timer.stop()
            self.serial_port.close()
            self.start_time = perf_counter()
            self.stop_logging()
            self.update_log_buttons()

    def read_serial_data(self):
        try:
            if self.serial_port and self.serial_port.in_waiting:
                data = self.serial_port.read(self.serial_port.in_waiting)
                self.display_data(data)
                # RX активен
                self.set_indicator_color(self.indicators["RX"], Qt.green)
                self.rx_timer.start(150)
            self.update_line_indicators()
        except Exception as e:
            self.read_timer.stop()
            QMessageBox.critical(self, "Ошибка приёма", f"{e}")

    def display_data(self, data: bytes):
        timestamp = perf_counter() - self.start_time
        ts = f"[{timestamp:.3f}]"
        left_mode = self.receiveLeftCombo.currentText()
        right_mode = self.receiveRightCombo.currentText()
        self.logWindow.append(f"{ts} [RX] {self.format_bytes(data, left_mode)}")
        self.decodeWindow.append(f"{ts} {self.format_bytes(data, right_mode)}")
        self.log_data(data)

    def update_line_indicators(self):
        if not self.serial_port or not self.serial_port.is_open:
            # Все индикаторы красные если порт закрыт
            for led in self.indicators.values():
                self.set_indicator_color(led, Qt.red)
            return

        self.set_indicator_color(self.indicators["RTS"], Qt.green if self.serial_port.rts else Qt.red)
        self.set_indicator_color(self.indicators["CTS"], Qt.green if self.serial_port.cts else Qt.red)
        self.set_indicator_color(self.indicators["DSR"], Qt.green if self.serial_port.dsr else Qt.red)
        self.set_indicator_color(self.indicators["DTR"], Qt.green if self.serial_port.dtr else Qt.red)
        self.set_indicator_color(self.indicators["RI"], Qt.green if self.serial_port.ri else Qt.red)

    def set_indicator_color(self, label, color):
        if isinstance(label, LedIndicator):
            label.set_color(color)
        else:
            palette = label.palette()
            palette.setColor(QPalette.Window, color)
            label.setPalette(palette)

    def refresh_ports(self):
        current = self.portCombo.currentData()
        self.portCombo.clear()
        ports = serial.tools.list_ports.comports()
        for port in ports:
            display_text = f"{port.device} - {port.description}"
            self.portCombo.addItem(display_text, port.device)
        # Вернуть выбор, если порт остался
        if current:
            idx = self.portCombo.findData(current)
            if idx >= 0:
                self.portCombo.setCurrentIndex(idx)

    def save_port_settings(self):
        settings = {
            "port": self.portCombo.currentText(),
            "baud": self.baudCombo.currentText(),
            "data_bits": self.dataBitsCombo.currentText(),
            "parity": self.parityCombo.currentText(),
            "stop_bits": self.stopBitsCombo.currentText(),
        }
        try:
            with open(self.settings_path, "w") as f:
                json.dump(settings, f)
        except Exception as e:
            print("Ошибка сохранения настроек:", e)

    def load_port_settings(self):
        if os.path.exists(self.settings_path):
            try:
                with open(self.settings_path, "r") as f:
                    settings = json.load(f)
                    self.baudCombo.setCurrentText(settings.get("baud", "9600"))
                    self.dataBitsCombo.setCurrentText(settings.get("data_bits", "8"))
                    self.parityCombo.setCurrentText(settings.get("parity", "None"))
                    self.stopBitsCombo.setCurrentText(settings.get("stop_bits", "1"))
                    port = settings.get("port")
                    if port:
                        idx = self.portCombo.findText(port)
                        if idx >= 0:
                            self.portCombo.setCurrentIndex(idx)
            except Exception as e:
                print("Ошибка загрузки настроек:", e)

    def closeEvent(self, event):
        self.save_port_settings()
        self.stop_logging()
        self.update_log_buttons()
        event.accept()

    def check_ports_update(self):
        ports = list(serial.tools.list_ports.comports())
        port_names = [p.device for p in ports]
        if port_names != self._ports_last:
            self._ports_last = port_names
            self.refresh_ports()

    def start_logging(self):
        if not self.log_active:
            # Сохраняем лог в папку с программой
            log_dir = os.path.dirname(os.path.abspath(__file__))
            self.log_filename = os.path.join(log_dir, f"log_{strftime('%Y%m%d_%H%M%S')}.txt")
            self.log_file = open(self.log_filename, "w", encoding="utf-8")
            self.log_active = True
            self.log_start_time = perf_counter()
            self.last_log_time = self.log_start_time
            self.update_log_buttons()

    def pause_logging(self):
        self.log_active = False
        self.update_log_buttons()

    def stop_logging(self):
        if self.log_active and self.log_file:
            self.log_file.close()
            self.log_file = None
            self.log_active = False
            self.update_log_buttons()

    def log_data(self, data: bytes):
        if self.log_active and self.log_file:
            now = perf_counter()
            period = int((now - self.last_log_time) * 1000)
            self.last_log_time = now
            timestamp = now - self.log_start_time
            formatted = self.format_bytes(data, self.displayFormat)
            self.log_file.write(f"{timestamp:.3f}\t{period}\t{formatted}\n")
            self.log_file.flush()

    def update_log_buttons(self):
        if self.serial_port is None or not getattr(self.serial_port, "is_open", False):
            self.playBtn.setEnabled(True)
            self.pauseBtn.setEnabled(False)
            self.stopBtn.setEnabled(False)
        elif self.log_active:
            self.playBtn.setEnabled(False)
            self.pauseBtn.setEnabled(True)
            self.stopBtn.setEnabled(True)
        else:
            self.playBtn.setEnabled(True)
            self.pauseBtn.setEnabled(False)
            self.stopBtn.setEnabled(True)

import sys

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = SerialToolGUI()
    window.show()
    sys.exit(app.exec_())
