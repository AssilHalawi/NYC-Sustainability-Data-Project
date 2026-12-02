# Data profile — raw datasets

This report contains actual executed results from `data_profiling.ipynb`. It describes raw data before cleaning. The code reads raw files only; numeric/date conversions are temporary analytical views. No cleaned data is read or written.

## 1. Source fields and meanings

```text
tonnage
```

|  | field | portal_type | meaning |
| --- | --- | --- | --- |
| 0 | month | text | Year and Month |
| 1 | borough | text | One of the 5 boroughs within NYC |
| 2 | communitydistrict | text | One of NYC's 59 community districts which corr... |
| 3 | refusetonscollected | number | Tons of trash or refuse collected per month fr... |
| 4 | papertonscollected | number | Tons of source-separated recyclable paper coll... |
| 5 | mgptonscollected | number | Tons of source-separated recyclable metal, gla... |
| 6 | resorganicstons | number | Tons of source-separated residential organics ... |
| 7 | schoolorganictons | number | Tons of source-separated organics collected pe... |
| 8 | leavesorganictons | number | Tons of source-separated leaves collected per ... |
| 9 | xmastreetons | number | Tons of Christmas trees collected curbside by ... |
| 10 | otherorganicstons | number | Tons of other organic material collected per m... |
| 11 | borough_id | text | ID used to identify NYC boroughs. 1 = Manhatta... |

```text
bins
```

|  | field | portal_type | meaning |
| --- | --- | --- | --- |
| 0 | dsny_zone | text | DSNY Zones which are Brooklyn North (BKN), Bro... |
| 1 | dsny_district | text | DSNY District which contains DSNY Zone Abbrevi... |
| 2 | site_type | text | Type of site where public recycling bins are l... |
| 3 | site_location | text | Site name, address, corner, or intersection wh... |
| 4 | partner | text | Name of partner organization that maintains th... |
| 5 | paper_bins | text | Number of public recycling bins for recyclable... |
| 6 | mgp_bins | text | Number of public recycling bins for recyclable... |

```text
311
```

|  | field | portal_type | meaning |
| --- | --- | --- | --- |
| 0 | unique_key | text | Unique identifier of a Service Request (SR) in... |
| 1 | created_date | calendar_date | Date SR was created\n |
| 2 | closed_date | calendar_date | Date SR was closed by responding agency\n |
| 3 | agency | text | Acronym of responding City Government Agency\n |
| 4 | agency_name | text | Full Agency name of responding City Government... |
| 5 | complaint_type | text | This is the first level of a hierarchy identif... |
| 6 | descriptor | text | This is associated to the Problem (formerly Co... |
| 7 | descriptor_2 | text | A third level of detail about the Problem (for... |
| 8 | location_type | text | Describes the type of location used in the add... |
| 9 | incident_zip | text | Incident location zip code, provided by geo va... |
| 10 | incident_address | text | House number of incident address provided by s... |
| 11 | street_name | text | Street name of incident address provided by th... |
| 12 | cross_street_1 | text | First Cross street based on the geo validated ... |
| 13 | cross_street_2 | text | Second Cross Street based on the geo validated... |
| 14 | intersection_street_1 | text | First intersecting street based on geo validat... |
| 15 | intersection_street_2 | text | Second intersecting street based on geo valida... |
| 16 | address_type | text | Type of incident location information availabl... |
| 17 | city | text | City of the incident location provided by geov... |
| 18 | landmark | text | If the incident location is identified as a La... |
| 19 | facility_type | text | If available, this field describes the type of... |
| 20 | status | text | Status of SR submitted \n |
| 21 | due_date | calendar_date | Date when responding agency is expected to upd... |
| 22 | resolution_description | text | Describes the last action taken on the SR by t... |
| 23 | resolution_action_updated_date | calendar_date | Date when responding agency last updated the S... |
| 24 | community_board | text | Provided by geovalidation.\n |
| 25 | council_district | text | The City Council district where the service re... |
| 26 | police_precinct | text | The NYPD precinct where the service request is... |
| 27 | bbl | text | Borough Block and Lot, provided by geovalidati... |
| 28 | borough | text | Provided by the submitter and confirmed by geo... |
| 29 | x_coordinate_state_plane | number | Geo validated, X coordinate of the incident lo... |
| 30 | y_coordinate_state_plane | number | Geo validated, Y coordinate of the incident l... |
| 31 | open_data_channel_type | text | Indicates how the SR was submitted to 311. i.... |
| 32 | park_facility_name | text | If the incident location is a Parks Dept facil... |
| 33 | park_borough | text | The borough of incident if it is a Parks Dept ... |
| 34 | vehicle_type | text | If the incident is a taxi, this field describe... |
| 35 | taxi_company_borough | text | If the incident is identified as a taxi, this ... |
| 36 | taxi_pick_up_location | text | If the incident is identified as a taxi, this ... |
| 37 | bridge_highway_name | text | If the incident is identified as a Bridge/High... |
| 38 | bridge_highway_direction | text | If the incident is identified as a Bridge/High... |
| 39 | road_ramp | text | If the incident location was Bridge/Highway th... |
| 40 | bridge_highway_segment | text | Additional information on the section of the B... |
| 41 | latitude | number | Geo based Lat of the incident location\n |
| 42 | longitude | number | Geo based Long of the incident location\n |
| 43 | location | point | Combination of the geo based lat & long of the... |
| 44 | :@computed_region_f5dn_yrer | number | This column was automatically created in order... |
| 45 | :@computed_region_yeji_bk3q | number | This column was automatically created in order... |
| 46 | :@computed_region_sbqj_enih | number | This column was automatically created in order... |
| 47 | :@computed_region_92fq_4b7q | number | This column was automatically created in order... |

## 2. Waste tonnage

Read CSV fields as text so formatting problems remain visible. Properly grouped commas are parsed only in a statistical view; malformed values remain missing in that view. Ton units are unchanged. High IQR values are review candidates, not confirmed errors.

```text
Records: 25355 columns: 12 exact duplicates: 0
```

|  | field | loaded_type | missing | missing_percent | distinct |
| --- | --- | --- | --- | --- | --- |
| 0 | MONTH | object | 0 | 0.000000 | 438 |
| 1 | BOROUGH | object | 0 | 0.000000 | 5 |
| 2 | COMMUNITYDISTRICT | object | 0 | 0.000000 | 18 |
| 3 | REFUSETONSCOLLECTED | object | 0 | 0.000000 | 20273 |
| 4 | PAPERTONSCOLLECTED | object | 2434 | 9.599684 | 8754 |
| 5 | MGPTONSCOLLECTED | object | 2077 | 8.191678 | 7122 |
| 6 | RESORGANICSTONS | object | 21552 | 85.000986 | 1863 |
| 7 | SCHOOLORGANICTONS | object | 22629 | 89.248669 | 1097 |
| 8 | LEAVESORGANICTONS | object | 24474 | 96.525340 | 694 |
| 9 | XMASTREETONS | object | 23670 | 93.354368 | 570 |
| 10 | OTHERORGANICSTONS | object | 24026 | 94.758430 | 342 |
| 11 | BOROUGH_ID | object | 0 | 0.000000 | 5 |

|  | count | mean | std | min | 25% | 50% | 75% | max |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| REFUSETONSCOLLECTED | 25355.0 | 4240.013981 | 1553.765193 | 8.4 | 3127.8 | 4061.6 | 5192.25 | 10413.9 |
| PAPERTONSCOLLECTED | 22921.0 | 447.675965 | 269.293823 | 0.0 | 259.0 | 398.8 | 583.1 | 2129.7 |
| MGPTONSCOLLECTED | 23278.0 | 354.934324 | 181.536835 | 0.0 | 223.4 | 335.1 | 458.9 | 1254.6 |
| RESORGANICSTONS | 3803.0 | 96.419064 | 95.64251 | 0.4 | 29.3 | 66.5 | 129.6 | 785.5 |
| SCHOOLORGANICTONS | 2726.0 | 54.971387 | 38.457045 | 0.1 | 28.8 | 44.2 | 71.0 | 265.7 |
| LEAVESORGANICTONS | 881.0 | 166.233371 | 268.620749 | 0.6 | 12.9 | 58.6 | 197.3 | 1857.3 |
| XMASTREETONS | 1685.0 | 26.273887 | 25.107979 | 0.4 | 9.6 | 18.0 | 35.1 | 186.0 |
| OTHERORGANICSTONS | 1329.0 | 12.368021 | 19.650035 | 0.0 | 4.4 | 8.8 | 14.5 | 490.6 |

```text
Date range: 1990-01-01 00:00:00 2026-10-01 00:00:00 missing months: ['1990-02', '1990-03', '1990-04', '1990-05']
Months with other than 59 rows: 14
Repeated district/month keys: 0
Comma-formatted values: {'REFUSETONSCOLLECTED': 0, 'PAPERTONSCOLLECTED': 0, 'MGPTONSCOLLECTED': 0, 'RESORGANICSTONS': 0, 'SCHOOLORGANICTONS': 0, 'LEAVESORGANICTONS': 26, 'XMASTREETONS': 0, 'OTHERORGANICSTONS': 0}
```

|  | REFUSETONSCOLLECTED | PAPERTONSCOLLECTED | MGPTONSCOLLECTED | RESORGANICSTONS | SCHOOLORGANICTONS | LEAVESORGANICTONS | XMASTREETONS | OTHERORGANICSTONS |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| year |  |  |  |  |  |  |  |  |
| 1990 | 89 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 1991 | 604 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 1992 | 708 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 1993 | 708 | 457 | 439 | 0 | 0 | 6 | 0 | 9 |
| 1994 | 708 | 697 | 696 | 0 | 0 | 6 | 56 | 32 |
| 1995 | 708 | 708 | 708 | 0 | 0 | 9 | 56 | 24 |
| 1996 | 708 | 708 | 708 | 0 | 0 | 6 | 36 | 7 |
| 1997 | 708 | 650 | 708 | 0 | 0 | 19 | 61 | 0 |
| 1998 | 708 | 601 | 708 | 0 | 0 | 43 | 59 | 2 |
| 1999 | 708 | 579 | 708 | 0 | 0 | 73 | 59 | 0 |
| 2000 | 708 | 534 | 708 | 0 | 0 | 77 | 59 | 0 |
| 2001 | 708 | 598 | 708 | 0 | 0 | 81 | 59 | 0 |
| 2002 | 708 | 637 | 708 | 0 | 0 | 1 | 59 | 1 |
| 2003 | 708 | 610 | 438 | 0 | 0 | 2 | 11 | 0 |
| 2004 | 708 | 684 | 583 | 0 | 0 | 53 | 58 | 1 |
| 2005 | 708 | 708 | 708 | 0 | 0 | 49 | 59 | 1 |
| 2006 | 708 | 708 | 708 | 0 | 0 | 59 | 59 | 1 |
| 2007 | 708 | 708 | 708 | 0 | 0 | 51 | 59 | 6 |
| 2008 | 708 | 708 | 708 | 0 | 0 | 2 | 59 | 6 |
| 2009 | 708 | 708 | 708 | 0 | 0 | 0 | 59 | 0 |
| 2010 | 708 | 708 | 708 | 0 | 0 | 0 | 59 | 0 |
| 2011 | 708 | 708 | 708 | 0 | 0 | 0 | 12 | 0 |
| 2012 | 708 | 708 | 708 | 0 | 8 | 0 | 59 | 66 |
| 2013 | 708 | 708 | 708 | 15 | 40 | 0 | 67 | 62 |
| 2014 | 708 | 708 | 708 | 69 | 114 | 0 | 60 | 61 |
| 2015 | 708 | 708 | 708 | 127 | 152 | 0 | 59 | 63 |
| 2016 | 708 | 708 | 708 | 162 | 161 | 52 | 59 | 68 |
| 2017 | 708 | 708 | 708 | 248 | 161 | 46 | 59 | 69 |
| 2018 | 708 | 708 | 708 | 405 | 161 | 44 | 59 | 70 |
| 2019 | 708 | 708 | 708 | 410 | 173 | 51 | 60 | 79 |
| 2020 | 708 | 708 | 708 | 176 | 60 | 17 | 59 | 72 |
| 2021 | 708 | 708 | 708 | 9 | 58 | 50 | 60 | 36 |
| 2022 | 708 | 708 | 708 | 126 | 202 | 64 | 59 | 53 |
| 2023 | 708 | 708 | 708 | 266 | 273 | 19 | 59 | 143 |
| 2024 | 708 | 708 | 708 | 492 | 407 | 1 | 27 | 156 |
| 2025 | 708 | 708 | 708 | 708 | 413 | 0 | 0 | 132 |
| 2026 | 590 | 590 | 590 | 590 | 343 | 0 | 0 | 109 |

|  | records |
| --- | --- |
| BOROUGH |  |
| Brooklyn | 7677 |
| Queens | 6018 |
| Manhattan | 5209 |
| Bronx | 5139 |
| Staten Island | 1312 |

|  | min | max | negative | IQR_candidates |
| --- | --- | --- | --- | --- |
| REFUSETONSCOLLECTED | 8.4 | 10413.9 | 0 | 309 |
| PAPERTONSCOLLECTED | 0.0 | 2129.7 | 0 | 786 |
| MGPTONSCOLLECTED | 0.0 | 1254.6 | 0 | 324 |
| RESORGANICSTONS | 0.4 | 785.5 | 0 | 218 |
| SCHOOLORGANICTONS | 0.1 | 265.7 | 0 | 127 |
| LEAVESORGANICTONS | 0.6 | 1857.3 | 0 | 80 |
| XMASTREETONS | 0.4 | 186.0 | 0 | 94 |
| OTHERORGANICSTONS | 0.0 | 490.6 | 0 | 86 |

```text
Distinct IQR candidate rows: 1769
```

Missing tonnage is not a reported zero. Four absent calendar months and uneven district coverage must remain visible. Program-related missingness cannot establish eligibility or justify imputation. Retain genuine extremes unless additional evidence establishes an error.

## 3. Public recycling bins

Rows describe sites, not individual bins. Repeated site labels are not exact duplicates; no historical installation dates or absent infrastructure should be invented.

```text
Records: 76 columns: 7 exact duplicates: 0
```

|  | field | loaded_type | missing | missing_percent | distinct |
| --- | --- | --- | --- | --- | --- |
| 0 | DSNY Zone | object | 0 | 0.0 | 7 |
| 1 | DSNY District | object | 0 | 0.0 | 25 |
| 2 | Site type | object | 0 | 0.0 | 7 |
| 3 | Site Location | object | 0 | 0.0 | 72 |
| 4 | Partner | object | 0 | 0.0 | 43 |
| 5 | Paper Bins | object | 0 | 0.0 | 15 |
| 6 | MGP Bins | object | 0 | 0.0 | 17 |

|  | count | mean | std | min | 25% | 50% | 75% | max |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Paper Bins | 76.0 | 4.657895 | 9.208044 | 0.0 | 1.0 | 1.0 | 4.0 | 46.0 |
| MGP Bins | 76.0 | 5.197368 | 9.41066 | 0.0 | 1.0 | 1.0 | 5.0 | 46.0 |

|  | min | max | negative | IQR_candidates |
| --- | --- | --- | --- | --- |
| Paper Bins | 0 | 46 | 0 | 10 |
| MGP Bins | 0 | 46 | 0 | 9 |

```text
Distinct IQR candidate rows: 11
Fractional counts: {'Paper Bins': 0, 'MGP Bins': 0}
Rows in repeated site groups: 7 districts represented: 25
```

|  | DSNY District | Site Location | Paper Bins | MGP Bins |
| --- | --- | --- | --- | --- |
| 13 | M11 | RANDALLS ISLAND | 31 | 31 |
| 14 | M11 | RANDALLS ISLAND | 6 | 6 |
| 21 | BX06 | BRONX ZOO - THROUGHOUT THE ZOO | 36 | 36 |
| 22 | BX06 | BRONX ZOO - THROUGHOUT THE ZOO | 46 | 46 |
| 23 | BX06 | BRONX ZOO - THROUGHOUT THE ZOO | 24 | 24 |
| 34 | BK02 | PEARL STREET TRIANGLE | 1 | 1 |
| 35 | BK02 | PEARL STREET TRIANGLE | 1 | 1 |

|  | DSNY Zone |
| --- | --- |
| DSNY Zone |  |
| MAN | 18 |
| SI | 13 |
| BX | 12 |
| QE | 12 |
| BKN | 11 |
| QW | 8 |
| BKS | 2 |

|  | Site type |
| --- | --- |
| Site type |  |
| PARK | 49 |
| NON-PROFIT | 5 |
| ZOO | 5 |
| DISTRICT | 5 |
| CITY AGENCY | 4 |
| SCHOOL | 4 |
| BID | 4 |

|  | Partner |
| --- | --- |
| Partner |  |
| HUDSON RIVER PARK TRUST | 10 |
| NYC PARKS - FLUSHING MEADOW PARK | 7 |
| NYC PARKS - ROCKAWAY BEACH | 4 |
| BRONX ZOO | 3 |
| DUMBO IMPROVEMENT DISTRICT | 3 |
| N/A | 3 |
| DCAS | 3 |
| NYC PARKS - ORCHARD BEACH | 3 |
| NYC PARKS - RANDALLS ISLAND | 3 |
| CUNY - QUEENS COLLEGE | 2 |
| NYC PARKS - FORT TRYON PARK | 2 |
| NYC PARKS - CLOVE LAKES PARK | 2 |
| BRONX BOTANICAL GARDENS | 1 |
| NYC PARKS - JOYCE KILMER PARK | 1 |
| NYC PARKS - HUNTS POINT RECREATION CENTER | 1 |
| TRUST FOR GOVERNORS ISLAND | 1 |
| DOT | 1 |
| NYC PARKS - DYKMAN FIELDS | 1 |
| NYC PARKS -OWEN DOLEN RECREATION CENTER | 1 |
| BROOKLYN BOTANICAL GARDENS | 1 |
| PROSPECT PARK ZOO | 1 |
| NY AQUARIUM | 1 |
| NYC PARKS - BROWNSVILL REC CENTER | 1 |
| NYC PARKS - LBH RECREATION CENTER | 1 |
| QUEENS BOTANICAL GARDEN | 1 |
| BID - DUMBO BROOKLYN HEIGHTS | 1 |
| COLLEGE OF MT ST VINCENT | 1 |
| NYC PARKS - VIC HANSEN RECREATION CENTER | 1 |
| NYC PARKS - ROY WILKINS PARK | 1 |
| NYC PARKS - ALLEY POND ADVENTURE COURSE | 1 |
| NYC PARKS- DETECTIVE KEITH WILLIAMS RECREATION CENTER | 1 |
| NYC PARKS - ALLEY POND PARK | 1 |
| NYC PARKS - LYONS POOL | 1 |
| NYC PARKS - WALKER PARK | 1 |
| SNUG HARBOR CULTURAL CENTER | 1 |
| CUNY - COLLEGE OF STATEN ISLAND | 1 |
| NYC PARKS -OCEAN BREEZE TRACK COMPLEX | 1 |
| NYC PARKS - GREENBELT NATURE CENTER | 1 |
| NYC PUBLIC LIBRARY | 1 |
| NPS - MILLER FIELD | 1 |
| NYC PARKS - BLUE HERON NATURE CENTER | 1 |
| NYC PARKS - FRESH KILLS PARK | 1 |
| NPS - GREAT KILLS PARK | 1 |

## 4. NYC 311: all monthly raw files

Read 10,000 rows at a time. Missingness, types, categories, numeric ranges, dates, uniqueness and geography cover all records. Numeric arrays and keys are retained, not the full records. Only high-cardinality text distinct counts use the first 100 records per month (nonrandom sample). Metadata fields omitted from payloads count as absent; this differs from the observed column union.

```text
2022-01 31664
```

```text
2022-02 29309
```

```text
2022-03 20852
```

```text
2022-04 13837
```

```text
2022-05 15836
```

```text
2022-06 18804
```

```text
2022-07 20068
```

```text
2022-08 19933
```

```text
2022-09 18194
```

```text
2022-10 16811
```

```text
2022-11 16342
```

```text
2022-12 14589
```

```text
2023-01 15489
```

```text
2023-02 12254
```

```text
2023-03 14667
```

```text
2023-04 16674
```

```text
2023-05 19615
```

```text
2023-06 20553
```

```text
2023-07 23803
```

```text
2023-08 23132
```

```text
2023-09 21163
```

```text
2023-10 20462
```

```text
2023-11 16066
```

```text
2023-12 14618
```

```text
2024-01 13379
```

```text
2024-02 11914
```

```text
2024-03 14036
```

```text
2024-04 14395
```

```text
2024-05 16406
```

```text
2024-06 19004
```

```text
2024-07 21078
```

```text
2024-08 20453
```

```text
2024-09 20735
```

```text
2024-10 18565
```

```text
2024-11 14827
```

```text
2024-12 14188
```

```text
2025-01 14732
```

```text
2025-02 12487
```

```text
2025-03 17043
```

```text
2025-04 20121
```

```text
2025-05 19022
```

```text
2025-06 20575
```

```text
2025-07 22803
```

```text
2025-08 21160
```

```text
2025-09 19820
```

```text
2025-10 16980
```

```text
2025-11 13574
```

```text
2025-12 13237
```

```text
2026-01 12556
```

```text
2026-02 12066
```

```text
2026-03 20398
```

```text
2026-04 17593
```

```text
2026-05 17901
```

```text
2026-06 20939
```

```text
2026-07 21849
```

```text
2026-08 21997
```

```text
2026-09 21352
```

```text
2026-10 19440
```

|  | field | observed_nonnull_types | missing_or_absent | missing_percent |
| --- | --- | --- | --- | --- |
| 0 | unique_key | {'str': 1051360} | 0 | 0.000000 |
| 1 | created_date | {'str': 1051360} | 0 | 0.000000 |
| 2 | closed_date | {'str': 1039890} | 11470 | 1.090968 |
| 3 | agency | {'str': 1051360} | 0 | 0.000000 |
| 4 | agency_name | {'str': 1051360} | 0 | 0.000000 |
| 5 | complaint_type | {'str': 1051360} | 0 | 0.000000 |
| 6 | descriptor | {'str': 1051360} | 0 | 0.000000 |
| 7 | descriptor_2 | {'str': 983533} | 67827 | 6.451358 |
| 8 | location_type | {'str': 1051291} | 69 | 0.006563 |
| 9 | incident_zip | {'str': 1046479} | 4881 | 0.464256 |
| 10 | incident_address | {'str': 1046610} | 4750 | 0.451796 |
| 11 | street_name | {'str': 1046609} | 4751 | 0.451891 |
| 12 | cross_street_1 | {'str': 953411} | 97949 | 9.316409 |
| 13 | cross_street_2 | {'str': 953866} | 97494 | 9.273132 |
| 14 | intersection_street_1 | {'str': 888881} | 162479 | 15.454174 |
| 15 | intersection_street_2 | {'str': 889315} | 162045 | 15.412894 |
| 16 | address_type | {'str': 1046518} | 4842 | 0.460546 |
| 17 | city | {'str': 985225} | 66135 | 6.290424 |
| 18 | landmark | {'str': 829056} | 222304 | 21.144422 |
| 19 | facility_type | {} | 1051360 | 100.000000 |
| 20 | status | {'str': 1051360} | 0 | 0.000000 |
| 21 | due_date | {} | 1051360 | 100.000000 |
| 22 | resolution_description | {'str': 1040944} | 10416 | 0.990717 |
| 23 | resolution_action_updated_date | {'str': 1046597} | 4763 | 0.453032 |
| 24 | community_board | {'str': 1051360} | 0 | 0.000000 |
| 25 | council_district | {'str': 1038049} | 13311 | 1.266074 |
| 26 | police_precinct | {'str': 1051360} | 0 | 0.000000 |
| 27 | bbl | {'str': 950359} | 101001 | 9.606700 |
| 28 | borough | {'str': 1051360} | 0 | 0.000000 |
| 29 | x_coordinate_state_plane | {'str': 1038544} | 12816 | 1.218993 |
| 30 | y_coordinate_state_plane | {'str': 1038657} | 12703 | 1.208245 |
| 31 | open_data_channel_type | {'str': 1051360} | 0 | 0.000000 |
| 32 | park_facility_name | {'str': 1051360} | 0 | 0.000000 |
| 33 | park_borough | {'str': 1051360} | 0 | 0.000000 |
| 34 | vehicle_type | {} | 1051360 | 100.000000 |
| 35 | taxi_company_borough | {} | 1051360 | 100.000000 |
| 36 | taxi_pick_up_location | {} | 1051360 | 100.000000 |
| 37 | bridge_highway_name | {'str': 4231} | 1047129 | 99.597569 |
| 38 | bridge_highway_direction | {'str': 4231} | 1047129 | 99.597569 |
| 39 | road_ramp | {'str': 4231} | 1047129 | 99.597569 |
| 40 | bridge_highway_segment | {'str': 4231} | 1047129 | 99.597569 |
| 41 | latitude | {'str': 1038529} | 12831 | 1.220419 |
| 42 | longitude | {'str': 1038529} | 12831 | 1.220419 |
| 43 | location | {'dict': 1038529} | 12831 | 1.220419 |
| 44 | :@computed_region_f5dn_yrer | {} | 1051360 | 100.000000 |
| 45 | :@computed_region_yeji_bk3q | {} | 1051360 | 100.000000 |
| 46 | :@computed_region_sbqj_enih | {} | 1051360 | 100.000000 |
| 47 | :@computed_region_92fq_4b7q | {} | 1051360 | 100.000000 |

```text
Records: 1051360 observed columns: 39 metadata fields: 48
Duplicate keys: 0 missing keys: 0 unique keys: 1051360
Globally unique included keys also rule out identical complete records.
```

|  | month | records |
| --- | --- | --- |
| 0 | 2022-01 | 31664 |
| 1 | 2022-02 | 29309 |
| 2 | 2022-03 | 20852 |
| 3 | 2022-04 | 13837 |
| 4 | 2022-05 | 15836 |
| 5 | 2022-06 | 18804 |
| 6 | 2022-07 | 20068 |
| 7 | 2022-08 | 19933 |
| 8 | 2022-09 | 18194 |
| 9 | 2022-10 | 16811 |
| 10 | 2022-11 | 16342 |
| 11 | 2022-12 | 14589 |
| 12 | 2023-01 | 15489 |
| 13 | 2023-02 | 12254 |
| 14 | 2023-03 | 14667 |
| 15 | 2023-04 | 16674 |
| 16 | 2023-05 | 19615 |
| 17 | 2023-06 | 20553 |
| 18 | 2023-07 | 23803 |
| 19 | 2023-08 | 23132 |
| 20 | 2023-09 | 21163 |
| 21 | 2023-10 | 20462 |
| 22 | 2023-11 | 16066 |
| 23 | 2023-12 | 14618 |
| 24 | 2024-01 | 13379 |
| 25 | 2024-02 | 11914 |
| 26 | 2024-03 | 14036 |
| 27 | 2024-04 | 14395 |
| 28 | 2024-05 | 16406 |
| 29 | 2024-06 | 19004 |
| 30 | 2024-07 | 21078 |
| 31 | 2024-08 | 20453 |
| 32 | 2024-09 | 20735 |
| 33 | 2024-10 | 18565 |
| 34 | 2024-11 | 14827 |
| 35 | 2024-12 | 14188 |
| 36 | 2025-01 | 14732 |
| 37 | 2025-02 | 12487 |
| 38 | 2025-03 | 17043 |
| 39 | 2025-04 | 20121 |
| 40 | 2025-05 | 19022 |
| 41 | 2025-06 | 20575 |
| 42 | 2025-07 | 22803 |
| 43 | 2025-08 | 21160 |
| 44 | 2025-09 | 19820 |
| 45 | 2025-10 | 16980 |
| 46 | 2025-11 | 13574 |
| 47 | 2025-12 | 13237 |
| 48 | 2026-01 | 12556 |
| 49 | 2026-02 | 12066 |
| 50 | 2026-03 | 20398 |
| 51 | 2026-04 | 17593 |
| 52 | 2026-05 | 17901 |
| 53 | 2026-06 | 20939 |
| 54 | 2026-07 | 21849 |
| 55 | 2026-08 | 21997 |
| 56 | 2026-09 | 21352 |
| 57 | 2026-10 | 19440 |

|  | earliest | latest |
| --- | --- | --- |
| created_date | 2022-01-01 00:06:00 | 2026-10-31 23:58:22 |
| closed_date | 2020-09-24 00:00:00 | 2026-11-23 23:03:05 |
| resolution_action_updated_date | 2019-09-25 10:05:21 | 2026-11-23 23:03:05 |

|  | count | mean | std | min | 25% | 50% | 75% | max |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| latitude | 1038529.0 | 4.071343e+01 | 0.085504 | 40.498913 | 40.652915 | 4.070578e+01 | 4.076881e+01 | 4.091287e+01 |
| longitude | 1038529.0 | -7.393545e+01 | 0.094592 | -74.254937 | -73.981745 | -7.393841e+01 | -7.388243e+01 | -7.370060e+01 |
| x_coordinate_state_plane | 1038544.0 | 1.002128e+06 | 26238.385089 | 913357.000000 | 989311.000000 | 1.001316e+06 | 1.016828e+06 | 1.067220e+06 |
| y_coordinate_state_plane | 1038657.0 | 1.992204e+05 | 31149.848615 | 121136.000000 | 177162.000000 | 1.964700e+05 | 2.194040e+05 | 2.718760e+05 |

|  | field | value | records |
| --- | --- | --- | --- |
| 0 | agency | DSNY | 923729 |
| 1 | agency | HPD | 90785 |
| 2 | agency | DPR | 30422 |
| 3 | agency_name | Department of Sanitation | 923729 |
| 4 | agency_name | Department of Housing Preservation and Develop... | 90785 |
| 5 | agency_name | Department of Parks and Recreation | 30422 |
| 6 | complaint_type | Dirty Condition | 274123 |
| 7 | complaint_type | Missed Collection | 217627 |
| 8 | complaint_type | Illegal Dumping | 175781 |
| 9 | descriptor | Trash | 329496 |
| 10 | descriptor | Removal Request | 151055 |
| 11 | descriptor | GARBAGE/RECYCLING STORAGE | 90785 |
| 12 | descriptor_2 | N/A | 539945 |
| 13 | descriptor_2 | Littering | 141346 |
| 14 | descriptor_2 | Not Cleaned by Property Owner | 109271 |
| 15 | location_type | Sidewalk | 500202 |
| 16 | location_type | Street | 381078 |
| 17 | location_type | RESIDENTIAL BUILDING | 90785 |
| 18 | incident_zip | 11207 | 17168 |
| 19 | incident_zip | 11385 | 15969 |
| 20 | incident_zip | 10314 | 15809 |
| 21 | address_type | ADDRESS | 975867 |
| 22 | address_type | INTERSECTION | 52941 |
| 23 | address_type | BLOCKFACE | 8340 |
| 24 | city | BROOKLYN | 345808 |
| 25 | city | NEW YORK | 171481 |
| 26 | city | BRONX | 140087 |
| 27 | status | Closed | 1037902 |
| 28 | status | In Progress | 9702 |
| 29 | status | Unspecified | 1992 |
| 30 | community_board | 03 STATEN ISLAND | 38462 |
| 31 | community_board | 01 BROOKLYN | 37101 |
| 32 | community_board | 12 QUEENS | 34910 |
| 33 | council_district | 51 | 38596 |
| 34 | council_district | 34 | 34187 |
| 35 | council_district | 36 | 31237 |
| 36 | police_precinct | Precinct 75 | 28551 |
| 37 | police_precinct | Precinct 114 | 27513 |
| 38 | police_precinct | Precinct 123 | 26121 |
| 39 | borough | BROOKLYN | 366263 |
| 40 | borough | QUEENS | 254920 |
| 41 | borough | MANHATTAN | 182730 |
| 42 | open_data_channel_type | ONLINE | 534657 |
| 43 | open_data_channel_type | PHONE | 333667 |
| 44 | open_data_channel_type | MOBILE | 177092 |
| 45 | park_facility_name | Unspecified | 1043629 |
| 46 | park_facility_name | Leif Ericson Park | 479 |
| 47 | park_facility_name | Prospect Park | 190 |
| 48 | park_borough | BROOKLYN | 366263 |
| 49 | park_borough | QUEENS | 254920 |
| 50 | park_borough | MANHATTAN | 182730 |
| 51 | bridge_highway_name | Richmond Pkwy/Korean War Vets | 437 |
| 52 | bridge_highway_name | Long Island Expwy | 436 |
| 53 | bridge_highway_name | Belt Pkwy | 366 |
| 54 | bridge_highway_direction | East/Long Island Bound | 471 |
| 55 | bridge_highway_direction | Northbound | 462 |
| 56 | bridge_highway_direction | North/Bronx Bound | 433 |
| 57 | road_ramp | Roadway | 2538 |
| 58 | road_ramp | Ramp | 1683 |
| 59 | road_ramp | N/A | 10 |

|  | records |
| --- | --- |
| closed_before_created | 2 |
| resolution_before_created | 11725 |
| status_date_conflict | 1988 |
| coordinates_missing | 12831 |
| invalid_zip_format | 2 |
| impossible_coordinates | 0 |
| unassigned_district | 15990 |

|  | field | scope | nonnull | distinct_in_sample |
| --- | --- | --- | --- | --- |
| 0 | bbl | NONRANDOM SAMPLE ONLY | 5261 | 4865 |
| 1 | bridge_highway_segment | NONRANDOM SAMPLE ONLY | 26 | 24 |
| 2 | cross_street_1 | NONRANDOM SAMPLE ONLY | 5213 | 2142 |
| 3 | cross_street_2 | NONRANDOM SAMPLE ONLY | 5223 | 2150 |
| 4 | incident_address | NONRANDOM SAMPLE ONLY | 5774 | 5366 |
| 5 | intersection_street_1 | NONRANDOM SAMPLE ONLY | 4889 | 2015 |
| 6 | intersection_street_2 | NONRANDOM SAMPLE ONLY | 4899 | 2020 |
| 7 | landmark | NONRANDOM SAMPLE ONLY | 4589 | 2021 |
| 8 | resolution_description | NONRANDOM SAMPLE ONLY | 5749 | 85 |
| 9 | street_name | NONRANDOM SAMPLE ONLY | 5774 | 2383 |
| 10 | unique_key | NONRANDOM SAMPLE ONLY | 5800 | 5800 |

```text
Sample rows: 5800 matching regular districts: 59
```

|  | community_board records |
| --- | --- |
| 03 STATEN ISLAND | 38462 |
| 01 BROOKLYN | 37101 |
| 12 QUEENS | 34910 |
| 01 STATEN ISLAND | 32631 |
| 03 BROOKLYN | 32435 |
| 05 BROOKLYN | 28012 |
| 01 QUEENS | 27231 |
| 02 MANHATTAN | 24268 |
| 05 QUEENS | 23677 |
| 02 STATEN ISLAND | 23648 |
| 12 BROOKLYN | 23331 |
| 07 QUEENS | 22967 |
| 10 MANHATTAN | 22111 |
| 13 QUEENS | 21876 |
| 06 BROOKLYN | 21233 |

## 5. Findings and recommended cleaning decisions

Preserve unknown measurements; map only reviewed sentinel values to null. Keep all unique records and flag ambiguous repeated sites. Correct validated thousands separators, parse types and unify verified equivalent labels. Validate the shared 59 regular district keys; do not guess unknown districts from ZIPs or precincts. Flag chronology/status/ZIP problems and calculate closure durations only for valid closed cases. Keep demand requests separate from adverse complaints using approved topic rules.

Collection tonnage is not all waste generated. Bin inventory is a snapshot and covers only 25 districts. Complaints reflect reporting as well as conditions. Code matching does not establish spatial accuracy or historical boundary stability. Global coordinate bounds are not NYC point-in-polygon validation. Source tons remain unchanged. No data was cleaned or written by this notebook.

```text
Raw analysis complete. Original input hashes unchanged.
```
