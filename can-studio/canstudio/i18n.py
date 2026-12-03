"""Very small translation table. tr("key") -> text in the current language."""
from __future__ import annotations

LANG = "ar"

T = {
    # window / general
    "app_title": ("Karma CAN Studio", "Karma CAN Studio"),
    "lang_menu": ("اللغة", "Language"),
    "restart_lang": ("راح يعيد البرنامج تشغيل نفسه حتى تتغير اللغة.",
                     "The program will restart to change the language."),
    "file_menu": ("ملف", "File"),
    "quit": ("خروج", "Quit"),
    "help_menu": ("مساعدة", "Help"),
    "about": ("حول البرنامج", "About"),
    "about_text": ("أداة تطوير وتجربة لباص CAN.\nالمرحلة 1: اتصال، عرض حي، تسجيل.\n"
                   "الإرسال مقفول بالكامل بهاي المرحلة.\n\n"
                   "اللابتوب أداة تطوير. التحكم النهائي بالسيارة لازم يكون بالـ Gateway "
                   "المركّب بالسيارة.",
                   "CAN development and test tool.\nPhase 1: connect, live view, record.\n"
                   "Transmit is completely disabled in this phase.\n\n"
                   "The laptop is a development tool. Final control of the car must be "
                   "done by the Gateway installed in the car."),
    "tx_locked": ("🔒 الإرسال مقفول (استماع فقط)", "🔒 Transmit LOCKED (listen-only)"),
    # devices
    "devices": ("الأجهزة", "Devices"),
    "add_device": ("➕ إضافة جهاز", "➕ Add device"),
    "disconnect": ("فصل", "Disconnect"),
    "disconnect_all": ("فصل الكل", "Disconnect all"),
    "col_name": ("الإسم", "Name"),
    "col_type": ("النوع", "Type"),
    "col_channel": ("المنفذ", "Channel"),
    "col_bitrate": ("السرعة", "Bitrate"),
    "col_status": ("الحالة", "Status"),
    "col_frames": ("الرسائل", "Frames"),
    "st_connecting": ("يتصل...", "connecting..."),
    "st_connected": ("متصل", "connected"),
    "st_error": ("خطأ", "error"),
    "st_closed": ("مسدود", "closed"),
    # connect dialog
    "connect_title": ("ربط جهاز", "Connect device"),
    "kind_gs_usb": ("CANable (candleLight / gs_usb)", "CANable (candleLight / gs_usb)"),
    "kind_slcan": ("CANable (slcan / COM)", "CANable (slcan / COM)"),
    "kind_gvret": ("كيت ESP32 + MCP2515 (GVRET)", "ESP32 + MCP2515 kit (GVRET)"),
    "kind_demo": ("محاكاة (بدون سيارة)", "Demo simulation (no car)"),
    "device_type": ("نوع الجهاز", "Device type"),
    "port": ("المنفذ", "Port"),
    "refresh": ("تحديث", "Refresh"),
    "bitrate": ("سرعة الباص", "Bus bitrate"),
    "auto": ("تلقائي (كيت ESP32 بس)", "Auto (ESP32 kit only)"),
    "bus_name": ("إسم الباص", "Bus name"),
    "bus_name_hint": ("مثلاً PT-CAN أو Body-CAN", "e.g. PT-CAN or Body-CAN"),
    "listen_only": ("استماع فقط (Listen-only)", "Listen-only"),
    "listen_only_note": ("بالمرحلة 1 الاستماع فقط إجباري. الجهاز ما يرسل ولا يرد ACK على الباص.",
                         "In phase 1 listen-only is forced. The device never transmits or ACKs."),
    "no_devices": ("ما لكيت أجهزة", "No devices found"),
    "gs_hint": ("إذا ما طلع الـ CANable: تأكد إنه على فيرموير candleLight. "
                "إذا يطلع كـ COM فهو slcan.",
                "If the CANable is missing: make sure it runs candleLight firmware. "
                "If it shows as a COM port it is slcan."),
    "name_used": ("هذا الإسم مستخدم، اختار إسم ثاني.", "That name is already used."),
    "connect_failed": ("فشل الاتصال", "Connection failed"),
    # live
    "live": ("العرض الحي", "Live"),
    "col_bus": ("الباص", "Bus"),
    "col_id": ("ID", "ID"),
    "col_dlc": ("DLC", "DLC"),
    "col_count": ("العدد", "Count"),
    "col_hz": ("بالثانية", "Hz"),
    "col_period": ("الدورة ms", "Period ms"),
    "col_changes": ("بتات تغيرت", "Bits chg"),
    "filter": ("فلتر ID:", "ID filter:"),
    "filter_hint": ("مثلاً 1F5 أو 100-1FF", "e.g. 1F5 or 100-1FF"),
    "bus_all": ("كل الباصات", "All buses"),
    "only_changed": ("بس اللي تغيرت عن الأساس", "Only changed vs baseline"),
    "learn_noise": ("🎓 تعلّم الضوضاء", "🎓 Learn noise"),
    "learning": ("⏹ وقف التعلّم", "⏹ Stop learning"),
    "learn_noise_tip": ("شغّله وما تلمس شي بالسيارة كم ثانية. البتات اللي تتغير لوحدها "
                        "(counter, checksum, حساسات) تنحفظ كضوضاء وتنطفى ألوانها.",
                        "Run it while touching nothing in the car for a few seconds. Bits "
                        "that change by themselves are remembered as noise and dimmed."),
    "clear_noise": ("مسح الضوضاء", "Clear noise"),
    "set_baseline": ("📌 خذ أساس", "📌 Set baseline"),
    "set_baseline_tip": ("يحفظ الحالة الحالية لكل الرسائل. بعدين سوّي الحدث بالسيارة "
                         "وشغّل 'بس اللي تغيرت'.",
                         "Snapshot every message now. Then do the action in the car and "
                         "tick 'Only changed'."),
    "clear_baseline": ("مسح الأساس", "Clear baseline"),
    "clear_table": ("تصفير الجدول", "Clear table"),
    "pause": ("⏸ إيقاف مؤقت للعرض", "⏸ Pause view"),
    "resume": ("▶ كمّل العرض", "▶ Resume view"),
    "bits_title": ("البتات للرسالة المختارة", "Bits of selected message"),
    "bits_help": ("أصفر = تغيّر هسه. رمادي مخطط = ضوضاء. أحمر = يختلف عن الأساس. مرّر الماوس تشوف كم مرة تغيّر.",
                  "Yellow = just changed. Grey = noise. Red = differs from baseline. Hover = toggle count."),
    "ids_count": ("IDs: {n}   رسائل/ثانية: {fps:.0f}", "IDs: {n}   frames/s: {fps:.0f}"),
    # recording
    "record": ("التسجيل", "Recording"),
    "scenario": ("السيناريو", "Scenario"),
    "session_name": ("إسم الجلسة", "Session name"),
    "notes": ("ملاحظات", "Notes"),
    "rec_start": ("⏺ ابدأ التسجيل", "⏺ Start recording"),
    "rec_stop": ("⏹ وقف التسجيل", "⏹ Stop recording"),
    "rec_status": ("تسجيل... {t}  ({n} رسالة)", "Recording... {t}  ({n} frames)"),
    "rec_idle": ("مو دا يسجل", "Not recording"),
    "marker": ("🚩 علامة (F2)", "🚩 Marker (F2)"),
    "marker_label": ("نص العلامة", "Marker text"),
    "quick_markers": ("علامات سريعة:", "Quick markers:"),
    "need_bus": ("اربط جهاز أول.", "Connect a device first."),
    "saved_session": ("انحفظت الجلسة رقم {sid}", "Saved session #{sid}"),
    # sessions
    "sessions": ("الجلسات المسجلة", "Recorded sessions"),
    "col_scenario": ("السيناريو", "Scenario"),
    "col_start": ("البداية", "Start"),
    "col_duration": ("المدة", "Duration"),
    "col_markers": ("علامات", "Markers"),
    "export_csv": ("تصدير CSV", "Export CSV"),
    "export_savvy": ("تصدير SavvyCAN", "Export SavvyCAN"),
    "export_candump": ("تصدير candump", "Export candump"),
    "delete": ("حذف", "Delete"),
    "confirm_delete": ("متأكد تحذف الجلسة {sid}؟ ما ترجع.",
                       "Delete session {sid}? This cannot be undone."),
    "exported": ("انحفظ {n} رسالة بـ\n{path}", "Saved {n} frames to\n{path}"),
    "db_path": ("ملف القاعدة: {p}", "Database: {p}"),
    "select_session": ("اختار جلسة أول.", "Select a session first."),
    "all_cars": ("كل السيارات", "All cars"),
    "col_car": ("السيارة", "Car"),
    # cars
    "car": ("السيارة:", "Car:"),
    "cars_manage": ("🚗 إدارة السيارات", "🚗 Manage cars"),
    "car_add": ("➕ سيارة جديدة", "➕ New car"),
    "car_edit": ("تعديل", "Edit"),
    "car_name": ("الإسم", "Name"),
    "car_name_hint": ("مثلاً كارما الحمرة", "e.g. Red Karma"),
    "car_model": ("الموديل / الشغل", "Model / build"),
    "car_model_hint": ("مثلاً Karma 2012 ← LS3 + 6L80E", "e.g. Karma 2012 -> LS3 + 6L80E"),
    "car_name_needed": ("اكتب إسم للسيارة.", "Enter a car name."),
    "car_name_used": ("هذا الإسم موجود. كل سيارة لازم إلها إسم مختلف.",
                      "That name exists. Each car needs a different name."),
    "car_last": ("لازم تبقى سيارة وحدة على الأقل.", "At least one car must remain."),
    "car_confirm_delete": ("تحذف السيارة '{name}' ويه كل جلساتها ({n})؟ ما ترجع.",
                           "Delete car '{name}' and all of its sessions ({n})? Cannot be undone."),
    "save_devices": ("💾 احفظ الأجهزة لهاي السيارة", "💾 Save devices for this car"),
    "connect_saved": ("🔌 اربط أجهزة السيارة", "🔌 Connect car's devices"),
    "saved_devices_n": ("انحفظت {n} أجهزة للسيارة {name}.", "Saved {n} devices for {name}."),
    "no_saved_devices": ("ماكو أجهزة محفوظة لهاي السيارة. اربط الأجهزة واضغط 'احفظ الأجهزة'.",
                         "No saved devices for this car. Connect them and press 'Save devices'."),
    "switch_while_rec": ("وقّف التسجيل أول، بعدين بدّل السيارة.",
                         "Stop recording before switching car."),
    "switch_disconnect": ("تبديل السيارة يفصل الأجهزة المربوطة هسه ويصفّر الجدول. نكمل؟",
                          "Switching car disconnects current devices and clears the table. Continue?"),
    "switch_connect_saved": ("السيارة '{name}' إلها {n} أجهزة محفوظة. أربطها هسه؟",
                             "Car '{name}' has {n} saved devices. Connect them now?"),
    "markers_of": ("علامات الجلسة", "Session markers"),
}

SCENARIOS = [
    ("سويچ ON", "Ignition ON"), ("سويچ OFF", "Ignition OFF"), ("READY", "READY"),
    ("جير P/R/N/D", "Gear P/R/N/D"), ("تعجيل", "Acceleration"), ("فرامل", "Brake"),
    ("أضوية", "Lights"), ("إشارات", "Turn signals"), ("مكيف", "A/C"), ("أبواب", "Doors"),
    ("حزام الأمان", "Seat belt"), ("مساحات", "Wipers"), ("سكان (ستيرن)", "Steering"),
    ("شحن", "Charging"), ("طبلون", "Cluster"), ("حرّ / تجربة", "Free test"),
]

QUICK_MARKERS = ["ON", "READY", "P", "R", "N", "D", "▲", "▼", "✓", "✗"]


def tr(key: str, **kw) -> str:
    pair = T.get(key)
    if pair is None:
        return key
    s = pair[0] if LANG == "ar" else pair[1]
    return s.format(**kw) if kw else s


def scenario_names() -> list[str]:
    return [a if LANG == "ar" else e for a, e in SCENARIOS]
