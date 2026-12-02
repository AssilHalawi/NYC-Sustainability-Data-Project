// Each named section below is a SEPARATE blank query in Advanced Editor.
// First create text parameters ProjectRoot, PostgreSQLServer, PostgreSQLDatabase.
// ProjectRoot = absolute project directory, no trailing slash. No credentials here.

// QUERY: Bundle (disable load)
let
    NormalizePath = (Path as text) as text => Text.Replace(Path,"\","/"),
    Base = Text.TrimEnd(NormalizePath(ProjectRoot),"/") & "/integration/outputs/",
    Source = Folder.Files(Base),
    ReadBinary = (RelativeFile as text) as binary =>
        let
            Target = Base & RelativeFile,
            Matches = Table.SelectRows(Source, each
                Comparer.OrdinalIgnoreCase(Text.TrimEnd(NormalizePath([Folder Path]),"/") & "/" & [Name],Target) = 0),
            Content = if Table.RowCount(Matches) = 1 then Binary.Buffer(Matches{0}[Content])
                else error "Expected exactly one bundle file: " & RelativeFile
        in Content,
    Pointer = Json.Document(ReadBinary("latest.json")),
    Relative = Pointer[run],
    Safe = Text.StartsWith(Relative, "runs/") and List.Count(Text.Split(Relative,"/")) = 2
        and not Text.Contains(Relative, "..") and not Text.Contains(Relative, "\") and not Text.Contains(Relative, ":"),
    Folder = if Safe then Relative & "/" else error "Unsafe run path",
    Receipt = Json.Document(ReadBinary(Folder & "run.json")),
    Validation = Json.Document(ReadBinary(Folder & "validation.json")),
    Valid = Receipt[status] = "success" and Receipt[schema_version] = 1 and Pointer[schema_version] = 1
        and Receipt[completed_utc] = Pointer[completed_utc] and Receipt[output_sha256] = Pointer[output_sha256]
        and Receipt[validation] = Validation,
    ReadCsv = (Name as text) as table =>
        let SafeName = List.Contains({"district_monthly.csv","unassigned_monthly.csv","inventory_snapshot.csv"},Name),
            Content = if SafeName then ReadBinary(Folder & Name) else error "Unexpected bundle CSV name",
            T = Table.PromoteHeaders(Csv.Document(Content,
                    [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]), [PromoteAllScalars=true]),
            Clean = Table.ReplaceValue(T,"",null,Replacer.ReplaceValue,Table.ColumnNames(T))
        in Clean,
    Result = if Valid then [ReadCsv=ReadCsv, Start=Date.From(Receipt[period_start]), End=Date.From(Receipt[period_end_exclusive]),
        Completed=Receipt[completed_utc], Run=Relative, Validation=Validation] else error "Bundle validation failed"
in
    Result

// QUERY: PG (disable load)
PostgreSQL.Database(PostgreSQLServer, PostgreSQLDatabase, [CreateNavigationProperties=false])

// QUERY: DimDistrict
let
    D = PG{[Schema="public",Item="districts"]}[Data],
    B = PG{[Schema="public",Item="boroughs"]}[Data],
    J = Table.NestedJoin(D,{"borough_id"},B,{"borough_id"},"B",JoinKind.LeftOuter),
    E = Table.ExpandTableColumn(J,"B",{"borough_name"}),
    T = Table.TransformColumnTypes(Table.SelectColumns(E,{"district_key","borough_id","district_number","borough_name"}),
        {{"district_key",type text},{"borough_id",Int64.Type},{"district_number",Int64.Type},{"borough_name",type text}}),
    U = #table(Table.ColumnNames(T),{{"UNASSIGNED",null,null,"Unassigned"}})
in Table.TransformColumnTypes(Table.Combine({T,U}),{{"district_key",type text},{"borough_id",Int64.Type},
    {"district_number",Int64.Type},{"borough_name",type text}})

// QUERY: DimDate
let
    First=Date.StartOfYear(Bundle[Start]), Last=Date.EndOfYear(Date.AddDays(Bundle[End],-1)),
    D=Table.FromColumns({List.Dates(First,Duration.Days(Last-First)+1,#duration(1,0,0,0))},{"Date"}),
    T=Table.TransformColumnTypes(D,{{"Date",type date}}),
    M=Table.AddColumn(T,"MonthStart",each Date.StartOfMonth([Date]),type date),
    Y=Table.AddColumn(M,"Year",each Date.Year([Date]),Int64.Type),
    L=Table.AddColumn(Y,"YearMonth",each Date.ToText([Date],"yyyy-MM"),type text),
    C=Table.AddColumn(L,"InReportingPeriod",each [Date]>=Bundle[Start] and [Date]<Bundle[End],type logical)
in C

// QUERY: FactWaste
let
    V=PG{[Schema="public",Item="vw_district_monthly_waste"]}[Data],
    Window=Table.SelectRows(V,each [month]>=Bundle[Start] and [month]<Bundle[End]),
    Keep=Table.SelectColumns(Window,{"district_key","month","refuse_tons","paper_tons","mgp_tons",
        "paper_mgp_tons","core_collected_tons","core_complete"}),
    Types=Table.TransformColumnTypes(Keep,{{"district_key",type text},{"month",type date},
        {"refuse_tons",type number},{"paper_tons",type number},{"mgp_tons",type number},
        {"paper_mgp_tons",type number},{"core_collected_tons",type number},{"core_complete",type logical}})
in Types

// QUERY: FactRequests
let
    Columns={"district_key","month","adverse_requests","service_demand_requests","mixed_requests","total_requests",
        "eligible_closed_requests","excluded_from_duration","closure_hours_sum","requests_coverage_complete"},
    Assigned=Table.SelectColumns(Bundle[ReadCsv]("district_monthly.csv"),Columns),
    Unknown=Table.SelectColumns(Bundle[ReadCsv]("unassigned_monthly.csv"),Columns),
    All=Table.Combine({Assigned,Unknown}),
    Key=Table.ReplaceValue(All,null,"UNASSIGNED",Replacer.ReplaceValue,{"district_key"}),
    Types=Table.TransformColumnTypes(Key,{{"district_key",type text},{"month",type date},
        {"adverse_requests",Int64.Type},{"service_demand_requests",Int64.Type},{"mixed_requests",Int64.Type},
        {"total_requests",Int64.Type},{"eligible_closed_requests",Int64.Type},{"excluded_from_duration",Int64.Type},
        {"closure_hours_sum",type number},{"requests_coverage_complete",type logical}},"en-US")
in Types

// QUERY: FactInventory
let
    T=Bundle[ReadCsv]("inventory_snapshot.csv"),
    Key=Table.ReplaceValue(T,null,"UNASSIGNED",Replacer.ReplaceValue,{"district_key"}),
    Keep=Table.SelectColumns(Key,{"district_key","listed_records","distinct_location_labels","repeated_label_records",
        "reported_paper_bins","reported_mgp_bins","inventory_coverage"}),
    Types=Table.TransformColumnTypes(Keep,{{"district_key",type text},{"listed_records",Int64.Type},
        {"distinct_location_labels",Int64.Type},{"repeated_label_records",Int64.Type},
        {"reported_paper_bins",Int64.Type},{"reported_mgp_bins",Int64.Type},{"inventory_coverage",type text}})
in Types

// QUERY: RefreshInfo (disconnected one-row table)
#table(type table [IntegrationCompletedUTC=datetime, Run=text],
    {{DateTimeZone.RemoveZone(DateTimeZone.ToUtc(DateTimeZone.FromText(Bundle[Completed]))),Bundle[Run]}})
