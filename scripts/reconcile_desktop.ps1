<#
Compare the model loaded in Power BI Desktop with the SQLite views, column by column.
Checks row counts, missing values and numeric totals. Desktop must be open on the refreshed V2 report.

    powershell -ExecutionPolicy Bypass -File scripts\reconcile_desktop.ps1 -Database C:\path\financial_risk.db
#>
param([Parameter(Mandatory)][string]$Database)
$ErrorActionPreference = "Stop"
$invariant = [Globalization.CultureInfo]::InvariantCulture

$bin = Join-Path (Get-AppxPackage Microsoft.MicrosoftPowerBIDesktop).InstallLocation "bin"
[void][Reflection.Assembly]::LoadFrom((Get-ChildItem $bin -Filter "Microsoft.PowerBI.AdomdClient.dll").FullName)
$engines = @(Get-CimInstance Win32_Process -Filter "Name='msmdsrv.exe'")
if ($engines.Count -ne 1) { throw "Open exactly one Power BI Desktop report first; found $($engines.Count)." }
$port = (Get-NetTCPConnection -OwningProcess $engines[0].ProcessId -State Listen | Select-Object -First 1).LocalPort
$model = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection("Data Source=localhost:$port")
$sqlite = New-Object System.Data.Odbc.OdbcConnection("Driver={SQLite3 ODBC Driver};Database=$Database;")
$model.Open(); $sqlite.Open()

function Read-Rows($connection, [string]$query) {
    $command = $connection.CreateCommand(); $command.CommandText = $query
    $reader = $command.ExecuteReader()
    while ($reader.Read()) {
        , @(0..($reader.FieldCount - 1) | ForEach-Object { if ($reader.IsDBNull($_)) { $null } else { $reader.GetValue($_) } })
    }
    $reader.Close()
}

$failures = 0; $checked = 0
$tables = Read-Rows $model "SELECT [ID], [Name] FROM `$SYSTEM.TMSCHEMA_TABLES" | Where-Object { $_[1] -like "pbi_*" }
foreach ($table in $tables) {
    $name = $table[1]
    # Type 1 is a data column. ExplicitDataType 6 is whole number and 8 is decimal.
    $columns = @(Read-Rows $model "SELECT [ExplicitName], [ExplicitDataType] FROM `$SYSTEM.TMSCHEMA_COLUMNS WHERE [TableID] = $($table[0]) AND [Type] = 1")
    foreach ($column in $columns) {
        $c = $column[0]; $numeric = $column[1] -in 6, 8
        $dax = "EVALUATE ROW(""n"", COUNTROWS($name) + 0, ""m"", COUNTBLANK($name[$c]) + 0, ""s"", " + $(if ($numeric) { "SUM($name[$c]) + 0" } else { "0" }) + ")"
        $sql = "SELECT COUNT(*), COUNT(*) - COUNT(NULLIF($c, '')), " + $(if ($numeric) { "CAST(TOTAL($c) AS TEXT)" } else { "'0'" }) + " FROM $name"
        $a = @(Read-Rows $model $dax)[0]; $b = @(Read-Rows $sqlite $sql)[0]
        $left = [double]$a[2]; $right = [double]::Parse([string]$b[2], $invariant)
        $checked++
        if ([long]$a[0] -ne [long]$b[0] -or [long]$a[1] -ne [long]$b[1] -or
            [math]::Abs($left - $right) -gt 1e-6 * [math]::Max(1, [math]::Abs($right))) {
            $failures++
            Write-Output "DIFFERENT $name.$c  Desktop: rows $($a[0]), missing $($a[1]), total $left  SQLite: rows $($b[0]), missing $($b[1]), total $right"
        }
    }
}
$model.Close(); $sqlite.Close()
Write-Output "$checked columns in $(@($tables).Count) tables compared; $failures differ"
exit [int]($failures -gt 0)
