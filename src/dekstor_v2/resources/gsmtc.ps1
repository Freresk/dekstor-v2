param([string]$Action = 'status')
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = $OutputEncoding
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($Operation, $ResultType) {
    $method = $asTaskGeneric.MakeGenericMethod($ResultType)
    $task = $method.Invoke($null, @($Operation))
    $task.Wait(-1) | Out-Null
    $task.Result
}
$managerType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$manager = Await ($managerType::RequestAsync()) ($managerType)
$session = $manager.GetCurrentSession()
if ($null -eq $session) {
    @{ available = $false } | ConvertTo-Json -Compress
    exit 0
}
$result = @{ available = $true; source = $session.SourceAppUserModelId; status = "$($session.GetPlaybackInfo().PlaybackStatus)" }
try {
    $props = Await ($session.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
    $result.title = $props.Title
    $result.artist = $props.Artist
} catch { }
switch ($Action) {
    'play' { [void](Await ($session.TryPlayAsync()) ([bool])) }
    'pause' { [void](Await ($session.TryPauseAsync()) ([bool])) }
    'playpause' { [void](Await ($session.TryTogglePlayPauseAsync()) ([bool])) }
    'next' { [void](Await ($session.TrySkipNextAsync()) ([bool])) }
    'previous' { [void](Await ($session.TrySkipPreviousAsync()) ([bool])) }
}
$result | ConvertTo-Json -Compress
