"""Languages the app offers.

Sources are limited to what the OCR models read reliably. Targets are whatever
Google Translate supports and Windows ships fonts for.
"""

AUTO = "auto"

# Google code -> OCR model pack. "multi" ships with the app and covers Chinese,
# Japanese and Latin scripts. The others are 8-14 MB downloads on first use.
SOURCES = {
    AUTO: "multi",
    "ja": "multi", "zh-CN": "multi", "zh-TW": "multi", "en": "multi",
    "es": "multi", "fr": "multi", "de": "multi", "it": "multi", "pt": "multi",
    "nl": "multi", "sv": "multi", "da": "multi", "no": "multi", "fi": "multi",
    "pl": "multi", "cs": "multi", "sk": "multi", "hu": "multi", "ro": "multi",
    "hr": "multi", "tr": "multi", "id": "multi",
    "ko": "korean", "ru": "eslav", "uk": "eslav", "bg": "cyrillic",
    "el": "el", "th": "th", "ar": "arabic", "hi": "devanagari",
}

NAMES = {
    AUTO: "Detect language",
    "af": "Afrikaans", "sq": "Albanian", "ar": "Arabic", "hy": "Armenian",
    "az": "Azerbaijani", "eu": "Basque", "be": "Belarusian", "bn": "Bengali",
    "bs": "Bosnian", "bg": "Bulgarian", "ca": "Catalan",
    "zh-CN": "Chinese (Simplified)", "zh-TW": "Chinese (Traditional)",
    "hr": "Croatian", "cs": "Czech", "da": "Danish", "nl": "Dutch",
    "en": "English", "et": "Estonian", "tl": "Filipino", "fi": "Finnish",
    "fr": "French", "gl": "Galician", "ka": "Georgian", "de": "German",
    "el": "Greek", "gu": "Gujarati", "ht": "Haitian Creole", "iw": "Hebrew",
    "hi": "Hindi", "hu": "Hungarian", "is": "Icelandic", "id": "Indonesian",
    "ga": "Irish", "it": "Italian", "ja": "Japanese", "kn": "Kannada",
    "kk": "Kazakh", "km": "Khmer", "ko": "Korean", "lo": "Lao",
    "lv": "Latvian", "lt": "Lithuanian", "mk": "Macedonian", "ms": "Malay",
    "ml": "Malayalam", "mt": "Maltese", "mr": "Marathi", "mn": "Mongolian",
    "ne": "Nepali", "no": "Norwegian", "fa": "Persian", "pl": "Polish",
    "pt": "Portuguese", "pa": "Punjabi", "ro": "Romanian", "ru": "Russian",
    "sr": "Serbian", "si": "Sinhala", "sk": "Slovak", "sl": "Slovenian",
    "so": "Somali", "es": "Spanish", "sw": "Swahili", "sv": "Swedish",
    "ta": "Tamil", "te": "Telugu", "th": "Thai", "tr": "Turkish",
    "uk": "Ukrainian", "ur": "Urdu", "uz": "Uzbek", "vi": "Vietnamese",
    "cy": "Welsh", "yo": "Yoruba", "zu": "Zulu",
}

RIGHT_TO_LEFT = {"ar", "iw", "fa", "ur"}
UNSPACED = {"ja", "zh-CN", "zh-TW", "th", "lo", "km"}


def source_codes() -> list[str]:
    rest = sorted((c for c in SOURCES if c != AUTO), key=NAMES.get)
    return [AUTO, *rest]


def target_codes() -> list[str]:
    return sorted((c for c in NAMES if c != AUTO), key=NAMES.get)
