"""Site-independent language analysis shared by Desk and installed search providers."""

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from whoosh.lang import NoStemmer, stemmer_for_language

WORD = re.compile(r"[^\W_]+", re.UNICODE)
RUSSIAN = re.compile(r"[а-яё]+", re.IGNORECASE)
RU_STOP_WORDS = frozenset("и в во на для по к ко о об из с со от у за при над под".split())
DASHES = str.maketrans("‐‑–—", "----")
MAX_QUERY_LENGTH = 180


def fold(value):
	return unicodedata.normalize("NFC", value or "").casefold().translate(DASHES).replace("ё", "е")


def words(value):
	return WORD.findall(fold(value))


@lru_cache(maxsize=1)
def _russian_dictionary():
	from pymorphy3 import MorphAnalyzer

	return MorphAnalyzer(lang="ru")


def code(language):
	return (language or "").replace("_", "-").split("-")[0].lower()


@lru_cache(maxsize=128)
def _stemmer(lang):
	try:
		stem = stemmer_for_language(lang)
		stem("word")
		return stem
	except (NoStemmer, ImportError, ValueError, re.error):
		return None


def mode(language):
	lang = code(language)
	if lang == "ru":
		return "Dictionary"
	return "Stemming" if _stemmer(lang) else "Standard"


def profiles(language):
	values = (language,) if isinstance(language, str) else language
	return tuple(sorted({code(lang) for lang in values if mode(lang) != "Standard"}))


@lru_cache(maxsize=8)
def _detector(languages):
	from lingua import Language, LanguageDetectorBuilder

	active = [lang for lang in Language.all() if lang.iso_code_639_1.name.lower() in languages]
	if len(active) > 1:
		return LanguageDetectorBuilder.from_languages(*active).with_minimum_relative_distance(0.25).build()
	return None


def _compatible(word, languages):
	if RUSSIAN.fullmatch(word):
		return ("ru",) if "ru" in languages else ()
	if word.isalpha():
		script = unicodedata.name(word[0], "").split(" ")[0]
		if script == "ARABIC":
			return ("ar",) if "ar" in languages else ()
		if script == "LATIN":
			return tuple(lang for lang in languages if lang not in {"ru", "ar"})
	return ()


@lru_cache(maxsize=8192)
def _detect(word, languages):
	if len(languages) > 1 and (detector := _detector(languages)):
		if language := detector.detect_language_of(word):
			return (language.iso_code_639_1.name.lower(),)
	return languages


@lru_cache(maxsize=32768)
def forms(word, language="ru", *, query=False):
	languages = _compatible(word, profiles(language))
	if "ru" in languages:
		return _russian_forms(word)
	if query:
		languages = _detect(word, languages)
	terms = [word]
	for lang in languages:
		if stem := _stemmer(lang)(word):
			# Keep stems from different languages in separate term spaces.
			terms.append(f"dx{lang}x{stem}")
	return tuple(terms)


def _russian_forms(word):
	"""Keep the observed form and the most likely distinct dictionary forms."""
	if not RUSSIAN.fullmatch(word):
		return (word,)
	parses = _russian_dictionary().parse(word)
	threshold = parses[0].score / 5
	lemmas = (fold(parse.normal_form) for parse in parses if parse.score >= threshold)
	return tuple(dict.fromkeys((word, *lemmas)))[:4]


@lru_cache(maxsize=2048)
def inflections(word, language="ru"):
	"""Generate full-text anchors. Always verify against the current visible fields."""
	languages = _compatible(word, profiles(language))
	if "ru" not in languages:
		anchors = {word}
		for lang in _detect(word, languages):
			stem = _stemmer(lang)(word)
			if len(stem) >= 3:
				anchors.add(stem)
		return tuple(sorted(anchors))
	lemmas = set(forms(word))
	variants = {word}
	for parse in _russian_dictionary().parse(word):
		if fold(parse.normal_form) in lemmas:
			variants.update(form.word for form in parse.lexeme if RUSSIAN.fullmatch(form.word))
	return tuple(sorted(variants | {fold(form) for form in variants}))


def indexed_terms(value, language="ru"):
	terms = dict.fromkeys(term for word in words(value) for term in forms(word, language))
	return " ".join(terms)


@dataclass(frozen=True)
class SearchQuery:
	text: str
	language: str | tuple[str, ...] = "ru"
	related: bool = False

	def __post_init__(self):
		object.__setattr__(self, "text", " ".join((self.text or "")[:MAX_QUERY_LENGTH].split()))

	@property
	def literal(self):
		return self.text.startswith('"') and self.text.endswith('"')

	@property
	def identifier(self):
		return bool(re.fullmatch(r"[\w./-]*\d[\w./-]*", self.text))

	@property
	def phrase(self):
		return self.text.strip('"') if self.literal else self.text

	@property
	def tokens(self):
		return words(self.phrase)

	@property
	def groups(self):
		tokens = self.tokens
		if "ru" in profiles(self.language) and not self.literal and not self.identifier:
			tokens = [word for word in tokens if word not in RU_STOP_WORDS] or tokens
		return tuple(forms(word, self.language, query=True) for word in dict.fromkeys(tokens))

	def literal_in(self, text):
		needle = fold(self.phrase)
		if not self.tokens:
			return False
		haystack = " ".join(fold(text).split())
		return bool(re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", haystack))

	def inflected_in(self, text):
		if not self.groups or self.literal or self.identifier:
			return False
		content = set(indexed_terms(text, self.language).split())
		return all(content.intersection(group) for group in self.groups)

	def score(self, title, content=""):
		"""Rank literal titles, literal bodies, and inflected forms in that order."""
		if self.literal_in(title):
			return 40
		if self.literal_in(content):
			return 30
		if self.inflected_in(title):
			return 20
		if self.inflected_in(f"{title} {content}"):
			return 10
		return 0


def excerpt(text, query, maximum=180):
	"""Return a short original-text fragment close to a matching word."""
	text = " ".join((text or "").split())
	if len(text) <= maximum:
		return text
	alternatives = set().union(*query.groups)
	match = next(
		(
			word
			for word in WORD.finditer(text)
			if alternatives.intersection(forms(fold(word.group()), query.language))
		),
		None,
	)
	start = max(0, match.start() - maximum // 3) if match else 0
	stop = start + maximum
	return ("…" if start else "") + text[start:stop] + ("…" if stop < len(text) else "")
