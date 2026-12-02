"""Shared CSV/API cleaning. No I/O, historical cutoff, imputation or row deletion."""
import json
import re
from pathlib import Path
import numpy as np
import pandas as pd

SCOPE=json.loads((Path(__file__).resolve().parents[1]/'acquisition/scope.json').read_text())
LIMITS={'MANHATTAN':12,'BRONX':12,'BROOKLYN':18,'QUEENS':14,'STATEN ISLAND':3}
DISTRICTS={f'{b}-{d:02}' for b,n in LIMITS.items() for d in range(1,n+1)}
TON_FIELDS=['refusetonscollected','papertonscollected','mgptonscollected','resorganicstons',
            'schoolorganictons','leavesorganictons','xmastreetons','otherorganicstons']
SENTINELS={'city':{'N/A','UNSPECIFIED','UNKNOWN'},'borough':{'N/A','UNSPECIFIED','UNKNOWN'},
 'park_borough':{'N/A','UNSPECIFIED','UNKNOWN'},'park_facility_name':{'N/A','UNSPECIFIED'},
 'location_type':{'N/A'},'facility_type':{'N/A'},'descriptor_2':{'N/A'},
 'incident_zip':{'N/A','UNSPECIFIED'},'council_district':{'N/A','UNSPECIFIED'},
 'police_precinct':{'N/A','UNSPECIFIED'},'bbl':{'N/A','UNSPECIFIED'}}

def input_frame(records):
    df=pd.DataFrame([records] if isinstance(records,dict) else records).copy().reset_index(drop=True)
    df.columns=[str(c).strip().lower().replace(' ','_') for c in df.columns]
    if df.columns.duplicated().any() or 'district_key' in df:
        raise ValueError('Pass raw records with unambiguous CSV/API column names')
    return df

def numbers(series,integer=False):
    text=series.astype('string').str.strip()
    grouped=text.str.fullmatch(r'[+-]?\d{1,3}(,\d{3})+(\.\d+)?').fillna(False)
    malformed=text.str.contains(',',regex=False).fillna(False)&~grouped
    values=pd.to_numeric(text.mask(malformed).str.replace(',','',regex=False),errors='coerce').astype('Float64')
    invalid=series.notna()&text.ne('')&(values.isna()|~np.isfinite(values.fillna(0)))
    if integer:invalid|=values.notna()&(values.lt(0)|values.mod(1).ne(0)|values.gt(2**53-1))
    return values.mask(invalid).astype('Int64' if integer else 'Float64'),invalid.fillna(False)

def dates(series):
    parsed=pd.to_datetime(series,format='mixed',errors='coerce')
    if isinstance(parsed.dtype,pd.DatetimeTZDtype):return parsed.dt.tz_convert('America/New_York').dt.tz_localize(None)
    if pd.api.types.is_datetime64_any_dtype(parsed):return parsed
    values=[]
    for value in series:
        t=pd.to_datetime(value,errors='coerce')
        values.append(t.tz_convert('America/New_York').tz_localize(None) if pd.notna(t) and t.tzinfo else t)
    return pd.Series(values,index=series.index,dtype='datetime64[ns]')

def district_key(borough,number):
    if not re.fullmatch(r'\d{1,2}',str(number)):return None
    key=f'{str(borough).upper()}-{int(number):02}'
    return key if key in DISTRICTS else None

def request_kind(agency,category,descriptor):
    rule=next((r for r in SCOPE['included'] if r['agency']==agency and r['category']==category),None)
    if rule is None or (rule['descriptors'] is not None and descriptor not in rule['descriptors']):return 'unclassified_review'
    if [agency,category] in SCOPE['service_demand']:return 'service_demand'
    if [agency,category] in SCOPE['mixed_requests']:return 'mixed_or_unspecified'
    return 'adverse_complaint'

def clean_tonnage(records):
    df=input_frame(records)
    for col in ['borough','communitydistrict','borough_id']:
        df[col]=df.get(col,pd.Series(pd.NA,index=df.index)).astype('string').str.strip().replace('',pd.NA)
    df.borough=df.borough.str.upper()
    month=df.get('month',pd.Series(pd.NA,index=df.index)).astype('string')
    month=month.str.replace(r'^(\d{4})\s*/\s*(\d{1,2})$',r'\1-\2-01',regex=True)
    month=month.str.replace(r'^(\d{4})-(\d{2})$',r'\1-\2-01',regex=True)
    df['month']=dates(month)
    df['invalid_month']=df.month.isna()|df.month.dt.day.ne(1)
    df.loc[df.invalid_month,'month']=pd.NaT
    df['invalid_measurement']=False
    for col in TON_FIELDS:
        df[col],bad=numbers(df.get(col,pd.Series(pd.NA,index=df.index)))
        df['invalid_measurement']|=bad|df[col].lt(0).fillna(False)
    df['district_key']=[district_key(b,n) for b,n in zip(df.borough,df.communitydistrict)]
    return df

def clean_bins(records,repeated_site_keys=None):
    df=input_frame(records)
    for col in ['dsny_zone','dsny_district','site_type','site_location','partner']:
        df[col]=df.get(col,pd.Series(pd.NA,index=df.index)).astype('string').str.strip().replace('',pd.NA)
    for col in ['dsny_zone','dsny_district','site_type']:df[col]=df[col].str.upper()
    for col in ['site_type','partner']:df[col]=df[col].mask(df[col].str.upper().isin(['N/A','UNSPECIFIED']))
    df['invalid_bin_count']=False
    for col in ['paper_bins','mgp_bins']:
        df[col],bad=numbers(df.get(col,pd.Series(pd.NA,index=df.index)),integer=True)
        df['invalid_bin_count']|=bad
    prefixes={'M':'MANHATTAN','BX':'BRONX','BK':'BROOKLYN','QE':'QUEENS','QW':'QUEENS','SI':'STATEN ISLAND'}
    zones={'MAN':'MANHATTAN','BX':'BRONX','BKN':'BROOKLYN','BKS':'BROOKLYN','QE':'QUEENS','QW':'QUEENS','SI':'STATEN ISLAND'}
    keys=[]
    for code,zone in zip(df.dsny_district,df.dsny_zone):
        match=re.fullmatch(r'(M|BX|BK|QE|QW|SI)(\d{2})',str(code))
        keys.append(district_key(prefixes[match[1]],match[2]) if match and zones.get(str(zone))==prefixes[match[1]] else None)
    df['district_key']=keys
    cols=['dsny_zone','dsny_district','site_location']
    df['repeated_site_group']=df.duplicated(cols,keep=False)
    if repeated_site_keys:df['repeated_site_group']|=df[cols].apply(tuple,axis=1).isin(repeated_site_keys)
    return df

def clean_311(records):
    df=input_frame(records)
    text_cols=['unique_key','incident_zip','bbl','council_district','police_precinct','agency','agency_name',
      'complaint_type','descriptor','descriptor_2','borough','community_board','city','status',
      'park_borough','park_facility_name','location_type','facility_type','address_type','open_data_channel_type']
    for col in text_cols:
        if col not in df and col not in ['unique_key','borough','community_board','status','agency','complaint_type','descriptor']:continue
        text=df.get(col,pd.Series(pd.NA,index=df.index)).astype('string')
        if col!='unique_key':text=text.str.strip()
        text=text.mask(text.str.strip().eq('')|text.str.upper().isin(SENTINELS.get(col,set())))
        df[col]=text.str.upper() if col in ['city','borough','park_borough','agency'] else text
    if 'park_facility_name' in df:df.park_facility_name=df.park_facility_name.replace({'Crotona Park':'CROTONA PARK'})
    df['input_invalid']=False
    for col in ['created_date','closed_date','due_date','resolution_action_updated_date']:
        if col not in df and col not in ['created_date','closed_date']:continue
        old=df.get(col,pd.Series(pd.NA,index=df.index));df[col]=dates(old)
        df['input_invalid']|=old.notna()&old.astype('string').str.strip().ne('')&df[col].isna()
    for col in ['latitude','longitude','x_coordinate_state_plane','y_coordinate_state_plane']+[c for c in df if c.startswith(':@')]:
        if col in df:
            df[col],bad=numbers(df[col]);df['input_invalid']|=bad
    known={s.casefold():s for s in ['Closed','Open','Assigned','In Progress','Pending','Started','Unspecified','Cancel','Cancelled','Canceled']}
    df.status=df.status.map(lambda v:known.get(str(v).casefold(),v)).astype('string')
    df['input_invalid']|=df.unique_key.isna()|df.created_date.isna()
    board=df.community_board.str.upper().str.extract(r'^(\d{2})\s+(MANHATTAN|BRONX|BROOKLYN|QUEENS|STATEN ISLAND)$')
    df['district_key']=[district_key(b,n) if b==str(reported) else None for n,b,reported in zip(board[0].fillna(''),board[1].fillna(''),df.borough)]
    df['closed_before_created']=df.closed_date.lt(df.created_date)
    df['resolution_before_created']=df.resolution_action_updated_date.lt(df.created_date) if 'resolution_action_updated_date' in df else False
    closed=df.status.eq('Closed').fillna(False)
    df['status_date_conflict']=(closed&df.closed_date.isna())|(~closed&df.closed_date.notna())
    eligible=df.status.eq('Closed').fillna(False)&df.created_date.notna()&df.closed_date.notna()&~df.closed_before_created
    df['closure_duration_hours']=((df.closed_date-df.created_date).dt.total_seconds()/3600).where(eligible).astype('Float64')
    if 'incident_zip' in df:df['zip_format_invalid']=df.incident_zip.notna()&~df.incident_zip.str.fullmatch(r'\d{5}').fillna(False)
    combos=list(zip(df.agency.fillna(''),df.complaint_type.fillna(''),df.descriptor.fillna('')))
    kinds={c:request_kind(*c) for c in set(combos)}
    df['request_kind']=[kinds[c] for c in combos]
    return df
