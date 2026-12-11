// Power Query (M) for table 'mart_team_performance'.
// ExportFolder is a text parameter pointing at data/exports/ (with trailing backslash),
// produced by:  itsi export --format parquet. Column types come from the Parquet schema.
let
    Source = Parquet.Document(File.Contents(ExportFolder & "mart_team_performance.parquet"))
in
    Source
