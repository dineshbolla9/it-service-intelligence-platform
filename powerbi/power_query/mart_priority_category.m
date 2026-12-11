// Power Query (M) for table 'mart_priority_category'.
// ExportFolder is a text parameter pointing at data/exports/ (with trailing backslash),
// produced by:  itsi export --format parquet. Column types come from the Parquet schema.
let
    Source = Parquet.Document(File.Contents(ExportFolder & "mart_priority_category.parquet"))
in
    Source
