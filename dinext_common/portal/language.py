"""Literal and dictionary-based matching for portal search providers."""

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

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


@lru_cache(maxsize=16384)
def forms(word, language="ru"):
	"""Keep the observed form and the most likely distinct dictionary forms."""
	if language != "ru" or not RUSSIAN.fullmatch(word):
		return (word,)
	parses = _russian_dictionary().parse(word)
	threshold = parses[0].score / 5
	lemmas = (fold(parse.normal_form) for parse in parses if parse.score >= threshold)
	return tuple(dict.fromkeys((word, *lemmas)))[:4]


@lru_cache(maxsize=2048)
def inflections(word):
	"""Expand a query word to surface forms already present in a standard index."""
	if not RUSSIAN.fullmatch(word):
		return (word,)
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
	language: str = "ru"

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
		if self.language == "ru" and not self.literal and not self.identifier:
			tokens = [word for word in tokens if word not in RU_STOP_WORDS] or tokens
		return tuple(forms(word, self.language) for word in dict.fromkeys(tokens))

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
