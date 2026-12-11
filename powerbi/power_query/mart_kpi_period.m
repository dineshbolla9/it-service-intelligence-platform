// Power Query (M) for table 'mart_kpi_period'.
// ExportFolder is a text parameter pointing at data/exports/ (with trailing backslash),
// produced by:  itsi export --format parquet. Column types come from the Parquet schema.
let
    Source = Parquet.Document(File.Contents(ExportFolder & "mart_kpi_period.parquet"))
in
    Source
