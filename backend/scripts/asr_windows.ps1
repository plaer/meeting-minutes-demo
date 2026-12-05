param(
    [Parameter(Mandatory = $true)][string]$Path,
    [string]$Culture = "zh-CN"
)

# 用 Windows 自带 System.Speech 做离线转写，输出 JSON 给后端。
# 说明：识别器按短语返回（无停顿切分），置信度一并返回，前端据此提示「可能听不清」。
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Speech

if (-not (Test-Path -LiteralPath $Path)) {
    Write-Output (@{ error = "音频文件不存在" } | ConvertTo-Json -Compress)
    exit 1
}

$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine(
    (New-Object System.Globalization.CultureInfo($Culture))
)
$engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
$engine.SetInputToWaveFile($Path)

$segments = @()
$texts = @()
while ($true) {
    try {
        $result = $engine.Recognize()
    }
    catch {
        break
    }
    if ($null -eq $result) { break }
    $value = $result.Text.Trim()
    if (-not $value) { continue }
    $segments += [ordered]@{
        text       = $value
        confidence = [math]::Round($result.Confidence, 3)
    }
    $texts += $value
}
$engine.Dispose()

# 简单成句：短语之间用换行分隔，保留原始识别结果，不做「替用户改写」
[ordered]@{
    text         = ($texts -join [Environment]::NewLine)
    segments     = $segments
    phrase_count = $segments.Count
} | ConvertTo-Json -Depth 5 -Compress
