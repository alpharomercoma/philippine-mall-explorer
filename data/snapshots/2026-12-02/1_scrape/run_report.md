# mallscape run report - 2026-12-02

- **araneta**: 4 malls, 554 store rows
- **ayala**: 32 malls, 5944 store rows
- **filinvest**: 5 malls, 953 store rows
- **fishermall**: 2 malls, 342 store rows
- **megaworld**: 28 malls, 2140 store rows
- **ortigas**: 4 malls, 1303 store rows
- **robinsons**: 54 malls, 8607 store rows
- **sm**: 127 malls, 19772 store rows
- **starmall**: 4 malls, 279 store rows
- **waltermart**: 47 malls, 2220 store rows

## Properties with no tenants

- ⚠ 1 MALL(S) PUBLISHED NOTHING AND ARE NOT ACCOUNTED FOR. Investigate each one, then either fix the scraper or record the evidence in empty_directories.json:
  - araneta:farmers-plaza (Farmers Plaza) - NOT re-checked, so this may be a failed request rather than an empty mall
- 10 mall(s) publish no directory, each on the record:
  - megaworld:the-shoppes-at-mckinley-west (The Shoppes at McKinley West) - checked 2026-08-30: Listed in Megaworld's mall feed as uid bltd1ea5541ca1324e8. All 2,101 entries of the chain-wide tenant feed were scanned and not one references that uid.
  - megaworld:tuscany-at-mckinley-hill (Tuscany at McKinley Hill) - checked 2026-11-28: Listed in Megaworld's mall feed as uid blt22d5a3dcb40f49de (last published 2026-10-29; first seen in the 2026-11-02 scrape). None of the 2,141 entries of the chain-wide tenant feed references that uid, and the query the site's own mall page sends for its stores (reference $in_query name 'Tuscany at McKinley Hill') returns count 0, so the page's 'Find Stores' section renders empty. Megaworld files Tuscany's shops under Venice Grand Canal Mall instead: 24 of that mall's 308 tenants have a Tuscany address ('Tuscany', 'Tuscany Private Estates' or 'Tuscany Private Estate'), and all 24 are scraped there.
  - robinsons:cybergate-bacolod (Robinsons Cybergate Bacolod) - checked 2026-08-30: The mall-info page loads and is titled, but its directory container holds no store-name elements, and vmd.robinsonsmalls.com lists no Cybergate Bacolod page to fall back to. Recorded in robinsons_coverage.json as the one property with a page but no directory.
  - sm:sm-city-zamboanga (SM City Zamboanga) - checked 2026-08-30: The tenants API returns counts:0 for mallCode SMZA, and the public directory page /mall-directory/sm-city-zamboanga/shops/ answers 404.
  - sm:sm-makati (SM Makati) - checked 2026-08-30: The tenants API returns counts:0 for mallCode SMKT, and the public directory page /mall-directory/sm-makati/shops/ answers 404.
  - sm:sm-nuvali (SM Nuvali) - checked 2026-11-28: Listed as mallCode SNUV (first seen in the 2026-11-16 scrape), and its information page shows the mall open 10:00 AM - 09:00 PM daily. The tenants API returns counts:0 for mallCode SNUV, and the public directory page /mall-directory/sm-nuvali/shops/ answers 404.
  - waltermart:mabalacat (WalterMart Mabalacat) - checked 2026-08-30: The mall page offers no category links, and all six category pages render the empty-state alert 'No store available.' with no tenant anchors.
  - waltermart:san-pascual (WalterMart San Pascual) - checked 2026-08-30: The mall page offers no category links, and all six category pages render the empty-state alert 'No store available.' with no tenant anchors.
  - waltermart:silang (WalterMart Silang) - checked 2026-08-30: The mall page offers no category links, and all six category pages render the empty-state alert 'No store available.' with no tenant anchors.
  - waltermart:waltermart-san-rafael (WalterMart San Rafael) - checked 2026-08-30: New to the mall list this run, replacing the delisted Pasay branch. Its category pages render 'No store available.' with no tenant anchors.

## Suspiciously thin malls

- ⚠ 16 malls hold under 25% of their chain's median tenant count:
  - ayala:ayala-serendra: 34 tenants against a chain median of 162.5
  - megaworld:boracay-newcoast: 11 tenants against a chain median of 45.5
  - ortigas:the-strip: 36 tenants against a chain median of 173
  - ortigas:tiendesitas: 39 tenants against a chain median of 173
  - robinsons:the-plaza: 17 tenants against a chain median of 143
  - robinsons:robinsons-cybergate-davao: 24 tenants against a chain median of 143
  - robinsons:robinsons-luisita: 33 tenants against a chain median of 143
  - robinsons:robinsons-tagaytay: 33 tenants against a chain median of 143
  - sm:sm-marketmall-dasmarinas: 16 tenants against a chain median of 161
  - sm:sm-cherry-congressional: 25 tenants against a chain median of 161
  - sm:moa-square: 30 tenants against a chain median of 161
  - sm:sm-cherry-shaw: 37 tenants against a chain median of 161
  - sm:sm-cherry-antipolo: 38 tenants against a chain median of 161
  - sm:sm-by-the-bay: 39 tenants against a chain median of 161
  - starmall:talisay: 10 tenants against a chain median of 81
  - waltermart:altaraza: 1 tenants against a chain median of 49

## Diff vs 2026-11-02
- malls added: ['sm-nuvali']
- no anomalous store-count drops

## Scraper warnings
- sm-city-zamboanga: 0 stores, confirmed against the live site
- sm-makati: 0 stores, confirmed against the live site
- sm-nuvali: 0 stores, confirmed against the live site
- operating malls with no published directory - absent from store data by necessity: Robinsons Townville Pulilan (opened 2010); Robinsons Townville Cabanatuan (opened 2008); Robinsons Townville Meycauayan; Robinsons Townville Regalado; Robinsons Townville BF Paranaque; Robinsons Townville Buhay na Tubig; Robinsons Townville Perdices; The Mall @ NUSTAR (opened 2022)
- cybergate-bacolod: 0 stores, confirmed against the live site
- operating malls with no published directory - absent from store data by necessity: Ayala Malls Arca South (opened 2026-02-13); Ayala Malls Evo City (opened 2025-09-05); The District North Point (opened 2013-04-03); Ayala Malls Parklinks
- the-shoppes-at-mckinley-west: 0 stores, confirmed against the live site
- tuscany-at-mckinley-hill: 0 stores, confirmed against the live site
- mall 'altaraza' exists only in the branches API - not on /malls/
- mabalacat: 0 stores, confirmed against the live site
- san-pascual: 0 stores, confirmed against the live site
- silang: 0 stores, confirmed against the live site
- waltermart-san-rafael: 0 stores, confirmed against the live site
- mall(s) no longer on /malls: ['farmers-plaza'] - slug renamed or mall delisted
- FAILED farmers-plaza: FetchError: farmers-plaza: building filter ignored on /shopping page 1 - 30 of 30 cards are in other venues
- [ortigas] scrape failed entirely (DNSError: Failed to perform, curl: (6) Could not resolve host: ortigasmalls.com. See https://curl.se/libcurl/c/libcurl-errors.html first for more details.); expecting the previous snapshot's rows to be carried forward
- [ortigas] listings collapsed against the previous snapshot; carried that snapshot's rows forward instead (their `fetched` date says so)
