# A part of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.
# Copyright (C) 2026 Technologies Humanware

# A part of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""BNW-3833: unit tests for the windowsLanguageTracking module."""

from types import SimpleNamespace
import unittest
from unittest import mock

from synthDriverHandler import VoiceInfo
import windowsLanguageTracking


def _makeSynth(language: str, voiceLanguages: dict[str, str]) -> SimpleNamespace:
	return SimpleNamespace(
		name="fakeSynth",
		language=language,
		isSupported=lambda setting: setting == "voice",
		availableVoices={
			voiceId: VoiceInfo(voiceId, voiceId, voiceLanguage)
			for voiceId, voiceLanguage in voiceLanguages.items()
		},
	)


class Test_checkWindowsLanguage(unittest.TestCase):
	def setUp(self):
		self.conf = {"general": {"language": "Windows"}, "speech": {"synth": "fakeSynth", "fakeSynth": {}}}
		self.restart = mock.Mock()
		self.prepareSpeech = mock.Mock()
		self.prepareBraille = mock.Mock()
		patches = (
			mock.patch.object(windowsLanguageTracking.config, "conf", self.conf),
			mock.patch.object(windowsLanguageTracking.core, "restart", self.restart),
			mock.patch.object(windowsLanguageTracking, "_prepareSpeechForLanguage", self.prepareSpeech),
			mock.patch.object(windowsLanguageTracking, "_prepareBrailleForLanguage", self.prepareBraille),
			mock.patch.object(windowsLanguageTracking, "_windowsLanguage", "en_US"),
			mock.patch.object(
				windowsLanguageTracking.languageHandler, "isLanguageForced", return_value=False
			),
		)
		for patch in patches:
			patch.start()
			self.addCleanup(patch.stop)

	def _check(self, newLanguage: str) -> None:
		with mock.patch.object(
			windowsLanguageTracking.languageHandler,
			"getWindowsLanguage",
			return_value=newLanguage,
		):
			windowsLanguageTracking._checkWindowsLanguage()

	def test_unchangedLanguage(self):
		self._check("en_US")
		self.restart.assert_not_called()

	def test_changedLanguage(self):
		self._check("fr_CA")
		self.prepareSpeech.assert_called_once_with("fr_CA")
		self.prepareBraille.assert_called_once_with("fr_CA")
		self.restart.assert_called_once()
		# The restarted NVDA is not restarted again for the same language.
		self._check("fr_CA")
		self.restart.assert_called_once()

	def test_configuredLanguage(self):
		self.conf["general"]["language"] = "de"
		self._check("fr_CA")
		self.restart.assert_not_called()

	def test_languageForcedFromCommandLine(self):
		with mock.patch.object(
			windowsLanguageTracking.languageHandler, "isLanguageForced", return_value=True
		):
			self._check("fr_CA")
		self.restart.assert_not_called()


class Test_prepareSpeechForLanguage(unittest.TestCase):
	def setUp(self):
		self.conf = {"speech": {"synth": "fakeSynth", "fakeSynth": {"voice": "en-US voice"}}}
		patch = mock.patch.object(windowsLanguageTracking.config, "conf", self.conf)
		patch.start()
		self.addCleanup(patch.stop)

	def _prepare(self, synth: SimpleNamespace, language: str) -> None:
		with mock.patch("synthDriverHandler.getSynth", return_value=synth):
			windowsLanguageTracking._prepareSpeechForLanguage(language)

	def test_sameLanguage(self):
		self._prepare(_makeSynth("en_US", {"en-GB voice": "en_GB"}), "en_GB")
		self.assertEqual(self.conf["speech"]["fakeSynth"]["voice"], "en-US voice")

	def test_voiceWithSameCountry(self):
		voices = {"en-US voice": "en_US", "fr-FR voice": "fr_FR", "fr-CA voice": "fr-CA"}
		self._prepare(_makeSynth("en_US", voices), "fr_CA")
		self.assertEqual(self.conf["speech"]["fakeSynth"]["voice"], "fr-CA voice")
		self.assertEqual(self.conf["speech"]["synth"], "fakeSynth")

	def test_voiceWithSameLanguage(self):
		self._prepare(_makeSynth("en_US", {"en-US voice": "en_US", "fr-FR voice": "fr_FR"}), "fr_CA")
		self.assertEqual(self.conf["speech"]["fakeSynth"]["voice"], "fr-FR voice")

	def test_noVoice(self):
		self._prepare(_makeSynth("en_US", {"en-US voice": "en_US"}), "fr_CA")
		self.assertEqual(self.conf["speech"]["synth"], "auto")
		self.assertEqual(self.conf["speech"]["fakeSynth"]["voice"], "en-US voice")


class Test_prepareBrailleForLanguage(unittest.TestCase):
	"""BNW-3934: the restarted NVDA uses the braille tables of the new language."""

	def setUp(self):
		self.conf = {"braille": {"translationTable": "en-ueb-g1.ctb", "inputTable": "en-ueb-g1.ctb"}}
		patch = mock.patch.object(windowsLanguageTracking.config, "conf", self.conf)
		patch.start()
		self.addCleanup(patch.stop)

	def _prepare(self, language: str) -> dict[str, str]:
		windowsLanguageTracking._prepareBrailleForLanguage(language)
		return self.conf["braille"]

	def test_languageWithTables(self):
		for language, outputTable, inputTable in (
			("ar_SA", "ar-ar-g1.utb", "ar-ar-g1.utb"),
			("de_DE", "de-g1.ctb", "de-g1-detailed.ctb"),
			("es_ES", "Es-Es-G0.utb", "Es-Es-G0.utb"),
			("fr_CA", "fr-bfu-comp8.utb", "fr-bfu-comp8.utb"),
			("fr", "fr-bfu-comp8.utb", "fr-bfu-comp8.utb"),
			("it_IT", "it-it-comp6.utb", "it-it-comp6.utb"),
			("nl_NL", "nl-comp8.utb", "nl-comp8.utb"),
			("ru_RU", "ru-litbrl.ctb", "ru-litbrl.ctb"),
			("sv_SE", "sv-g0.utb", "auto"),
		):
			with self.subTest(language=language):
				self.assertEqual(
					self._prepare(language),
					{"translationTable": outputTable, "inputTable": inputTable},
				)

	def test_languageWithoutTables(self):
		for language in ("en_US", "ja_JP"):
			with self.subTest(language=language):
				self.assertEqual(self._prepare(language), {"translationTable": "auto", "inputTable": "auto"})

	def test_tablesExist(self):
		import brailleTables

		for language, tables in windowsLanguageTracking._BRAILLE_TABLES_FOR_LANGUAGES.items():
			outputTable, inputTable = tables
			with self.subTest(language=language):
				self.assertTrue(brailleTables.getTable(outputTable).output)
				if inputTable != "auto":
					self.assertTrue(brailleTables.getTable(inputTable).input)
