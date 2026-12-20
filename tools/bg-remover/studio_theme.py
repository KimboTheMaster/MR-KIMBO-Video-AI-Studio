"""Crimson Wolf visual system for the native Qt studio."""

STYLE = """
QWidget {
    color: #ECE8EE;
    background: #101014;
    font-family: "Segoe UI";
    font-size: 12px;
}
QLabel { background: transparent; border: none; }
QFrame#Header {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #17161B, stop:0.68 #191417, stop:1 #34121C);
    border: 1px solid #43242E;
    border-bottom: 2px solid #AC2441;
    border-radius: 8px;
}
QLabel#HeroMonogram {
    background: transparent;
    color: #F06078;
    font-size: 19px;
    font-weight: 800;
    min-width: 50px;
    min-height: 49px;
}
QLabel#Brand { color: #F9F1F4; font-size: 24px; font-weight: 800; font-style: italic; }
QLabel#Eyebrow { color: #F1768A; font-size: 12px; font-weight: 750; }
QLabel#Version, QLabel#Chip, QLabel#ChipActive {
    color: #CEC6CE;
    background: #221E24;
    border: 1px solid #3C323A;
    border-radius: 5px;
    padding: 5px 8px;
    font-size: 11px;
    font-weight: 650;
}
QLabel#Version { color: #FFB0BE; background: #351923; border-color: #643041; }
QLabel#ChipActive { color: #9CE4BF; background: #172C26; border-color: #335747; }
QLabel#PageTitle { color: #F9F1F4; font-size: 17px; font-weight: 750; }
QLabel#SectionTitle { color: #F1E9EF; font-size: 13px; font-weight: 700; }
QLabel#Hint, QLabel#HintSoft { color: #B6ADB8; font-size: 11px; }
QLabel#State { color: #E8DDE5; font-weight: 650; }
QLabel#SelectedFile { color: #F0E8EE; font-size: 13px; font-weight: 700; }
QLabel#MediaIcon {
    color: #FF8CA0;
    background: #311923;
    border: 1px solid #603040;
    border-radius: 6px;
    min-width: 34px;
    min-height: 33px;
    font-size: 17px;
}
QFrame#Drop {
    background: #18171C;
    border: 1px dashed #66404C;
    border-radius: 7px;
}
QFrame#Drop:hover { background: #22181E; border-color: #D65C73; }
QFrame#Panel, QFrame#TimelinePanel, QFrame#ActionDock, QFrame#AlphaHero,
QFrame#Preview, QFrame#PreviewToolbar {
    background: #19181D;
    border: 1px solid #352F39;
    border-radius: 8px;
}
QFrame#ActionDock { background: #20191F; border-color: #54313C; }
QFrame#AlphaHero {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #391824, stop:1 #211920);
    border-color: #683244;
}
QFrame#Preview { background: #17161B; }
QScrollArea#PreviewCanvas, QScrollArea#PreviewCanvas > QWidget {
    background: #0D0C10;
    border: 1px solid #302933;
    border-radius: 5px;
}
QLabel#PreviewHint { color: #CCC0CA; font-size: 13px; }
QFrame#TimelinePanel QDoubleSpinBox { min-width: 82px; }
QGroupBox {
    background: #19181D;
    border: 1px solid #362E39;
    border-radius: 7px;
    margin-top: 15px;
    padding: 12px 9px 8px 9px;
    font-weight: 650;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 9px;
    padding: 0 5px;
    color: #EBCAD4;
    font-size: 12px;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
    color: #F6EFF3;
    background: #131217;
    selection-background-color: #A22447;
    selection-color: #FFFFFF;
    border: 1px solid #4A3C49;
    border-radius: 5px;
    padding: 5px 8px;
}
QComboBox, QSpinBox, QDoubleSpinBox { min-height: 22px; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {
    border: 1px solid #F1768A;
}
QComboBox::drop-down { border: 0; border-left: 1px solid #473542; width: 24px; }
QComboBox QAbstractItemView {
    color: #FAF1F6;
    background: #261E26;
    border: 1px solid #764156;
    selection-background-color: #8A2440;
    selection-color: #FFFFFF;
    padding: 3px;
}
QPushButton {
    color: #F0E8EE;
    background: #28232B;
    border: 1px solid #4A3C49;
    border-radius: 5px;
    padding: 7px 10px;
    font-weight: 650;
}
QPushButton:hover { background: #3D2B36; border-color: #A44D65; }
QPushButton:focus { border-color: #F1768A; }
QPushButton:pressed { background: #30202A; }
QPushButton:disabled, QPushButton#Accent:disabled, QPushButton#Ghost:disabled,
QPushButton#Primary:disabled, QPushButton#Danger:disabled {
    color: #8F8490;
    background: #211E25;
    border-color: #392F3C;
}
QPushButton#Primary {
    color: #FFFFFF;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #B62042, stop:1 #971831);
    border-color: #D54563;
    font-weight: 750;
}
QPushButton#Primary:hover { background: #C92E52; border-color: #F47892; }
QPushButton#Primary:pressed { background: #87162D; }
QPushButton#Accent { background: #431F2D; border-color: #8C4055; }
QPushButton#Accent:hover { background: #5C283C; border-color: #D16B85; }
QPushButton#Danger { background: #40212B; border-color: #794657; }
QPushButton#Danger:hover { background: #602739; }
QPushButton#Ghost { background: transparent; border-color: #4B3C49; color: #DDCFD9; }
QPushButton#Ghost:hover, QPushButton#Ghost:checked { background: #31242E; border-color: #98647A; }
QTabWidget::pane { background: transparent; border: none; }
QTabBar::tab {
    color: #C7BCC7;
    background: #1B181F;
    border: 1px solid #382E3A;
    border-radius: 5px;
    padding: 8px 8px;
    margin-right: 4px;
    font-weight: 700;
}
QTabBar::tab:selected {
    color: #FFF3F6;
    background: #4A2031;
    border-color: #AB4B63;
    border-bottom: 2px solid #F06682;
}
QTabBar::tab:hover { border-color: #C36982; }
QProgressBar {
    color: #F4E2ED;
    background: #2B242E;
    border: none;
    border-radius: 2px;
    min-height: 5px;
}
QProgressBar::chunk { background: #DC4A69; border-radius: 2px; }
QSlider::groove:horizontal { background: #443746; height: 5px; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #CD4362; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #FFC4CF;
    border: 1px solid #D54C6A;
    width: 12px;
    height: 12px;
    margin: -5px 0;
    border-radius: 6px;
}
QCheckBox { background: transparent; spacing: 7px; padding: 4px 2px; }
QCheckBox::indicator {
    width: 12px;
    height: 12px;
    border: 1px solid #806373;
    border-radius: 3px;
    background: #17151A;
}
QCheckBox::indicator:checked { background: #C84262; border-color: #F797AA; }
QCheckBox::indicator:disabled { background: #222025; border-color: #564856; }
QScrollArea, QScrollArea > QWidget > QWidget { border: none; background: transparent; }
QScrollBar:vertical, QScrollBar:horizontal {
    background: #1B171E;
    border: none;
    width: 9px;
    height: 9px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #654554;
    border-radius: 3px;
    min-height: 28px;
    min-width: 28px;
}
QScrollBar::add-line, QScrollBar::sub-line { height: 0px; width: 0px; }
QSplitter::handle { background: transparent; width: 8px; }
QSplitter::handle:hover { background: #6A3245; }
QToolTip { color: #FAEEF4; background: #2B202B; border: 1px solid #855168; padding: 6px; }
"""
