import json
from unittest.mock import patch
import pytest
from lifeline.sources import Fetcher, fetch_retailers, fetch_alerts
from lifeline.__main__ import safe_cell

class FakeFetcher:
    def __init__(self, answers): self.answers=iter(answers)
    def get(self, url): return next(self.answers)

def test_snap_rejects_incomplete_pages():
    f=FakeFetcher([{'editingInfo':{'v':1}},{'count':2},{'features':[]}])
    with pytest.raises(ValueError,match='Truncated'): fetch_retailers(f,'CA')

def test_snap_rejects_mid_extraction_change():
    row={'attributes':{'Record_ID':1,'Store_Name':'Example'},'geometry':{'x':-117,'y':33}}
    f=FakeFetcher([{'editingInfo':{'v':1}},{'count':1},{'features':[row]}, {'editingInfo':{'v':2}},{'count':1}])
    with pytest.raises(ValueError,match='changed during'): fetch_retailers(f,'CA')

def test_snap_rejects_duplicate_business_keys():
    row={'attributes':{'Record_ID':1,'Store_Name':'Example'},'geometry':{'x':-117,'y':33}}
    f=FakeFetcher([{}, {'count':2},{'features':[row,row]}, {}, {'count':2}])
    with pytest.raises(ValueError,match='duplicate'): fetch_retailers(f,'CA')

def test_nws_rejects_cycle():
    url='https://api.weather.gov/alerts/active?area=CA'
    f=FakeFetcher([{'type':'FeatureCollection','features':[],'pagination':{'next':url}}])
    with pytest.raises(ValueError,match='cycle'): fetch_alerts(f,'CA')

def test_disallowed_endpoints_never_requested(tmp_path):
    with patch('lifeline.sources.urlopen') as opener:
        with pytest.raises(ValueError,match='allowlisted'): Fetcher(tmp_path).get('http://127.0.0.1/secrets')
        opener.assert_not_called()

def test_csv_cells_cannot_be_formulas():
    for value in ['=1+1',' +SUM(A1)','@SUM(A1)','-1+2','\tcalc']:
        assert safe_cell(value).startswith("'")
    assert safe_cell('Example Market')=='Example Market'
