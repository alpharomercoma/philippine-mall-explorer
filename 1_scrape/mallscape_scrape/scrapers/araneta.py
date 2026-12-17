"""Araneta City scraper (Araneta Group, Cubao).

``aranetacity.com`` was rebuilt in October 2026 (the old ``/shopping/<slug>``
pages now 404). Tenants are split across three server-rendered directories,
each filtered by building and paginated 30 to a page (verified 2026-10-21):

- ``GET /shopping?building=<slug>&page=<n>``
- ``GET /dining?building=<slug>&page=<n>``
- ``GET /services?building=<slug>&page=<n>``

Each tenant is one card::

    <article class="est-card">
      ... <h3 class="est-card-title"><a href="/establishment/530">7-Eleven</a></h3>
      <div class="est-card-location"><i ...></i><span> GF, Ali Mall </span></div>
    </article>

The location is ``<floor>, <building name>``; some carry only the building.
A page past the last one keeps the listing container and says so in it
("No shopping establishments found"), which is how pagination ends. Any other
page without cards (a bot challenge served with a 200, a redesign) is an
error rather than the end, or it would silently cut the directory short.

Gotchas:

- An unrecognised ``building`` value is ignored rather than rejected: the
  page then lists every establishment in the complex. A renamed slug would
  silently hand one mall hundreds of other venues' tenants, so every card's
  building is checked against the mall being scraped.
- Since 2026-11 the site offers no filter value for Farmers Plaza at all
  (its option in the directory's own building filter has no value, and
  ``farmers-plaza``, ``Farmers Plaza`` and its id ``5`` are all ignored). A
  mall whose filter is ignored on page 1 is therefore taken from the
  unfiltered directories instead, by the building each card names; those
  are read once per run and shared by every mall that needs them.
- The old single-page directory matched only today's ``/shopping``. Dining
  and services were never captured before this rewrite, which is why the
  chain's listing count roughly doubled with it.

Araneta City is one operator running several adjacent venues. ``/malls`` is
the operator's own list of its four malls, and those are what is scraped. The
other buildings in the directory filter (towers, markets, arcades, hotels,
residences) are recorded in ``registry/araneta_coverage.json``.
"""

from __future__ import annotations

import re

from selectolax.parser import HTMLParser

from mallscape_core import config
from mallscape_core.models import Mall, Store
from mallscape_scrape.fetch import FetchError
from mallscape_scrape.scrapers.base import MallChainScraper

BASE = "https://aranetacity.com"
DIRECTORIES = ("shopping", "dining", "services")
MAX_PAGES = config.MAX_PAGES  # loop guard; the largest directory is 4 pages

# site slug -> (mall_id, display name, address). The mall_ids predate the
# redesign and key the coordinate registry and every earlier snapshot, so
# they stay put even where the site's slug changed (gateway-mall-1).
MALLS = {
    "gateway-mall-1": (
        "gateway-mall", "Gateway Mall 1", "General Roxas Ave., Araneta City, Cubao, Quezon City",
    ),
    "gateway-mall-2": ("gateway-mall-2", "Gateway Mall 2", "Araneta City, Cubao, Quezon City"),
    "ali-mall": ("ali-mall", "Ali Mall", "General Roxas Ave., Araneta City, Cubao, Quezon City"),
    "farmers-plaza": (
        "farmers-plaza", "Farmers Plaza", "General Araneta St., Araneta City, Cubao, Quezon City",
    ),
}


def _text(node) -> str:
    return re.sub(r"\s+", " ", node.text(strip=True)).strip() if node else ""


def parse_cards(html: str) -> list[tuple[str, str, str]]:
    """(establishment id, name, location) for each card on a directory page.

    A card without a title link still yields a row, with an empty name, so
    the caller can tell markup drift apart from a card that is not there.
    """
    cards = []
    for card in HTMLParser(html).css("article.est-card"):
        link = card.css_first("h3.est-card-title a")
        match = re.search(r"/establishment/(\d+)", (link.attributes.get("href") or "") if link else "")
        cards.append((
            match.group(1) if match else "",
            _text(link),
            _text(card.css_first(".est-card-location span")),
        ))
    return cards


def is_end_page(html: str) -> bool:
    """True for the page the site renders past the last one."""
    grid = HTMLParser(html).css_first("div.est-grid-container")
    return grid is not None and "establishments found" in _text(grid)


def directory_buildings(html: str) -> list[str]:
    """The building names the directory's own building filter offers.

    Only ``#buildingFilter``: the page also carries a site-search select with
    its own building list, and a stale entry there must not vouch for a mall.
    """
    tree = HTMLParser(html)
    return [
        _text(o) for o in tree.css("select#buildingFilter option")
        if _text(o) and not _text(o).lower().startswith("all ")
    ]


def same_building(a: str, b: str) -> bool:
    """Building names compared the way a person reads them, not byte for byte."""
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def split_location(location: str) -> tuple[str | None, str]:
    """``"Food Gallery, Ali Mall"`` -> ``("Food Gallery", "Ali Mall")``.

    Split on the last comma: the building is always last, and a floor name
    could itself hold a comma. A bare building name has no floor.
    """
    floor, sep, building = location.rpartition(",")
    if not sep:
        return None, location.strip()
    return floor.strip() or None, building.strip()


class AranetaScraper(MallChainScraper):
    chain = "araneta"

    def __init__(self, fetcher):
        super().__init__(fetcher)
        self._unfiltered: dict[str, list[tuple[str, str, str]]] = {}

    def discover_malls(self) -> list[Mall]:
        self._check_roster()
        return [
            Mall(
                chain=self.chain,
                mall_id=mall_id,
                mall_name=name,
                region="metro-manila",
                address=address,
                source_url=f"{BASE}/shopping?building={slug}",
                extra={"slug": slug, "building": name},
            )
            for slug, (mall_id, name, address) in MALLS.items()
        ]

    def _check_roster(self) -> None:
        """The four malls are hardcoded so their ids and addresses stay
        stable. Check them against the operator's own mall list each run, so
        a new mall or a renamed slug is flagged rather than silently missed.

        A mall can leave /malls and still be open: Farmers Plaza lost its
        link there in 2026-11 while its 207 tenants stayed in the directories.
        So a mall missing from /malls is only an alert if the directories'
        own building list has dropped it too.
        """
        try:
            html = self.fetcher.get_text(f"{BASE}/malls")
        except Exception as exc:
            self.alert(f"could not verify mall roster ({type(exc).__name__})")
            return
        live = set(re.findall(r'href="/shopping\?building=([a-z0-9-]+)"', html))
        if not live:
            self.alert("roster check found no /shopping?building= links on /malls - markup may have changed")
            return
        new, gone = sorted(live - set(MALLS)), sorted(set(MALLS) - live)
        if new:
            self.alert(f"NEW Araneta mall(s) on /malls not scraped: {new} - add to MALLS in araneta.py")
        if not gone:
            return
        try:
            listed = directory_buildings(self.fetcher.get_text(f"{BASE}/shopping"))
        except Exception as exc:
            self.alert(f"mall(s) no longer on /malls: {gone}; could not read the directory's building list ({type(exc).__name__})")
            return
        for slug in gone:
            name = MALLS[slug][1]
            if any(same_building(name, b) for b in listed):
                self.warn(
                    f"{slug}: not linked from /malls, but {name} is still in the directory's "
                    "building list - scraped as before"
                )
            else:
                self.alert(f"mall(s) no longer on /malls: {[slug]} - slug renamed or mall delisted")

    def _pages(self, directory: str, label: str, params: dict):
        """Each page's cards, in order, until the directory's end page."""
        for page in range(1, MAX_PAGES + 1):
            html = self.fetcher.get_text(f"{BASE}/{directory}", {**params, "page": page})
            cards = parse_cards(html)
            if not cards:
                if not is_end_page(html):
                    raise FetchError(
                        f"{label}: /{directory} page {page} has no tenant cards "
                        "and is not the directory's end page - challenge or markup change"
                    )
                return
            unnamed = sum(1 for c in cards if not c[1])
            if unnamed:
                self.alert(
                    f"{label}: {unnamed} /{directory} card(s) on page {page} have no "
                    "title link - markup may have changed"
                )
            yield page, cards
        raise FetchError(f"{label}: /{directory} ran past {MAX_PAGES} pages")

    def _filtered(self, directory: str, slug: str, building: str, mall_id: str):
        """The directory filtered to one building, or None if the site
        ignores that building value and serves the whole complex."""
        kept = []
        for page, cards in self._pages(directory, mall_id, {"building": slug}):
            elsewhere = [c for c in cards if not same_building(split_location(c[2])[1], building)]
            if len(elsewhere) >= len(cards) - len(elsewhere):
                if page == 1:
                    return None
                # The filter held on page 1 and gave way mid-directory: no
                # clean reading of that, so fail rather than guess.
                raise FetchError(
                    f"{mall_id}: building filter ignored on /{directory} page {page} - "
                    f"{len(elsewhere)} of {len(cards)} cards are in other venues"
                )
            if elsewhere:
                self.warn(
                    f"{mall_id}: skipped {len(elsewhere)} /{directory} card(s) located "
                    f"elsewhere: {sorted({split_location(c[2])[1] for c in elsewhere})}"
                )
            kept.extend(c for c in cards if c not in elsewhere)
        return kept

    def _complex(self, directory: str) -> list[tuple[str, str, str]]:
        """Every card in one directory, unfiltered, fetched once per run.

        Not while the fetcher is bypassing its cache: that is the empty-mall
        retry in `scrape_all`, which has to see the live site every time, not
        a memo filled earlier in the run.
        """
        live = bool(getattr(self.fetcher, "_bypass", False))
        if live or directory not in self._unfiltered:
            cards, ids = [], set()
            for _, page_cards in self._pages(directory, "araneta-city", {}):
                for card in page_cards:
                    if card[0] and card[0] in ids:
                        continue  # a card repeated across pages is one tenant
                    ids.add(card[0])
                    cards.append(card)
            if live:
                return cards
            self._unfiltered[directory] = cards
        return self._unfiltered[directory]

    def scrape_mall(self, mall: Mall) -> list[Store]:
        slug, building = mall.extra["slug"], mall.extra["building"]
        stores: list[Store] = []
        seen: set[str] = set()
        for directory in DIRECTORIES:
            cards = self._filtered(directory, slug, building, mall.mall_id)
            if cards is None:
                # The site no longer filters on this building (Farmers Plaza
                # since 2026-11). Every card still names its building, so take
                # this mall's from the unfiltered directory.
                cards = [
                    c for c in self._complex(directory)
                    if same_building(split_location(c[2])[1], building)
                ]
                if not cards:
                    # Unfiltered, nothing names this building: a renamed
                    # building looks exactly like this, and the other
                    # directories would hide it from the zero-store alert.
                    self.alert(
                        f"{mall.mall_id}: /{directory} ignores building={slug}, and no card in "
                        f"the unfiltered directory names {building} - renamed or delisted?"
                    )
                else:
                    self.warn(
                        f"{mall.mall_id}: /{directory} ignores building={slug}; took its "
                        f"{len(cards)} card(s) from the unfiltered directory"
                    )
            for est_id, name, location in cards:
                if not name:
                    continue
                # one establishment, one row: guards against a tenant
                # being filed under two directories
                if est_id and est_id in seen:
                    self.warn(f"{mall.mall_id}: establishment {est_id} listed twice ({name})")
                    continue
                seen.add(est_id)
                # No dedupe by name: a brand with outlets on two floors is
                # two real tenants, and brand analysis dedupes per mall.
                stores.append(
                    Store(
                        chain=self.chain,
                        mall_id=mall.mall_id,
                        store_name_raw=name,
                        category=directory,
                        floor=split_location(location)[0],
                        source="araneta-html",
                    )
                )
        if not stores:
            self.alert(f"{mall.mall_id}: no est-card tenants found - markup may have changed")
        return stores
