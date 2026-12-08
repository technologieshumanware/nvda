# A part of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.
# Copyright (C) 2026 Technologies Humanware

# A part of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""
BNW-3833: makes a running NVDA follow the display language picked in Windows,
e.g. on the language page of OOBE.

Windows does not notify applications of a display language change:
it writes the new language to the registry and only applies it at the next sign-in.
This module watches the registry key holding it (see ``languageHandler.PENDING_UI_LANGUAGES_KEY``)
and restarts NVDA when the Windows language changes,
so that the user interface, speech and braille are all initialized in the new language.
This only happens when NVDA is configured to use the Windows language.
"""

from ctypes.wintypes import HANDLE
import threading
import winreg

import config
import core
import languageHandler
from logHandler import log
from winBindings import advapi32, kernel32
import winKernel

_SETTLE_DELAY_MS = 1000
"""Windows writes several registry values when the language changes: wait for these writes to settle."""

_windowsLanguage: str | None = None
"""The Windows language NVDA was started with."""
_registryWatcher: "_RegistryWatcher | None" = None
_settleTimer = None
"""The ``wx.CallLater`` checking the Windows language once registry writes have settled."""


class _RegistryWatcher(threading.Thread):
	"""Waits for writes to the registry key holding the pending Windows display language."""

	def __init__(self):
		super().__init__(name=f"{__name__}.{self.__class__.__qualname__}", daemon=True)
		self._key = winreg.OpenKey(
			winreg.HKEY_CURRENT_USER,
			languageHandler.PENDING_UI_LANGUAGES_KEY,
			0,
			winreg.KEY_NOTIFY,
		)
		self._changeEvent = winKernel.createEvent()
		self._stopEvent = winKernel.createEvent(manualReset=True)

	def run(self) -> None:
		handles = (HANDLE * 2)(self._changeEvent, self._stopEvent)
		while True:
			# A notification is signaled only once, so it must be requested again after each signal.
			# Asynchronous notifications are tied to the thread which requested them.
			status = advapi32.RegNotifyChangeKeyValue(
				self._key.handle,
				False,
				advapi32.RegNotifyFilter.NAME | advapi32.RegNotifyFilter.LAST_SET,
				self._changeEvent,
				True,
			)
			if status != 0:
				log.error(f"Unable to watch the Windows display language, error {status}")
				return
			if (
				kernel32.WaitForMultipleObjects(2, handles, False, winKernel.INFINITE)
				!= winKernel.WAIT_OBJECT_0
			):
				return
			import wx

			wx.CallAfter(_onRegistryChange)

	def stop(self) -> None:
		kernel32.SetEvent(self._stopEvent)
		self.join()
		self._key.Close()
		winKernel.closeHandle(self._changeEvent)
		winKernel.closeHandle(self._stopEvent)


def initialize() -> None:
	global _windowsLanguage, _registryWatcher
	_windowsLanguage = languageHandler.getWindowsLanguage()
	_logBrailleTables()
	try:
		_registryWatcher = _RegistryWatcher()
	except OSError:
		log.error("Unable to watch the Windows display language", exc_info=True)
		return
	_registryWatcher.start()


def terminate() -> None:
	global _registryWatcher, _settleTimer
	if _settleTimer:
		_settleTimer.Stop()
		_settleTimer = None
	if _registryWatcher:
		_registryWatcher.stop()
		_registryWatcher = None


def _onRegistryChange() -> None:
	global _settleTimer
	if not _registryWatcher:
		# Terminated while this call was queued.
		return
	if _settleTimer:
		_settleTimer.Start()
	else:
		import wx

		_settleTimer = wx.CallLater(_SETTLE_DELAY_MS, _checkWindowsLanguage)


def _checkWindowsLanguage() -> None:
	global _windowsLanguage
	newLanguage = languageHandler.getWindowsLanguage()
	if newLanguage == _windowsLanguage:
		return
	log.info(f"Windows display language changed from {_windowsLanguage} to {newLanguage}")
	_windowsLanguage = newLanguage
	if languageHandler.isLanguageForced() or config.conf["general"]["language"] != "Windows":
		log.info(f"Not following it, NVDA language is set to {languageHandler.getLanguage()}")
		return
	_prepareSpeechForLanguage(newLanguage)
	_prepareBrailleForLanguage(newLanguage)
	log.info("Restarting NVDA to use the new Windows display language")
	core.restart()


def _prepareSpeechForLanguage(language: str) -> None:
	"""
	Makes the restarted NVDA speak ``language``.
	The voice is saved in the configuration, so the restarted NVDA would otherwise keep the current one.
	When the current synthesizer has no voice for ``language``,
	NVDA falls back to the default synthesizer, which picks one supporting it.
	"""
	import synthDriverHandler

	synth = synthDriverHandler.getSynth()
	if synth is None:
		return
	baseLanguage = language.split("_")[0]
	try:
		if (languageHandler.normalizeLanguage(synth.language or "") or "").split("_")[0] == baseLanguage:
			return
		voiceLanguages: dict[str, str] = {}
		if synth.isSupported("voice"):
			voiceLanguages = {
				voice.id: languageHandler.normalizeLanguage(voice.language) or ""
				for voice in synth.availableVoices.values()
				if voice.language
			}
	except Exception:
		log.error(f"Unable to find a {language} voice for {synth.name}", exc_info=True)
		return
	voiceId = next(
		(voiceId for voiceId, voiceLanguage in voiceLanguages.items() if voiceLanguage == language),
		None,
	) or next(
		(
			voiceId
			for voiceId, voiceLanguage in voiceLanguages.items()
			if voiceLanguage.split("_")[0] == baseLanguage
		),
		None,
	)
	if voiceId:
		log.info(f"Using {synth.name} voice {voiceId} for {language}")
		config.conf["speech"][synth.name]["voice"] = voiceId
	else:
		log.info(f"{synth.name} has no voice for {language}, using the default synthesizer")
		config.conf["speech"]["synth"] = "auto"


_BRAILLE_TABLES_FOR_LANGUAGES: dict[str, tuple[str, str]] = {
	"ar": ("ar-ar-g1.utb", "ar-ar-g1.utb"),
	"de": ("de-g1.ctb", "de-g1-detailed.ctb"),
	"es": ("Es-Es-G0.utb", "Es-Es-G0.utb"),
	"fr": ("fr-bfu-comp8.utb", "fr-bfu-comp8.utb"),
	"it": ("it-it-comp6.utb", "it-it-comp6.utb"),
	"nl": ("nl-comp8.utb", "nl-comp8.utb"),
	"ru": ("ru-litbrl.ctb", "ru-litbrl.ctb"),
	# There is no Swedish input table.
	"sv": ("sv-g0.utb", "auto"),
}
"""
BNW-3934: the output and input braille tables of the languages supported by BNW.
These are the defaults of upstream NVDA.
"""


def _prepareBrailleForLanguage(language: str) -> None:
	"""
	BNW-3934: makes the restarted NVDA use the braille tables of ``language``.
	The output and input tables are set to the tables of ``language`` from ``_BRAILLE_TABLES_FOR_LANGUAGES``,
	or to "auto" so that NVDA uses the default tables of ``language`` from ``brailleTables``.
	"""
	tables = _BRAILLE_TABLES_FOR_LANGUAGES.get(language) or _BRAILLE_TABLES_FOR_LANGUAGES.get(
		language.split("_")[0],
		("auto", "auto"),
	)
	outputTable, inputTable = tables
	log.info(f"Using braille output table {outputTable} and input table {inputTable} for {language}")
	config.conf["braille"]["translationTable"] = outputTable
	config.conf["braille"]["inputTable"] = inputTable


def _logBrailleTables() -> None:
	"""
	BNW-3934: logs the braille tables NVDA started with,
	so that the log shows the tables used after a restart for a new Windows language,
	including the tables "auto" resolves to.
	"""
	import braille
	import brailleInput

	if not braille.handler or not brailleInput.handler:
		return
	# TODO this will change when merging hotfix into dev
	log.info(
		f"Braille output table {braille.handler.table.fileName}"
		f" (configured: {config.conf['braille']['translationTable']}),"
		f" input table {brailleInput.handler.table.fileName}"
		f" (configured: {config.conf['braille']['inputTable']}),"
		f" for Windows language {_windowsLanguage} and NVDA language {languageHandler.getLanguage()}",
	)
