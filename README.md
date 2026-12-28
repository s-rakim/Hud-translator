# HUD Translator

Translates whatever is on your screen while you look at it. Drag a box around a
game, a video or an app window, and the foreign text inside is replaced with
your language, on glass plates that sit exactly where the original was.

![A Japanese game menu and story text, translated in place](docs/preview.png)

*Running on Windows, translated live by Google.*

## Start it

You need Windows 10 version 2004 or later.

**With the exe.** Get one of these from the
[latest release](https://github.com/s-rakim/Hud-translator/releases/latest):

- [HUDTranslator.exe](https://github.com/s-rakim/Hud-translator/releases/latest/download/HUDTranslator.exe)
  is a single file. It unpacks itself on every launch, so it takes a few seconds
  to open.
- [HUDTranslator-portable.zip](https://github.com/s-rakim/Hud-translator/releases/latest/download/HUDTranslator-portable.zip)
  is a folder. Unzip it anywhere and run `HUDTranslator.exe` inside. It opens faster.

The exe isn't signed, so Windows SmartScreen may warn you the first time. Choose
**More info**, then **Run anyway**.

**From source.** Install Python 3.11 or later and double-click `start.bat`. The
first run sets everything up and takes a few minutes. After that it opens
straight away.

## Use it

Click **Select area** and drag over the text. Translation starts at once and
keeps following the screen until you pause it.

| Shortcut | What it does |
| --- | --- |
| Ctrl+Alt+R | Select an area |
| Ctrl+Alt+T | Pause or resume |
| Ctrl+Alt+D | Switch between in-place text and captions |
| Ctrl+Alt+K | Type a translation into another window |
| Ctrl+Alt+H | Hide or show the bar |

You can change all of them in Settings. Clicks go straight through the translated
text to the window below, and the caption panel can be dragged anywhere.

Games need to run in borderless or windowed mode. Nothing can draw over a game
in exclusive fullscreen.

## Write back

Click into the chat box or text field you want to fill, then press Ctrl+Alt+K.
Write in your own language. The translation shows underneath as you go, and
Enter types it into the window you came from. Ctrl+Enter types it and presses
Enter there as well, which sends it in most chats.

It writes in the language you're reading from, or whichever one you pick in the
panel. To aim at a different window, click that window while the panel is open.
If the window closes or you switch away while it's typing, it stops and puts the
translation on the clipboard.

Some games read the keyboard directly and ignore typed text from other programs.
If a game runs as administrator, HUD Translator has to as well.

## Google Translate

It works without an account. In that case it uses the free endpoint behind
Google's translate widgets, which is undocumented and starts refusing requests
if you send too many. The app then waits and tries again.

For steady use, add a Cloud Translation API key in Settings:

1. Create a project in the [Google Cloud console](https://console.cloud.google.com/).
2. Turn on the Cloud Translation API and billing.
3. Create an API key and restrict it to Cloud Translation.

Google charges by the character past a monthly free allowance, so check their
[pricing](https://cloud.google.com/translate/pricing). Text that stays on screen
is only sent once.

The key is stored unencrypted in `%LOCALAPPDATA%\HUDTranslator\config.json`. To
keep it out of that file, set `GOOGLE_TRANSLATE_API_KEY` instead.

## What leaves your computer

Text recognition runs locally and screenshots are never saved or uploaded. The
recognized text goes to Google, and so does everything you write in the typing
panel, starting with the preview. Pause before opening anything private inside
the area.

## Languages

It translates into 70 or so languages. It reads Chinese, Japanese, English and
most European languages out of the box. Korean, Russian, Ukrainian, Bulgarian,
Greek, Thai, Arabic and Hindi each download a model of about 15 MB the first
time you pick them, and have to be picked by hand because "Detect language"
only covers the built-in ones. Vietnamese works as a target only.

## Good to know

- The overlay is hidden from screen capture, or the app would end up reading its
  own translations. That also hides it from screenshots, OBS and screen sharing.
- Streaming apps that block screenshots show up black, so there's nothing to read.
- Glass that refracts live costs a little CPU. Turn off **Live refraction** in
  Settings if a game needs it.
- Problems are logged to `%LOCALAPPDATA%\HUDTranslator\log.txt`.

## Work on it

```bash
pip install -e .[dev]
python -m pytest
pyinstaller hud-translator.spec
```

The last one builds the portable folder in `dist`. Set `HUD_ONE_FILE=1` first to
get the single exe.

To put out a new version, change the number in `pyproject.toml` and
`hudtranslator/__init__.py`, then publish a release on GitHub with a matching
tag, like `v0.2.0`. The exe and the zip are attached to it a few minutes later,
once the tests have passed.

`python -m tools.demo_scene` opens a fake Japanese game to practice on.
`python -m tools.windows_check` drives the real app on your desktop with
simulated mouse and keyboard input, and `python -m tools.typing_check` does the
same for writing into another window. Keep your hands off while they run.

Icons are from [Lucide](https://lucide.dev), under the ISC license.
