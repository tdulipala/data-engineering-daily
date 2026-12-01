"""Bounded, retrying official-data connectors with immutable raw evidence."""
from __future__ import annotations
import hashlib, json, os, re, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

SNAP = 'https://services1.arcgis.com/RLQu0rK7h4kbsBq5/arcgis/rest/services/snap_retailer_location_data/FeatureServer/0'
NWS = 'https://api.weather.gov'
USER_AGENT = 'LifelineLedger/0.1 (+https://github.com/tdulipala/data-engineering-daily)'
MAX_BYTES = 30_000_000

def utcnow():
    return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()

def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()

class Fetcher:
    def __init__(self, raw_dir):
        self.raw_dir = Path(raw_dir)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.receipts = []

    def get(self, url):
        parsed = urlparse(url)
        if parsed.scheme != 'https' or parsed.hostname not in {'api.weather.gov','services1.arcgis.com'}:
            raise ValueError('Only allowlisted official HTTPS data endpoints are permitted')
        for attempt in range(3):
            try:
                req = Request(url, headers={'User-Agent':USER_AGENT, 'Accept':'application/geo+json, application/json'})
                with urlopen(req, timeout=40) as response:
                    raw = response.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise ValueError('Source response exceeds 30 MB limit')
                value = json.loads(raw)
                if isinstance(value, dict) and 'error' in value:
                    raise ValueError(f'Source API error: {value["error"]}')
                sha = hashlib.sha256(raw).hexdigest()
                path = self.raw_dir / (sha + '.json')
                if not path.exists():
                    path.write_bytes(raw)
                self.receipts.append({'url':url,'retrieved_at':utcnow(),'sha256':sha,'file':path.name,'bytes':len(raw)})
                return value
            except (HTTPError, URLError, TimeoutError) as exc:
                retryable = not isinstance(exc, HTTPError) or exc.code in (429,500,502,503,504)
                if not retryable or attempt == 2:
                    raise
                retry_after = exc.headers.get('Retry-After','') if isinstance(exc, HTTPError) else ''
                delay = int(retry_after) if retry_after.isdigit() else 2 ** attempt
                if delay > 30:
                    raise RuntimeError('Source asks for a longer retry delay; retry this capture later') from exc
                time.sleep(delay)
        raise AssertionError('Unreachable')

def query(fetcher, **params):
    return fetcher.get(SNAP + '/query?' + urlencode({'f':'json',**params}))

def fetch_retailers(fetcher, state, county=None):
    where = "State='" + state + "'"
    if county:
        where += " AND County='" + county.replace("'", "''") + "'"
    before = fetcher.get(SNAP + '?f=json')
    expected = query(fetcher, where=where, returnCountOnly='true')['count']
    features, offset = [], 0
    while offset < expected:
        result = query(fetcher, where=where, outFields='*', outSR='4326',
                       orderByFields='ObjectId ASC', resultOffset=offset, resultRecordCount=2000)
        page = result.get('features', [])
        if not page:
            raise ValueError('Truncated SNAP pagination; previous snapshot remains usable')
        features.extend(page)
        offset += len(page)
        if not result.get('exceededTransferLimit'):
            break
    after = fetcher.get(SNAP + '?f=json')
    final_count = query(fetcher, where=where, returnCountOnly='true')['count']
    if len(features) != expected or final_count != expected:
        raise ValueError('SNAP count changed or pagination incomplete; recapture later')
    if before.get('editingInfo') != after.get('editingInfo'):
        raise ValueError('SNAP dataset changed during extraction; recapture later')
    ids = [f['attributes'].get('Record_ID') for f in features]
    if None in ids or len(set(ids)) != len(ids):
        raise ValueError('Missing or duplicate SNAP business identifiers')
    rows = []
    for f in features:
        a=f['attributes']; g=f.get('geometry') or {}
        rows.append(dict(id=str(a['Record_ID']),name=a.get('Store_Name','').strip(),
            address=a.get('Store_Street_Address',''),city=a.get('City',''),state=a.get('State',''),
            county=a.get('County',''),zip=a.get('Zip_Code',''),type=a.get('Store_Type',''),
            lat=g.get('y',a.get('Latitude')),lon=g.get('x',a.get('Longitude'))))
    stamp=after.get('editingInfo',{}).get('dataLastEditDate')
    updated=datetime.fromtimestamp(stamp/1000,timezone.utc).isoformat().replace('+00:00','Z') if stamp else None
    return rows, {'name':'usda_snap','url':SNAP,'retrieved_at':utcnow(),'updated_at':updated,
                  'sha256':digest(rows),'complete':True,'record_count':len(rows),
                  'cadence':'USDA locator data is typically refreshed every two weeks',
                  'query':where}

def fetch_alerts(fetcher,state):
    url=NWS+'/alerts/active?'+urlencode({'area':state}); first=url
    features=[]; seen_urls=set()
    for _ in range(30):
        if url in seen_urls:
            raise ValueError('NWS pagination cycle')
        seen_urls.add(url)
        result=fetcher.get(url)
        if result.get('type') != 'FeatureCollection' or not isinstance(result.get('features'),list):
            raise ValueError('Unexpected NWS response contract')
        features.extend(result['features'])
        url=(result.get('pagination') or {}).get('next')
        if not url: break
    else: raise ValueError('NWS pagination limit exceeded')
    ids=[f.get('properties',{}).get('id') or f.get('id') for f in features]
    if None in ids or len(set(ids))!=len(ids):
        raise ValueError('Missing/duplicate alerts in NWS capture')
    return features,{'name':'nws_alerts','url':first,'retrieved_at':utcnow(),
                     'sha256':digest(features),'complete':True,'record_count':len(features),
                     'cadence':'Point-in-time capture; no unattended refresh is configured'}

def capture(out_dir,state='CA',county=None):
    if not re.fullmatch('[A-Z]{2}',state): raise ValueError('State must be a two-letter uppercase code')
    if county and (len(county)>80 or not re.fullmatch("[A-Za-z .'-]+",county)):
        raise ValueError('County contains unsupported characters')
    county=county.upper() if county else None
    root=Path(out_dir); root.mkdir(parents=True,exist_ok=True)
    fetcher=Fetcher(root/'raw')
    retailers,retailer_source=fetch_retailers(fetcher,state,county)
    alerts,alert_source=fetch_alerts(fetcher,state)
    urls=sorted({z for a in alerts if not a.get('geometry') for z in a.get('properties',{}).get('affectedZones',[])})
    if len(urls)>400: raise ValueError('Too many zone lookups for one capture; narrow state scope')
    zones={}; errors=[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures={pool.submit(fetcher.get,u):u for u in urls}
        for future in as_completed(futures):
            u=futures[future]
            try: zones[u]=future.result()
            except Exception as exc: errors.append({'url':u,'error':str(exc)[:300]})
    now=utcnow()
    bundle=dict(schema_version=1,captured_at=now,mode='captured_public_data',scope={'state':state,'county':county},
                sources=[alert_source,retailer_source],alerts=alerts,retailers=retailers,zones=zones,zone_errors=errors)
    # Write full capture only after all mandatory sources have been verified.
    target=root/'capture.json'; temp=root/'capture.tmp'
    temp.write_bytes(canonical(bundle)); os.replace(temp,target)
    manifest={'captured_at':now,'scope':bundle['scope'],'bundle_sha256':digest(bundle),'requests':sorted(fetcher.receipts,key=lambda r:r['url'])}
    (root/('manifest-'+now.replace(':','-')+'.json')).write_text(json.dumps(manifest,indent=2))
    return bundle
