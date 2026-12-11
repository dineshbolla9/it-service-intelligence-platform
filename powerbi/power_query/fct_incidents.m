// Power Query (M) for table 'fct_incidents'.
// ExportFolder is a text parameter pointing at data/exports/ (with trailing backslash),
// produced by:  itsi export --format parquet. Column types come from the Parquet schema.
let
    Source = Parquet.Document(File.Contents(ExportFolder & "fct_incidents.parquet"))
in
    Source
