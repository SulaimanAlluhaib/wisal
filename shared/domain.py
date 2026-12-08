"""The fixed vocabularies shared by the backend, the agent's watchdog and the console.

Everything the watchdog records is one of these keys; anything else is dropped (agent/watchdog.py
clean_extraction). The console labels come from here too, through /api/meta.
"""

from __future__ import annotations

#: Call languages. `code` is the BCP-47 code given to the voice model in both transcription directions.
#: Urdu and Bengali are the stage languages; re-test their codes on the first live call and change them here.
LANGUAGES = {
    "ur": {"name": "Urdu", "ar": "الأردية", "code": "ur-PK"},
    "bn": {"name": "Bengali", "ar": "البنغالية", "code": "bn-BD"},
    "hi": {"name": "Hindi", "ar": "الهندية", "code": "hi-IN"},
    "tl": {"name": "Tagalog", "ar": "الفلبينية", "code": "fil-PH"},
    "ar": {"name": "Arabic", "ar": "العربية", "code": "ar-SA"},
    "en": {"name": "English", "ar": "الإنجليزية", "code": "en-US"},
}

#: Countries a line calls. `lang` is only a starting guess for the first call's language; the customer
#: confirms or changes it in the first sentence of the call, and the confirmed language replaces the guess.
COUNTRIES = {
    "PK": {"name": "Pakistan", "lang": "ur"},
    "BD": {"name": "Bangladesh", "lang": "bn"},
    "IN": {"name": "India", "lang": "hi"},
    "NP": {"name": "Nepal", "lang": "hi"},
    "PH": {"name": "Philippines", "lang": "tl"},
    "EG": {"name": "Egypt", "lang": "ar"},
    "YE": {"name": "Yemen", "lang": "ar"},
    "SD": {"name": "Sudan", "lang": "ar"},
    "JO": {"name": "Jordan", "lang": "ar"},
    "ID": {"name": "Indonesia", "lang": "en"},
    "LK": {"name": "Sri Lanka", "lang": "en"},
    "GB": {"name": "United Kingdom", "lang": "en"},
}

#: What a customer can like or dislike about a bundle.
ASPECTS = {
    "data": {"en": "Data amount", "ar": "كمية البيانات"},
    "local_minutes": {"en": "Local minutes", "ar": "الدقائق المحلية"},
    "intl_minutes": {"en": "International minutes", "ar": "الدقائق الدولية"},
    "price": {"en": "Price", "ar": "السعر"},
    "validity": {"en": "Validity period", "ar": "مدة الصلاحية"},
    "social": {"en": "Social apps", "ar": "تطبيقات التواصل"},
    "coverage": {"en": "Network coverage", "ar": "التغطية"},
    "service": {"en": "Customer service", "ar": "خدمة العملاء"},
}

#: Why a line went quiet (the call after a missed recharge).
QUIET_REASONS = {
    "other_operator": {"en": "Moved to another operator", "ar": "انتقل لمشغل آخر"},
    "second_sim": {"en": "Uses a second SIM", "ar": "يستخدم شريحة ثانية"},
    "travel": {"en": "Travelling / outside KSA", "ar": "مسافر / خارج المملكة"},
    "money": {"en": "Short on money this month", "ar": "ضيق مالي هذا الشهر"},
    "wifi": {"en": "Uses Wi-Fi instead", "ar": "يعتمد على الواي فاي"},
    "price": {"en": "Bundle too expensive", "ar": "الباقة غالية"},
    "bundle_fit": {"en": "Bundle doesn't fit their use", "ar": "الباقة لا تناسب استخدامه"},
    "coverage": {"en": "Coverage problems", "ar": "مشاكل تغطية"},
    "service": {"en": "Service problem", "ar": "مشكلة في الخدمة"},
    "forgot": {"en": "Forgot / will recharge", "ar": "نسي / سيشحن"},
    "other": {"en": "Other", "ar": "أخرى"},
}

#: What a customer says they want instead.
WANTS = {
    "more_data": {"en": "More data", "ar": "بيانات أكثر"},
    "more_intl": {"en": "More international minutes", "ar": "دقائق دولية أكثر"},
    "more_local": {"en": "More local minutes", "ar": "دقائق محلية أكثر"},
    "cheaper": {"en": "Lower price", "ar": "سعر أقل"},
    "longer_validity": {"en": "Longer validity", "ar": "صلاحية أطول"},
    "shorter_validity": {"en": "Shorter, smaller recharges", "ar": "شحن أصغر لمدة أقصر"},
    "social": {"en": "Unlimited social apps", "ar": "تواصل اجتماعي بلا حدود"},
}

#: What the server can pick for a line (backend/catalog.py ACTIONS). Never a discount.
ACTION_TYPES = {
    "bundle": {"en": "Better-fitting bundle", "ar": "باقة أنسب"},
    "pause": {"en": "Pause 30 (keep the number)", "ar": "إيقاف مؤقت ٣٠ يومًا"},
    "care": {"en": "Refer to the care team", "ar": "تحويل لفريق العناية"},
    "none": {"en": "Nothing to offer", "ar": "لا يوجد عرض"},
}

#: The contact decision made before any call (backend/profile.py contact_decision), and its reasons.
DECISIONS = {
    "call": {"en": "Call", "ar": "اتصال"},
    "dont_call": {"en": "Don't call", "ar": "لا اتصال"},
    "route_to_care": {"en": "Route to care", "ar": "تحويل للعناية"},
}
CONTACT_REASONS = {
    "missed": {"en": "Missed a recharge", "ar": "فوّت الشحن"},
    "improvement": {"en": "Due, and a better bundle fits", "ar": "موعد الشحن قريب وتوجد باقة أنسب"},
    "settled": {"en": "Settled: bundle already fits", "ar": "مستقر: الباقة مناسبة"},
    "not_due": {"en": "On rhythm, not due yet", "ar": "منتظم، لم يحن الموعد"},
    "recent": {"en": "Contacted in the last 14 days", "ar": "تواصلنا معه خلال ١٤ يومًا"},
    "little_history": {"en": "Too little history", "ar": "سجل قصير"},
    "no_consent": {"en": "No consent", "ar": "لا موافقة"},
    "opted_out": {"en": "Opted out", "ar": "طلب عدم الاتصال"},
    "holdout": {"en": "Comparison group", "ar": "مجموعة المقارنة"},
    "paused": {"en": "Line paused", "ar": "الخط موقوف مؤقتًا"},
    "lapsed": {"en": "Lapsed 30+ days", "ar": "متوقف أكثر من ٣٠ يومًا"},
    "open_issue": {"en": "Open service issue", "ar": "مشكلة خدمة مفتوحة"},
}

OFFER_RESPONSES = ("not_offered", "accepted", "declined", "thinking")
CALL_KINDS = {
    "pre_recharge": {"en": "Before recharge", "ar": "قبل الشحن"},
    "missed_recharge": {"en": "After a missed recharge", "ar": "بعد تفويت الشحن"},
}

#: The 13 regions, keyed as on the map (console/data/saudi.json).
REGIONS = {
    "riyadh": {"en": "Riyadh", "ar": "الرياض"}, "makkah": {"en": "Makkah", "ar": "مكة المكرمة"},
    "madinah": {"en": "Madinah", "ar": "المدينة المنورة"}, "eastern": {"en": "Eastern Province", "ar": "الشرقية"},
    "qassim": {"en": "Al-Qassim", "ar": "القصيم"}, "hail": {"en": "Ha'il", "ar": "حائل"},
    "tabuk": {"en": "Tabuk", "ar": "تبوك"}, "northern": {"en": "Northern Borders", "ar": "الحدود الشمالية"},
    "jazan": {"en": "Jazan", "ar": "جازان"}, "najran": {"en": "Najran", "ar": "نجران"},
    "baha": {"en": "Al-Baha", "ar": "الباحة"}, "jouf": {"en": "Al-Jouf", "ar": "الجوف"},
    "asir": {"en": "Asir", "ar": "عسير"},
}
