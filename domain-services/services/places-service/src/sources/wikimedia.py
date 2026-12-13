"""Wikidata and Wikipedia: how well known a sight is, and a short text with a picture.

* Wikidata (https://www.wikidata.org/w/api.php, `wbgetentities`): for the
  Wikidata ID of a sight, the number of Wikipedia language editions with an
  article about it. That number is the measure of "well known" here: the
  Castelo de São Jorge has articles in 31 languages, a small local museum in 4.
  The same answer names the article in the wanted language.
* Wikipedia (https://<lang>.wikipedia.org/w/api.php): the first two sentences
  of an article and a thumbnail, for several articles in one request.

Both are the public MediaWiki APIs: no key, no account. The slower Wikidata
query service (SPARQL) is deliberately not used; it timed out in tests.
"""

from __future__ import annotations

from dataclasses import dataclass

from .base import Source

WIKIDATA_URL = "https://www.wikidata.org/w/api.php"
#: IDs per `wbgetentities` request (limit of the API).
ENTITY_BATCH = 50
#: Articles per text request (limit of `exlimit` for intro extracts).
EXTRACT_BATCH = 20


@dataclass(frozen=True)
class Entity:
    #: Number of Wikipedia language editions with an article.
    sitelinks: int
    label: str | None
    description: str | None
    #: Title of the article in the wanted language, or None.
    article: str | None
    #: Language of `article`: the wanted one, or "en" as fallback.
    article_language: str | None


@dataclass(frozen=True)
class Summary:
    extract: str | None
    image_url: str | None
    url: str


class WikidataSource(Source):
    source_id = "wikidata"

    async def entities(self, ids: list[str], *, language: str) -> dict[str, Entity]:
        found: dict[str, Entity] = {}
        for start in range(0, len(ids), ENTITY_BATCH):
            answer = await self._json(WIKIDATA_URL, [
                ("action", "wbgetentities"), ("format", "json"),
                ("ids", "|".join(ids[start:start + ENTITY_BATCH])),
                ("props", "sitelinks|labels|descriptions"), ("languages", f"{language}|en"),
            ])
            try:
                for key, entity in (answer.get("entities") or {}).items():
                    if "missing" in entity:
                        continue
                    # Only the Wikipedias count, not Commons, Wikivoyage or Wikiquote.
                    wikis = {
                        site: link for site, link in (entity.get("sitelinks") or {}).items()
                        if site.endswith("wiki") and site not in ("commonswiki", "specieswiki", "metawiki")
                    }
                    article_language = next(
                        (code for code in (language, "en") if f"{code}wiki" in wikis), None
                    )
                    found[key] = Entity(
                        sitelinks=len(wikis),
                        label=_text(entity.get("labels"), language),
                        description=_text(entity.get("descriptions"), language),
                        article=wikis[f"{article_language}wiki"]["title"] if article_language else None,
                        article_language=article_language,
                    )
            except (KeyError, TypeError, AttributeError) as exc:
                raise self._invalid(exc) from exc
        return found


def _text(values: dict | None, language: str) -> str | None:
    for code in (language, "en"):
        value = (values or {}).get(code, {}).get("value")
        if value:
            return str(value)
    return None


class WikipediaSource(Source):
    source_id = "wikipedia"

    async def summaries(self, titles: list[str], *, language: str) -> dict[str, Summary]:
        """Intro and thumbnail for the given article titles of one language edition."""
        found: dict[str, Summary] = {}
        url = f"https://{language}.wikipedia.org/w/api.php"
        for start in range(0, len(titles), EXTRACT_BATCH):
            chunk = titles[start:start + EXTRACT_BATCH]
            answer = await self._json(url, [
                ("action", "query"), ("format", "json"), ("redirects", "1"),
                ("prop", "extracts|pageimages|info"), ("inprop", "url"),
                ("exintro", "1"), ("explaintext", "1"), ("exsentences", "2"), ("exlimit", "max"),
                ("piprop", "thumbnail"), ("pithumbsize", "480"), ("pilimit", "max"),
                ("titles", "|".join(chunk)),
            ])
            try:
                query = answer.get("query") or {}
                # A redirect or a normalised title answers under another name.
                renamed = {
                    entry["to"]: entry["from"]
                    for entry in [*(query.get("normalized") or []), *(query.get("redirects") or [])]
                }
                for page in (query.get("pages") or {}).values():
                    if "missing" in page:
                        continue
                    title = page["title"]
                    asked = title
                    while asked in renamed and asked not in chunk:
                        asked = renamed[asked]
                    found[asked] = Summary(
                        extract=(page.get("extract") or "").strip() or None,
                        image_url=(page.get("thumbnail") or {}).get("source"),
                        url=page.get("fullurl")
                        or f"https://{language}.wikipedia.org/wiki/{title.replace(' ', '_')}",
                    )
            except (KeyError, TypeError, AttributeError) as exc:
                raise self._invalid(exc) from exc
        return found
