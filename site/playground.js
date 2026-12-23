/* Provenance API playground. Sends real requests to this origin with the public demo key
   (or the visitor's own key, which stays in this browser). */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var el = function (tag, attrs, children) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') n.textContent = attrs[k]; else n.setAttribute(k, attrs[k]); });
    (children || []).forEach(function (c) { n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  };
  var METRICS = ['revenue', 'operating_income', 'net_income', 'total_assets', 'operating_cash_flow'];
  var EVENT_TYPES = ['', 'new_listing', 'ipo', 'delisting', 'suspended', 'reinstated', 'modified'];
  // AV-1: a company is a ticker, CIK, ISIN or LEI. The ISIN and LEI are a pair the demo key reads (JPMorgan, CIK 19617, pv)
  var DEFAULTS = { cik: 'AAPL', isin: 'GB00BMTS0Z37', lei: '8I5DZWZKVSZI1NUHU748' };

  /* Catalog: every read-only endpoint, with parameters and sensible defaults. */
  var CATALOG = [
    { group: 'US companies (SEC)', id: 'company-search', path: '/v1/companies/search', desc: 'Find companies by ticker, CIK or name. Matches are ranked and labelled by match type.',
      params: [{ name: 'q', req: true, def: 'apple', help: 'Ticker, CIK or company name' }, { name: 'limit', def: '5' }] },
    { group: 'US companies (SEC)', id: 'company-list', path: '/v1/companies', desc: 'List companies with filters. Sort by name, CIK or last processed.',
      params: [{ name: 'exchange', def: '', help: 'e.g. Nasdaq, NYSE' }, { name: 'sic', def: '', help: 'SEC SIC code' }, { name: 'state', def: '', help: 'State of incorporation' }, { name: 'ingested', type: 'select', options: ['', 'true', 'false'], def: 'true' }, { name: 'sort', type: 'select', options: ['name', 'cik', 'last_processed'], def: 'name' }, { name: 'limit', def: '10' }] },
    { group: 'US companies (SEC)', id: 'company-profile', path: '/v1/companies/{cik}', desc: 'Canonical profile with a link to the EDGAR filing list, ingestion state and counts.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }] },
    { group: 'US companies (SEC)', id: 'company-filings', path: '/v1/companies/{cik}/filings', desc: 'Recent filings, newest first, with SEC acceptance time (null when the SEC gives none) and the filing index link.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'form_type', def: '', help: 'e.g. 10-K, 10-Q, 8-K' }, { name: 'since', type: 'date', def: '' }, { name: 'limit', def: '5' }] },
    { group: 'US companies (SEC)', id: 'company-facts', path: '/v1/companies/{cik}/facts', desc: 'Normalized facts with units, periods, source tag, accession and mapping version on every row.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'metric', type: 'select', options: METRICS, def: 'revenue' }, { name: 'period', type: 'select', options: ['annual', 'quarterly', 'all'], def: 'annual' }, { name: 'include_derived', type: 'select', options: ['false', 'true'], def: 'false', help: 'Quarters derived by subtraction, marked derived=true' }, { name: 'as_of', type: 'date', def: '', help: 'Point in time: only what was filed by this date' }, { name: 'limit', def: '5' }] },
    { group: 'US companies (SEC)', id: 'company-freshness', path: '/v1/companies/{cik}/freshness', desc: 'Last SEC fetch, detection and processing times. Latency only where comparable timestamps exist.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }] },
    { group: 'US companies (SEC)', id: 'company-overview', path: '/v1/companies/{cik}/overview', desc: 'Everything known about a company for one page: identity, key figures with TTM, latest filings and events.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'US companies (SEC)', id: 'company-statement', path: '/v1/companies/{cik}/statements/{statement}', desc: 'A whole statement in one request, 10+ years, each cell citing its filing; derived rows marked.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'statement', loc: 'path', req: true, type: 'select', options: ['income', 'balance', 'cash_flow'], def: 'income' }, { name: 'period', type: 'select', options: ['annual', 'quarterly'], def: 'annual' }, { name: 'periods', def: '3', help: 'Columns: up to 20 annual, 80 quarterly' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'US companies (SEC)', id: 'company-dividends', path: '/v1/companies/{cik}/dividends', desc: 'Dividends declared per share by period, each with its filing; payout ratio where both figures exist.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'period', type: 'select', options: ['annual', 'quarterly'], def: 'annual' }, { name: 'periods', def: '5' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'US companies (SEC)', id: 'company-segments', path: '/v1/companies/{cik}/segments', desc: 'Revenue and profit by business segment, geography and product, from the 10-K.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'US companies (SEC)', id: 'valuation-inputs', path: '/v1/companies/{cik}/valuation-inputs', desc: 'The filed figures a valuation needs, each with its filing and a reason when blank. No price, no multiple.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'US companies (SEC)', id: 'company-earnings', path: '/v1/companies/{cik}/earnings', desc: 'Each period\u2019s diluted EPS and revenue as reported, and the date its results were filed (8-K item 2.02). Reported figures only.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'period', type: 'select', options: ['quarterly', 'annual'], def: 'quarterly' }, { name: 'limit', def: '8' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'US companies (SEC)', id: 'company-shares', path: '/v1/companies/{cik}/shares', desc: 'Share counts over time: each cover count and weighted average, with its filing and its split basis.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'period', type: 'select', options: ['quarterly', 'annual'], def: 'quarterly' }, { name: 'from', type: 'date', def: '' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'US companies (SEC)', id: 'company-splits', path: '/v1/companies/{cik}/splits', desc: 'Stock splits: ratio, kind and effective date, each with the filing that disclosed it.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'US companies (SEC)', id: 'company-news', path: '/v1/companies/{cik}/news', desc: 'What the company announced in its own 8-Ks (items 2.02, 1.01, 2.01, 5.02): each press release\u2019s heading as written, else the item\u2019s label, and its first words, with the document. No sentiment or summary.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'items', type: 'select', options: ['', '2.02', '1.01', '2.01', '5.02'], def: '' }, { name: 'from', type: 'date', def: '' }, { name: 'as_of', type: 'date', def: '' }, { name: 'limit', def: '5' }] },
    { group: 'Ownership and insiders', id: 'company-ownership', path: '/v1/companies/{cik}/ownership', desc: 'Institutional holders from Form 13F for the latest complete quarter. Information, not signals.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'as_of', type: 'date', def: '' }, { name: 'limit', def: '5' }] },
    { group: 'Ownership and insiders', id: 'fund-holders', path: '/v1/companies/{cik}/fund-holders', desc: 'Registered funds and ETFs holding the company, from each fund\u2019s Form N-PORT. Never added together.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'sort', type: 'select', options: ['value', 'pct_of_fund', 'shares', 'report_date', 'fund'], def: 'value' }, { name: 'limit', def: '5' }] },
    { group: 'Ownership and insiders', id: 'insider-transactions', path: '/v1/insider-transactions', desc: 'Open-market insider buys and sales across companies (Form 4 codes P and S). Information, not signals.',
      params: [{ name: 'type', type: 'select', options: ['all', 'buy', 'sell'], def: 'all' }, { name: 'sort', type: 'select', options: ['date', 'value', 'filed'], def: 'date' }, { name: 'cik', def: '', help: 'One company: ticker or CIK' }, { name: 'min_value', def: '', help: 'USD, e.g. 1000000' }, { name: 'since', type: 'date', def: '' }, { name: 'limit', def: '5' }] },
    { group: 'Ownership and insiders', id: 'managers', path: '/v1/managers', desc: 'Form 13F managers by name or CIK.',
      params: [{ name: 'q', req: true, def: 'berkshire', help: 'Manager name or CIK' }, { name: 'limit', def: '5' }] },
    { group: 'Ownership and insiders', id: 'manager', path: '/v1/managers/{cik}', desc: 'A Form 13F manager\u2019s portfolio for a quarter, with changes since the one before.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '1067983', help: 'The manager\u2019s CIK, e.g. 1067983 (Berkshire Hathaway)' }, { name: 'quarter', type: 'date', def: '', help: 'Quarter end; empty for the latest' }, { name: 'sort', type: 'select', options: ['value', 'change', 'name'], def: 'value' }, { name: 'limit', def: '5' }] },
    { group: 'Ownership and insiders', id: 'managers-activity', path: '/v1/managers/activity', desc: 'Companies most bought or sold by funds in a quarter, by net managers.',
      params: [{ name: 'direction', type: 'select', options: ['bought', 'sold'], def: 'bought' }, { name: 'min_holders', def: '20' }, { name: 'limit', def: '5' }] },
    { group: 'Ownership and insiders', id: 'activists', path: '/v1/activists', desc: 'Schedule 13D stakes across companies: new, increased, decreased, exited or switched.',
      params: [{ name: 'kind', type: 'select', options: ['new', 'increased', 'decreased', 'exited', 'switched', 'all'], def: 'all' }, { name: 'since', type: 'date', def: '' }, { name: 'min_percent', def: '' }, { name: 'limit', def: '5' }] },
    { group: 'Filings and IPOs', id: 'search-filings', path: '/v1/search/filings', desc: 'Words and phrases inside stored 10-K, prospectus and 8-K sections, each hit with its document on sec.gov.',
      params: [{ name: 'q', req: true, def: 'tariff', help: 'Words, a "quoted phrase", or, -word' }, { name: 'section', def: '', help: 'e.g. 10k:1A, earnings_release' }, { name: 'sort', type: 'select', options: ['date', 'relevance'], def: 'date' }, { name: 'limit', def: '5' }] },
    { group: 'Filings and IPOs', id: 'filing-sections', path: '/v1/filings/{accession}/sections', desc: 'The 10-K items held for one annual report (Item 1A Risk Factors and Item 7 MD&A of the latest two 10-Ks for about 300 companies), each with its size.',
      params: [{ name: 'accession', loc: 'path', req: true, def: '0000320193-26-000026', help: 'A 10-K accession number' }] },
    { group: 'Filings and IPOs', id: 'filing-section', path: '/v1/filings/{accession}/sections/{item}', desc: 'One 10-K item\u2019s text as filed, with its heading and a link to the document on EDGAR Archives.',
      params: [{ name: 'accession', loc: 'path', req: true, def: '0000320193-26-000026', help: 'A 10-K accession number' }, { name: 'item', loc: 'path', req: true, type: 'select', options: ['1A', '7'], def: '1A' }] },
    { group: 'Filings and IPOs', id: 'ipos', path: '/v1/ipos', desc: 'Companies going public: registration, effectiveness, listing and pricing, each step with its filing.',
      params: [{ name: 'stage', type: 'select', options: ['', 'confidential', 'filed', 'amended', 'effective', 'listing', 'priced', 'withdrawn'], def: '' }, { name: 'kind', type: 'select', options: ['', 'ipo', 'spin_off'], def: '' }, { name: 'limit', def: '5' }] },
    { group: 'Facts across companies', id: 'facts-screen', path: '/v1/facts/screen', desc: 'Rank one metric across all ingested companies for a calendar year or quarter, with provenance on each row.', periods: true,
      params: [{ name: 'metric', type: 'select', options: METRICS, def: 'total_assets', req: true }, { name: 'period', type: 'select', options: ['annual', 'quarterly'], def: 'annual' }, { name: 'year', type: 'select', options: [], req: true, help: 'Years with data, newest first' }, { name: 'quarter', type: 'select', options: [], showIf: { period: 'quarterly' }, help: 'Calendar quarter of the period end' }, { name: 'unit', def: 'USD' }, { name: 'order', type: 'select', options: ['desc', 'asc'], def: 'desc' }, { name: 'as_of', type: 'date', def: '', help: 'Point in time: only what was filed by this date. Some metrics answer 400 as_of_unavailable: “Point-in-time screening is not yet available for this metric; GET /v1/stats lists the metrics in features.dated_screen_blocked. Today\'s screen and each company\'s dated statements are available.”' }, { name: 'limit', def: '10' }] },
    { group: 'Event feed', id: 'events', path: '/v1/events', desc: 'New SEC filings and listing events in one ordered feed. Pass next_cursor as after to continue; follow it live at /v1/events/stream (SSE, your own key).',
      params: [{ name: 'types', type: 'select', options: ['', 'filing', 'listing'], def: '' }, { name: 'form_type', def: '', help: 'Filings only, e.g. 8-K,10-Q' }, { name: 'mic', def: '', help: 'Listing events only, e.g. XLON' }, { name: 'after', def: '', help: 'next_cursor from the previous page' }, { name: 'limit', def: '10' }] },
    { group: 'Event feed', id: 'news', path: '/v1/news', desc: 'Announcements across up to 25 companies at once, newest first: each 8-K press release\u2019s heading as written (else the item\u2019s label), with the document.',
      params: [{ name: 'symbols', req: true, def: 'AAPL,MSFT', help: 'Tickers or CIKs, comma-separated, at most 25' }, { name: 'items', type: 'select', options: ['', '2.02', '1.01', '2.01', '5.02'], def: '' }, { name: 'from', type: 'date', def: '' }, { name: 'limit', def: '10' }] },
    { group: 'Listings: EU and UK', id: 'listing-events', path: '/v1/markets/events', desc: 'New listings, delistings, suspensions and name changes from ESMA FIRDS, FCA FIRDS and GLEIF.',
      params: [{ name: 'event_type', type: 'select', options: EVENT_TYPES, def: '' }, { name: 'region', type: 'select', options: ['', 'europe', 'uk'], def: '' }, { name: 'mic', def: '', help: 'Venue code, e.g. XPAR, XLON, XETA' }, { name: 'since', type: 'date', def: '', help: 'event_date on or after' }, { name: 'limit', def: '10' }] },
    { group: 'Listings: EU and UK', id: 'listing-instruments', path: '/v1/markets/instruments', desc: 'Search instruments on covered venues by issuer name, symbol or LEI.',
      params: [{ name: 'q', def: '', help: 'Issuer name, symbol or LEI' }, { name: 'region', type: 'select', options: ['', 'europe', 'uk'], def: 'europe' }, { name: 'country', def: '', help: 'ISO country, e.g. FR' }, { name: 'status', type: 'select', options: ['', 'listed', 'delisted', 'suspended'], def: 'listed' }, { name: 'first_trade_since', type: 'date', def: '' }, { name: 'limit', def: '10' }] },
    { group: 'Listings: EU and UK', id: 'listing-instrument', path: '/v1/markets/instruments/{isin}', desc: 'Every venue listing of one ISIN plus the issuer identity from GLEIF.',
      params: [{ name: 'isin', loc: 'path', req: true, def: '@isin' }] },
    { group: 'Listings: EU and UK', id: 'listing-issuer', path: '/v1/markets/issuers/{lei}', desc: 'Issuer identity by LEI and its listings.',
      params: [{ name: 'lei', loc: 'path', req: true, def: '@lei' }] },
    { group: 'Listings: EU and UK', id: 'venues', path: '/v1/markets/', desc: 'Venues covered, with listed and delisted counts and last-seen time.', params: [] },
    { group: 'Company research', id: 'executive-pay', path: '/v1/companies/{cik}/executive-pay', desc: 'Pay versus performance from the proxy (Item 402(v)): CEO pay and compensation actually paid, TSR, peer TSR, net income. As disclosed in the proxy.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'Company research', id: 'insider-plans', path: '/v1/companies/{cik}/insider-plans', desc: 'Rule 10b5-1 plans adopted or terminated, and Form 144 notices with the Form 4 sale matched to each. Information, not signals.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'since', type: 'date', def: '' }, { name: 'as_of', type: 'date', def: '' }, { name: 'limit', def: '5' }] },
    { group: 'Company research', id: 'company-changes', path: '/v1/companies/{cik}/changes', desc: 'What changed in the latest 10-K: risk factors and MD&A headings added, removed and reworded against the previous one. 404 changes_not_available with a reason when not read yet.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'as_of', type: 'date', def: '' }] },
    { group: 'Company research', id: 'filing-changes', path: '/v1/filings/{accession}/changes', desc: 'The same comparison for one annual report, by accession number.',
      params: [{ name: 'accession', loc: 'path', req: true, def: '0000320193-26-000026', help: 'An annual report accession number' }] },
    { group: 'Company research', id: 'company-calendar', path: '/v1/companies/{cik}/calendar', desc: 'Filing deadlines (derived, with their basis), late notices, lock-up and quiet-period ends.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'from', type: 'date', def: '' }, { name: 'to', type: 'date', def: '' }, { name: 'kinds', def: '', help: 'e.g. filing_deadline,late_notice' }] },
    { group: 'Company research', id: 'calendar-ciks', path: '/v1/calendar', desc: 'The calendar for up to 50 companies at once.',
      params: [{ name: 'ciks', req: true, def: 'AAPL,MSFT', help: 'Comma list of tickers or CIKs' }, { name: 'from', type: 'date', def: '' }, { name: 'to', type: 'date', def: '' }] },
    { group: 'Company research', id: 'comment-letters', path: '/v1/companies/{cik}/comment-letters', desc: 'SEC comment letters and the company’s replies, threaded by file number, with topics from a reviewed keyword list.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'topic', def: '', help: 'e.g. segments, non_gaap' }, { name: 'limit', def: '5' }] },
    { group: 'Company research', id: 'corporate-tree', path: '/v1/companies/{cik}/corporate-tree', desc: 'GLEIF Level 2 parents or the reporting exception, GLEIF children and exhibit 21 subsidiaries.',
      params: [{ name: 'cik', loc: 'path', req: true, def: '19617' }, { name: 'children_limit', def: '5' }, { name: 'subsidiaries_limit', def: '5' }] },
    { group: 'Company research', id: 'private-raises', path: '/v1/private-raises', desc: 'Form D exempt offerings, last eight quarters. Self-reported by the issuer on Form D; amounts as filed. Raised means the amount sold.',
      params: [{ name: 'industry', def: 'Biotechnology', help: 'Industry group as filed' }, { name: 'exclude_industry', def: '', help: 'e.g. Pooled Investment Fund' }, { name: 'min_sold', def: '50000000', help: 'Amount sold, US dollars' }, { name: 'order', type: 'select', options: ['', 'sold'], def: '' }, { name: 'include_suspect', type: 'select', options: ['', 'true'], def: '' }, { name: 'state', def: '' }, { name: 'from', type: 'date', def: '' }, { name: 'to', type: 'date', def: '' }, { name: 'limit', def: '5' }] },
    { group: 'Company research', id: 'company-private-raises', path: '/v1/companies/{cik}/private-raises', desc: 'One issuer’s Form D offerings (often none for companies that file 10-Ks).',
      params: [{ name: 'cik', loc: 'path', req: true, def: '@cik' }, { name: 'limit', def: '5' }] },
    { group: 'Public (no key)', id: 'stats', path: '/v1/stats', nokey: true, desc: 'Coverage and health of this deployment.', params: [] },
    { group: 'Public (no key)', id: 'plans', path: '/v1/public/plans', nokey: true, desc: 'Plan limits and prices: list, launch and yearly.', params: [] }
  ];

  var current = null, lang = 'curl', lastBody = null;

  /* ---- key handling ---- */
  var saved = null; try { saved = localStorage.getItem('prv_api_key'); } catch (e) {}
  if (saved) { $('pg-use-mine').hidden = false; }
  $('pg-use-demo').addEventListener('click', function () { $('pg-key').value = 'demo'; keyNote(); renderCode(); loadPeriods(); });
  $('pg-use-mine').addEventListener('click', function () { $('pg-key').value = saved || ''; keyNote(); renderCode(); loadPeriods(); });
  $('pg-key').addEventListener('input', function () { keyNote(); renderCode(); });
  $('pg-key').addEventListener('change', function () { loadPeriods(); });
  function keyNote() {
    var k = $('pg-key').value.trim();
    $('pg-key').type = !k || k === 'demo' ? 'text' : 'password'; // a reader's own key is masked; the demo key is shown
    $('pg-key-note').textContent = k === 'demo' ? '' : (k ? 'Your key stays in this browser.' : 'No key: only public endpoints will work.');
    $('pg-use-demo').hidden = k === 'demo';
  }

  /* ---- catalog ---- */
  function renderCatalog() {
    var box = $('pg-catalog'); box.innerHTML = ''; var lastGroup = null;
    CATALOG.forEach(function (ep) {
      if (ep.group !== lastGroup) { box.appendChild(el('div', { class: 'pg-group', text: ep.group })); lastGroup = ep.group; }
      var b = el('button', { type: 'button', class: 'pg-item', 'data-id': ep.id }, [el('span', { class: 'm', text: 'GET' }), el('span', { text: ep.path.replace('/v1', '') })]);
      if (ep.nokey) b.appendChild(el('span', { class: 'tag', text: 'no key' }));
      b.addEventListener('click', function () { press(null); select(ep.id, true); });
      box.appendChild(b);
    });
  }
  function select(id, focus) {
    current = CATALOG.filter(function (e) { return e.id === id; })[0] || CATALOG[0];
    document.querySelectorAll('.pg-item').forEach(function (b) { b.setAttribute('aria-current', String(b.getAttribute('data-id') === current.id)); });
    $('pg-path').textContent = current.path; $('pg-desc').textContent = current.desc;
    var box = $('pg-params'); box.innerHTML = '';
    if (!current.params.length) box.appendChild(el('p', { class: 'muted small', text: 'No parameters.' }));
    current.params.forEach(function (p) {
      var id = 'pg-p-' + p.name, input;
      var def = typeof p.def === 'string' && p.def.charAt(0) === '@' ? DEFAULTS[p.def.slice(1)] || '' : (p.def || '');
      if (p.type === 'select') {
        input = el('select', { id: id, name: p.name });
        setOptions(input, p.options.map(function (o) { return { value: o, label: o === '' ? '(any)' : o }; }), def);
      } else {
        input = el('input', { id: id, name: p.name, type: p.type === 'date' ? 'date' : 'text', value: def, autocomplete: 'off', spellcheck: 'false' });
      }
      input.addEventListener('input', renderCode); input.addEventListener('change', renderCode);
      var label = el('label', { for: id }, [p.name, p.req ? el('span', { class: 'req', text: ' *' }) : '', el('span', { class: 'loc', text: ' ' + (p.loc || 'query') })]);
      var help = p.help || (p.name === 'cik' ? 'Ticker, CIK, ISIN or LEI, e.g. AAPL' : '');
      box.appendChild(el('div', { class: 'pg-field', id: id + '-field' }, [label, input].concat(help ? [el('small', { text: help })] : [])));
    });
    applyShowIf();
    if (current.periods) {
      ['metric', 'period', 'unit'].forEach(function (n) { $('pg-p-' + n).addEventListener('change', loadPeriods); });
      $('pg-p-year').addEventListener('change', function () { fillQuarters(); renderCode(); });
      $('pg-p-period').addEventListener('change', applyShowIf);
      loadPeriods();
    }
    $('pg-hint').textContent = current.nokey ? 'Public endpoint: no key needed.' : '';
    try { history.replaceState(null, '', '#' + current.id); } catch (e) {}
    renderCode();
    if (focus) { var first = box.querySelector('input,select'); if (first) first.focus(); }
  }

  function setOptions(select, options, value) {
    select.innerHTML = '';
    options.forEach(function (o) { var opt = el('option', { value: o.value, text: o.label }); if (o.value === value) opt.selected = true; select.appendChild(opt); });
  }
  function shown(p) {
    return !p.showIf || Object.keys(p.showIf).every(function (k) { var f = $('pg-p-' + k); return f && f.value === p.showIf[k]; });
  }
  function applyShowIf() {
    current.params.forEach(function (p) { var f = $('pg-p-' + p.name + '-field'); if (f) f.hidden = !shown(p); });
    renderCode();
  }

  /* Year and quarter choices come from the data: /v1/facts/screen/periods counts the companies
     with a usable value in each calendar year and quarter. */
  var periods = null, periodsSeq = 0;
  var fmtCount = function (n) { return n.toLocaleString('en-US') + (n === 1 ? ' company' : ' companies'); };
  // Default to the newest period that most companies have reported, not one still filling in.
  var busiest = function (list) {
    var max = Math.max.apply(null, list.map(function (x) { return x.companies; }));
    return list.filter(function (x) { return x.companies >= max / 2; })[0] || list[0];
  };
  function loadPeriods() {
    if (!current || !current.periods) return;
    var seq = ++periodsSeq, key = $('pg-key').value.trim() || 'demo';
    var q = new URLSearchParams({ metric: $('pg-p-metric').value, period: $('pg-p-period').value, unit: $('pg-p-unit').value.trim() || 'USD' });
    var year = $('pg-p-year'); setOptions(year, [{ value: '', label: 'Loading…' }], ''); renderCode();
    fetch('/v1/facts/screen/periods?' + q, { headers: { 'X-API-Key': key, Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; })
      .then(function (d) {
        if (seq !== periodsSeq || !current.periods) return;
        periods = d && d.years && d.years.length ? d.years : null;
        var prev = year.value;
        if (periods) {
          var keep = periods.filter(function (y) { return String(y.year) === prev; })[0];
          setOptions(year, periods.map(function (y) { return { value: String(y.year), label: y.year + ' · ' + fmtCount(y.companies) }; }), String((keep || busiest(periods)).year));
        } else {
          // No answer (no key, offline or no data): offer recent years without counts.
          var now = new Date().getFullYear(), ys = [];
          for (var y = now; y >= now - 15; y--) ys.push({ value: String(y), label: String(y) });
          setOptions(year, ys, String(now - 1));
        }
        fillQuarters();
        renderCode();
      });
  }
  function fillQuarters() {
    var quarter = $('pg-p-quarter'); if (!quarter) return;
    var prev = quarter.value, y = $('pg-p-year').value;
    var info = periods ? periods.filter(function (x) { return String(x.year) === y; })[0] : null;
    var qs = info && info.quarters.length ? info.quarters : (periods ? [] : [1, 2, 3, 4].map(function (n) { return { quarter: n }; }));
    if (!qs.length) { setOptions(quarter, [{ value: '', label: 'No quarters in ' + y }], ''); return; }
    var opts = qs.slice().reverse().map(function (x) { return { value: String(x.quarter), label: 'Q' + x.quarter + (x.companies ? ' · ' + fmtCount(x.companies) : '') }; });
    var keep = qs.filter(function (x) { return String(x.quarter) === prev; })[0];
    setOptions(quarter, opts, String((keep || (qs[0].companies ? busiest(qs.slice().reverse()) : qs[qs.length - 1])).quarter));
  }

  /* ---- request building ---- */
  function buildUrl() {
    var path = current.path, q = new URLSearchParams(), missing = [];
    current.params.forEach(function (p) {
      if (!shown(p)) return;
      var v = ($('pg-p-' + p.name) || {}).value; v = v == null ? '' : String(v).trim();
      if (p.req && !v) missing.push(p.name);
      if (p.loc === 'path') path = path.replace('{' + p.name + '}', encodeURIComponent(v || '{' + p.name + '}'));
      else if (v !== '') q.set(p.name, v);
    });
    var qs = q.toString();
    return { path: path + (qs ? '?' + qs : ''), missing: missing };
  }
  function renderCode() {
    if (!current) return;
    // a reader's own key never goes into the code shown (it is copied, shared and screenshotted): the public demo key
    // as itself, any other as the environment variable it should live in (security, PM 18 Dec)
    var u = buildUrl(), full = location.origin + u.path, key = $('pg-key').value.trim(), own = key && key !== 'demo', hdr = current.nokey || !key ? '' : own ? '$PROVENANCE_API_KEY' : key, code;
    if (lang === 'curl') code = 'curl -sS ' + (hdr ? '-H "X-API-Key: ' + hdr + '" ' : '') + '"' + full + '"';
    else if (lang === 'python') code = (hdr && own ? 'import os\n' : '') + 'import requests\n\nresp = requests.get(\n    "' + full + '",\n' + (hdr ? '    headers={"X-API-Key": ' + (own ? 'os.environ["PROVENANCE_API_KEY"]' : '"' + hdr + '"') + '},\n' : '') + '    timeout=30,\n)\nresp.raise_for_status()\nprint(resp.json())';
    else code = 'const resp = await fetch("' + full + '"' + (hdr ? ', {\n  headers: { "X-API-Key": ' + (own ? 'process.env.PROVENANCE_API_KEY' : '"' + hdr + '"') + ' },\n}' : '') + ');\nconst data = await resp.json();\nconsole.log(data);';
    $('pg-code').textContent = code;
    $('pg-send').disabled = u.missing.length > 0;
    if (u.missing.length) $('pg-hint').textContent = 'Required: ' + u.missing.join(', ');
    else if (!current.nokey) $('pg-hint').textContent = '';
  }
  document.querySelectorAll('#pg-tabs .tab').forEach(function (t) {
    t.addEventListener('click', function () { lang = t.getAttribute('data-lang'); document.querySelectorAll('#pg-tabs .tab').forEach(function (x) { x.setAttribute('aria-pressed', String(x === t)); }); renderCode(); });
  });

  /* ---- send ---- */
  $('pg-form').addEventListener('submit', function (e) {
    e.preventDefault();
    var u = buildUrl(); if (u.missing.length) return;
    var key = $('pg-key').value.trim(), headers = { Accept: 'application/json' };
    if (key && !current.nokey) headers['X-API-Key'] = key;
    var started = performance.now();
    $('pg-status').textContent = 'sending…'; $('pg-status').className = 'badge'; $('pg-send').disabled = true;
    fetch(u.path, { headers: headers }).then(function (r) {
      return r.text().then(function (text) {
        var ms = Math.round(performance.now() - started), body = text;
        try { body = JSON.parse(text); } catch (err) {}
        lastBody = text;
        $('pg-status').textContent = r.status + ' ' + (r.statusText || ''); $('pg-status').className = 'badge s' + String(r.status).charAt(0);
        var meta = [ms + ' ms', (text.length / 1024).toFixed(1) + ' KB'];
        var rid = r.headers.get('X-Request-ID'); if (rid) meta.push(rid);
        var ra = r.headers.get('Retry-After'); if (ra) meta.push('retry after ' + ra + ' s');
        $('pg-meta').textContent = meta.join(' · ');
        renderJson(body); $('pg-copy-resp').disabled = false;
        $('pg-upsell').hidden = !(key === 'demo' && (r.status === 401 || r.status === 403 || r.status === 429));
        showCitation(body); resolved(body);
      });
    }).catch(function () {
      $('pg-status').textContent = 'network error'; $('pg-status').className = 'badge s5';
      $('pg-response').textContent = 'The request did not reach the API. It may be offline.';
    }).then(function () { $('pg-send').disabled = false; });
  });

  /* What a ticker, ISIN or LEI resolved to (AV-1 "resolved"); on 409 the candidates, on 404 the suggestions, each one
     click away. The page never picks a company for the reader. */
  var BY = { cik: 'CIK', ticker: 'ticker', former_ticker: 'former ticker', isin: 'ISIN', lei: 'LEI' };
  function resolved(body) {
    var box = $('pg-resolved'), r = body && body.resolved, e = body && body.error, f = $('pg-p-cik');
    box.textContent = ''; box.hidden = true;
    if (r && r.cik) { box.hidden = false; box.textContent = (r.input ? r.input + ' → ' : '') + (r.name || 'a company') + ', CIK ' + parseInt(r.cik, 10) + ' (by ' + (BY[r.matched_by] || r.matched_by) + ')'; return; }
    var list = e && (e.code === 'ambiguous_company' ? e.candidates : e.code === 'company_not_found' ? e.suggestions : null);
    if (!list || !list.length || !f) return;
    box.hidden = false;
    box.appendChild(document.createTextNode(e.code === 'ambiguous_company' ? 'More than one company matches. Choose one: ' : 'No exact match. Did you mean: '));
    list.forEach(function (c) {
      var b = el('button', { type: 'button', class: 'btn small', text: [c.ticker, c.name, 'CIK ' + parseInt(c.cik, 10)].filter(Boolean).join(' · ') + (c.active === false ? ' (no longer active)' : '') });
      b.addEventListener('click', function () { f.value = String(parseInt(c.cik, 10)); renderCode(); $('pg-form').requestSubmit(); });
      box.append(b, ' ');
    });
  }

  /* The filing behind the first row, so the citation is the first thing read. sec.gov Archives links only. */
  var ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//;
  function showCitation(body) {
    var box = $('pg-cite'), row = body && body.data && body.data[0];
    box.hidden = true; box.innerHTML = '';
    if (!row || typeof row !== 'object' || !ARCHIVE.test(row.source_url || '')) return;
    var what = [row.period_label || (row.period_fiscal_year && (row.period_class === 'annual' ? 'FY' + row.period_fiscal_year : row.period_fiscal_year)), row.form_type, row.filed_date && 'filed ' + day(row.filed_date)].filter(Boolean).join(' · ');
    box.appendChild(document.createTextNode('Every row cites its filing. Row 1 came from ' + (what || 'this filing') + ': '));
    box.appendChild(el('a', { href: row.source_url, rel: 'noopener', target: '_blank', text: 'open it on sec.gov' }));
    if (row.quality_status && row.quality_status !== 'ok') box.appendChild(document.createTextNode(' (quality: ' + row.quality_status + ')'));
    box.hidden = false;
  }
  function day(iso) { var d = new Date(iso + 'T00:00:00Z'); return isNaN(d) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }); }
  var CITE_KEYS = { '"source_url"': 1, '"accession_number"': 1, '"quality_status"': 1, '"source_tag"': 1 };

  function renderJson(body) {
    var out = $('pg-response'); out.innerHTML = '';
    if (typeof body === 'string') { out.textContent = body; return; }
    var text = JSON.stringify(body, null, 2);
    var re = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false)\b|\bnull\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g, last = 0, m, citeNext = false, docNext = false;
    while ((m = re.exec(text))) {
      if (m.index > last) out.appendChild(document.createTextNode(text.slice(last, m.index)));
      var cls = m[1] ? (m[2] ? 'k' : 's') : m[3] ? 'b' : m[0] === 'null' ? 'z' : 'n';
      if (m[2] && CITE_KEYS[m[1]]) { citeNext = true; cls += ' cite'; }
      else if (!m[2] && citeNext) { cls += ' cite'; citeNext = false; }
      if (m[2]) docNext = m[1] === '"doc_url"';
      // an error's doc_url (AV-4) opens its entry on /docs/errors/, the only in-site link a response holds
      else if (docNext && m[1]) { docNext = false; var d = JSON.parse(m[1]); if (/^\/docs\/errors\/#[a-z_]+$/.test(d)) { out.appendChild(el('a', { class: cls, href: d, text: m[1] })); last = re.lastIndex; continue; } }
      var raw = m[1] || m[0], url = cls.indexOf('cite') > -1 && m[1] && !m[2] ? JSON.parse(raw) : '';
      out.appendChild(ARCHIVE.test(url) ? el('a', { class: cls, href: url, rel: 'noopener', target: '_blank', text: raw }) : el('span', { class: cls, text: raw }));
      if (m[2]) out.appendChild(document.createTextNode(m[2]));
      last = re.lastIndex;
    }
    if (last < text.length) out.appendChild(document.createTextNode(text.slice(last)));
  }

  function copy(text, btn) {
    var done = function () { var t = btn.textContent; btn.textContent = 'Copied'; setTimeout(function () { btn.textContent = t; }, 1400); };
    try { navigator.clipboard.writeText(text).then(done, function () {}); } catch (e) {}
  }
  $('pg-copy-code').addEventListener('click', function () { copy($('pg-code').textContent, $('pg-copy-code')); });
  $('pg-copy-resp').addEventListener('click', function () { if (lastBody) copy(lastBody, $('pg-copy-resp')); });

  /* ---- P2-5: question first. Each question fills one endpoint for the company chosen above and runs it; the path-first
     catalogue stays beside it as All endpoints. The 10-K question looks up the latest 10-K's accession first (one call
     on the same key), then asks for its sections. ---- */
  var ASK = [
    { q: 'How has revenue changed?', id: 'company-facts', set: { metric: 'revenue', period: 'annual' } },
    { q: 'Who owns it?', id: 'company-ownership', set: { limit: '5' } },
    { q: 'Are insiders selling?', id: 'insider-transactions', set: { type: 'sell', sort: 'date' } },
    { q: 'What is in its latest 10-K?', id: 'filing-sections', tenk: true },
    { q: 'When does it report earnings?', id: 'company-earnings', set: { period: 'quarterly', limit: '4' } }
  ], asked = null;
  function press(a) { asked = a; [].forEach.call($('pg-chips').children, function (b, i) { b.setAttribute('aria-pressed', String(ASK[i] === a)); }); }
  function ask(a) {
    var co = $('pg-co').value; DEFAULTS.cik = co; press(a);
    var go = function (extra) {
      select(a.id);
      var s = Object.assign({ cik: co }, a.set, extra);
      Object.keys(s).forEach(function (k) { var f = $('pg-p-' + k); if (f) f.value = s[k]; });
      renderCode(); $('pg-form').requestSubmit();
    };
    if (!a.tenk) return go();
    var key = $('pg-key').value.trim(), h = { Accept: 'application/json' }; if (key) h['X-API-Key'] = key;
    fetch('/v1/companies/' + encodeURIComponent(co) + '/filings?form_type=10-K&limit=1', { headers: h }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; })
      .then(function (d) { var f = d && d.data && d.data[0]; go({ accession: f ? f.accession_number : '' }); });
  }
  ASK.forEach(function (a) { var b = el('button', { type: 'button', class: 'pg-chip', 'aria-pressed': 'false', text: a.q }); b.addEventListener('click', function () { ask(a); }); $('pg-chips').appendChild(b); });
  $('pg-co').addEventListener('change', function () { DEFAULTS.cik = $('pg-co').value; if (asked) ask(asked); });

  /* ---- defaults: Apple when it is a showcase company here, else the first one ---- */
  function loadDefaults() {
    return fetch('/v1/public/companies').then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      var ciks = d && d.data ? d.data.map(function (c) { return String(parseInt(c.cik, 10)); }) : [];
      if (ciks.length && ciks.indexOf('320193') === -1) DEFAULTS.cik = ciks[0];
      var list = d && d.data ? d.data.filter(function (c) { return c.ticker; }) : [];
      if (list.length) { var co = $('pg-co'); co.textContent = ''; list.forEach(function (c) { co.appendChild(el('option', { value: c.ticker, text: (c.legal_name === c.legal_name.toUpperCase() ? c.legal_name.toLowerCase().replace(/\b[a-z]/g, function (m) { return m.toUpperCase(); }) : c.legal_name) + ' (' + c.ticker + ')' })); }); co.value = DEFAULTS.cik === 'AAPL' && list.some(function (c) { return c.ticker === 'AAPL'; }) ? 'AAPL' : list[0].ticker; DEFAULTS.cik = co.value; }
    }).catch(function () {});
  }

  renderCatalog(); keyNote();
  var hash = (location.hash || '').replace('#', ''), autorun = /:run$/.test(hash);
  hash = hash.replace(/:run$/, '');
  var linked = CATALOG.some(function (e) { return e.id === hash; });
  // No link: the first question, asked and answered, so the first screen shows a cited answer.
  select(linked ? hash : 'company-facts');
  loadDefaults().then(function () {
    if (!linked) return ask(ASK[0]);
    select(current.id);
    // Shareable links: /playground/#<endpoint>:run sends the request on open; a bare link only selects.
    if (autorun) $('pg-form').requestSubmit();
  });
})();
